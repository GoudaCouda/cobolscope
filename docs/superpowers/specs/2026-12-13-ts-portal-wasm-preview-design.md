# TypeScript Portal & Client-Side WASM Live Preview Design

**Date**: 2026-12-13  
**Status**: Approved  
**Selected Approach**: Approach 1 — TypeScript + Vite Frontend + `cobol-rs.wasm` + Thin TS Graph/Dict Adapter

---

## 1. Intent & Why

CobolScope is deployed as a static documentation portal on internal company sites (e.g., GitHub Pages or static intranet hosting) refreshed on a daily CI schedule, with **no backend server** to host, authenticate, or maintain.

Two problems drive this work:
1. **Frontend maintainability & correctness**: The current portal UI is ~2,000+ lines of untyped vanilla JS embedded inside Jinja2 templates (`cobolscope/templates/portal/js/*.j2`). As the Data Dictionary and portal views grow, string-interpolated HTML and untyped Python↔JS payloads become brittle and hard to refactor.
2. **Same-day feedback for developers**: When a developer modifies a COBOL program locally, waiting for the nightly CI build to inspect the updated Call Graph or Data Dictionary slows down code review and refactoring. Running `cobol-rs` compiled to WASM directly in the browser lets a developer drop or paste a modified `.cbl` file into the static company portal and see the updated Call Graph and Data Dictionary immediately—with zero source code leaving their machine.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Unified TypeScript + Vite frontend** in `frontend/` compiling down to static `cobolscope/templates/assets/` bundles (`portal.bundle.js`, `portal.css`) loaded once by `portal.html.j2`.
- **100% zero-backend & `file://`-compatible**: Opening `index.html` directly from disk or a static web server continues to work with zero CORS issues (using lazy `<script>` data loaders `data/<unit>.js`).
- **Typed Python↔TS data contracts**: Explicit TypeScript interfaces matching `manifest.json`, `data/<unit>.js`, and IR v3 JSON.
- **Browser-side Live Preview (`cobol-rs.wasm`)**:
  - Lazy-loaded only when a user opens the **Live Preview** drawer/modal or drops a `.cbl` file (zero overhead for normal browsing).
  - Resolves `COPY` statements against a nightly-bundled `data/copybooks.js` map (plus any `.cpy` files dropped by the user, which override the nightly copybooks).
  - Produces an immediate, interactive **Call Graph** and **Data Dictionary** using the exact same TypeScript UI components as nightly portal views.
- **Clean `cobol-rs` boundary**: Add only core COBOL compiler semantics to `cobol-rs` (authoritative PIC geometry / byte offsets / `REDEFINES` layout + in-memory copybook resolver + `wasm32` build target).

### Non-Goals
- **No live cross-program impact / portfolio lineage in browser preview**: Experimental portfolio explorers (`Datasets & Jobs`, `Blast Radius`, `Subsystems`) remain gated and are out of scope for Milestone 1 and browser-side recomputation.
- **No full Rust port of CobolScope**: Python remains the orchestration layer for CLI batching, JCL parsing, portfolio linking, caching, XLSX/Markdown/CSV/SVG/DOT exports, and custom YAML rules.
- **No backend server**: No `cobolscope serve` HTTP API or database requirement.

### Anti-Goals (Failure Modes to Avoid)
- **Bloating initial portal load**: `cobol-rs.wasm` must **never** be fetched or instantiated on initial page load; it loads strictly on demand.
- **Breaking `file://` double-click usage**: All nightly portal navigation (Call Graph, Data Dictionary, Source Code, JCL Pipeline) must continue working over `file://` without requiring an HTTP server. *(Over `http://`/`https://`, `cobol-rs.wasm` streams on demand; over `file://`, Live Preview displays a clear notice if the browser blocks local `.wasm` fetch.)*
- **Feature-bloating `cobol-rs`**: No Cytoscape layout heuristics, JCL parsing, HTML rendering, or CobolScope-specific YAML rules inside `cobol-rs`.

---

## 3. Constraints

- **Python packaging**: `cobolscope` must continue to build self-contained platform wheels (`setup.py`, `uv` / `pip` compatible) without requiring Node.js at `pip install` time (pre-built `cobolscope/templates/assets/` remain checked in, rebuilt via `frontend/` scripts during development/CI).
- **Existing CLI & Python API**: `ruff check cobolscope tests` and `pytest` must remain green; non-HTML exports (`md`, `csv`, `xlsx`, `svg`, `dot`, `json`) and existing Python APIs (`generate_call_graph`, `generate_data_dictionary`, `generate_portal`) remain backward-compatible.
- **Corporate intranet safety**: Zero external CDN requests; all vendor assets (`cytoscape`, `dagre`, `elk`, `cobol-rs.wasm`) are self-hosted inside the static portal directory.

---

## 4. Approaches Considered

1. **Approach 1 — TypeScript + Vite Frontend + `cobol-rs.wasm` + Thin TS Graph/Dict Adapter *(Picked)***
   - Moves UI to typed TS + Vite; keeps `cobol-rs` focused on parsing + memory layout + WASM; adds a small (~300–500 line) TS adapter to convert IR v3 JSON into Cytoscape elements and Data Dictionary rows for Live Preview.
   - *Why picked*: Smallest browser footprint (~2–4 MB lazy WASM), <100 ms parse time, avoids porting CobolScope's Python orchestration to Rust, and gives a clean typed frontend foundation.
2. **Approach 2 — TypeScript Frontend + `cobol-rs.wasm` + Companion `cobolscope-core` Rust Crate**
   - Ports `CallGraphBuilder` and `DataDictionaryGenerator` (~1,500 lines of Python) into a separate Rust crate shared by CLI and WASM.
   - *Why not now*: Eliminates any graph-heuristic drift, but adds significant upfront Rust porting work before delivering the TS frontend and live preview. (Approach 1 leaves a clean seam to swap in a Rust core later if needed.)
3. **Approach 3 — TypeScript Frontend + `cobol-rs.wasm` + Pyodide**
   - Runs existing Python graph/dictionary modules inside Pyodide in the browser.
   - *Why rejected*: ~15–25 MB download, 2–4 s cold boot, and reliability friction on locked-down corporate intranets.

---

## 5. Architecture & Module Boundaries

### 5.1 TypeScript Frontend (`frontend/`)
- **Build tool**: Vite (`library` / IIFE bundle mode) with TypeScript strict mode (`tsconfig.json`), outputting:
  - `cobolscope/templates/assets/portal.bundle.js`
  - `cobolscope/templates/assets/portal.css`
- **Core Modules**:
  - `src/types/portal.ts`: Typed contracts for `Manifest`, `UnitPayload`, `CallGraphPayload`, `DataDictionaryPayload`, `JclPayload`, and `CobolIrV3`.
  - `src/state/store.ts` & `src/state/unitLoader.ts`: Active scope/unit, Back/Forward navigation stack, LRU unit cache, lazy `<script>` loader (`window.__COBOLSCOPE_LOAD_UNIT__`).
  - `src/views/Sidebar.ts`: Debounced search, windowed rendering (250-item cap), status filter, Programs/JCL toggle.
  - `src/views/CodeViewer.ts`: Virtualized code viewer (>300 lines) with line highlighting and identifier occurrence highlighting.
  - `src/views/CallGraphView.ts`: Single persistent Cytoscape instance (Dagre/ELK/Breadthfirst), routine inspector, split code pane, and clickable external `CALL` jumps.
  - `src/views/DataDictionaryView.ts`: Windowed table, search/section/type filters, CSV export, inline split code pane, and in-process `Ctrl+Click` routine jumps.
  - `src/views/JclPipelineView.ts`: Persistent Cytoscape JCL graph + Steps & DD Allocations table with direct `EXEC PGM` jumps.
  - `src/views/LivePreview.ts`: Drag-and-drop / paste UI for `.cbl` + optional `.cpy` overrides, lazy-loading `cobol-rs.wasm` and rendering into the exact same `CallGraphView`, `DataDictionaryView`, and `CodeViewer`.
- **`portal.html.j2`** becomes a minimal shell: mounts `#app`, embeds `#cobolscope-manifest`, loads `assets/vendor.bundle.js` + `assets/portal.bundle.js` + `assets/portal.css`.

### 5.2 `cobol-rs` Boundary (Clean Compiler Semantics Only)
Additions to `cobol-rs`:
1. **Authoritative Data Geometry in IR v3**: Ensure `cobol-rs` computes and emits canonical byte offsets, byte lengths, `OCCURS` stride, `REDEFINES` overlay bases, and PIC logical classification directly in IR v3.
2. **In-Memory Copybook Resolver**: Add `parse_source_in_memory(source, copybooks, options)` alongside the filesystem CLI.
3. **WASM Target (`wasm32-unknown-unknown` + `wasm-bindgen`)**: Export `parse_cobol(source, copybooks_json, format) -> ir_json`.

### 5.3 Nightly Copybook Bundle for Static Portals
- During a batch portal build in `cobolscope/pipeline/engine.py`, when `-I` copybook dirs are supplied, emit a lazy script `data/copybooks.js` (`window.__COBOLSCOPE_LOAD_COPYBOOKS__({...})`).
- Live Preview lazy-loads `data/copybooks.js` (if present), merges any `.cpy` files dropped by the user (local files override nightly), and passes the merged map to `cobol-rs.wasm`.

### 5.4 Thin TS IR-to-View Adapter (`frontend/src/wasm/irAdapter.ts`)
- **IR → CallGraphPayload**: Extracts paragraphs/sections as Cytoscape nodes, builds `PERFORM` / `PERFORM THRU` / `GO TO` / `CALL` edges, and emits the `CallGraphPayload` consumed by `CallGraphView`.
- **IR → DataDictionaryPayload**: Reads authoritative offsets/lengths/types from IR v3 data items, computes hierarchy depth/parents and paragraph Where-Used references, and emits the `DataDictionaryPayload` consumed by `DataDictionaryView`.

---

## 6. Phased Delivery Order (3 Independent Milestones)

1. **Milestone 1 — TypeScript + Vite Portal Rewrite**:
   - Port the 4 core views (`Sidebar`, `CodeViewer`, `CallGraphView`, `DataDictionaryView`, `JclPipelineView`, navigation history, `#program-connections-bar`) into `frontend/src/` with Vitest unit tests, compiling to `cobolscope/templates/assets/portal.bundle.js` + `portal.css`.
2. **Milestone 2 — `cobol-rs` In-Memory Copybook API, Geometry Parity & WASM Build**:
   - In `cobol-rs`, add `parse_source_in_memory`, verify IR v3 byte-offset/PIC completeness, and add a `wasm-pack` / `wasm-bindgen` build outputting `cobol_rs.js` + `cobol_rs_bg.wasm`.
3. **Milestone 3 — Browser Live Preview & Nightly Copybook Bundle**:
   - Emit lazy `data/copybooks.js` in `engine.py`, implement `irAdapter.ts` and `LivePreview.ts`, and verify end-to-end in Playwright.

---

## 7. Approved Calls

- **Skipping experimental Portfolio Explorers in Milestone 1**: `lineage`, `blast_radius`, and `subsystems` remain gated (`show_portfolio_explorers=False`) and are not ported into the Milestone 1 TS portal.
- **Bundling `data/copybooks.js` by default when `-I` is passed**: Makes Live Preview work out-of-the-box for developers without manually hunting down copybooks.
