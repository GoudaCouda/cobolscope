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
- **Opt-in Browser Live Workspace & Portal Export (`cobol-rs.wasm`)**:
  - **Opt-in via `--enable-wasm` or `--demo`**: Standard CLI builds (`cobolscope ... --graph --dict -o portal/`) remain lean pure HTML/JS/CSS with zero WASM or copybook-library payloads.
  - When enabled (`wasm_enabled: true` in `manifest.json`), `cobol-rs.wasm` stays lazy-loaded until the user opens the **Local Workspace** drawer or drops `.cbl`/`.cpy` files (zero overhead on initial page load).
  - Runs `cobol-rs.wasm` inside a **Web Worker pool** (`1` worker for single-program live edits; `min(4, hardwareConcurrency)` workers for folder batches) so the UI never freezes and streams live parse progress.
  - Resolves `COPY` statements against `data/copybooks.js` (referenced copybooks bundled during build, overridden/extended by any `.cpy` files dropped or opened by the user).
  - Supports both **single-program live editing** (CodeMirror `setEditable(true)`) and **multi-program folder batches** (`Call Graph`, `Data Dictionary`, `Source Code` with copybook tabs, and cross-program `CALL` / `EXEC CICS LINK` links in `ConnectionsBar`) using the exact same TypeScript UI components.
  - Lets users **view the generated portal immediately in-place** (by swapping `unitLoader` into an in-memory virtual workspace) **and export a self-contained static `.zip` Portal** (`index.html`, `assets/`, `data/*.js`, `manifest.json` — **excluding** `assets/wasm/` so exported snapshots stay lean).
- **Clean `cobol-rs` boundary**: Add only core COBOL compiler semantics to `cobol-rs` (authoritative PIC geometry / byte offsets / `REDEFINES` layout + in-memory copybook resolver + `wasm32` build target).

### Non-Goals
- **No JCL, dataset lineage, reachability, blast radius, or subsystems in browser WASM**: JCL parsing (`jcl_parser.py`), dataset lineage, pushdown reachability, and experimental portfolio explorers stay Python-only for v1; WASM batching focuses strictly on **COBOL programs + copybooks** (`Call Graph`, `Data Dictionary`, `Source Code`, and program-to-program `CALL` links).
- **No full Rust port of CobolScope**: Python remains the orchestration layer for CLI batching, JCL parsing, portfolio linking, caching, XLSX/Markdown/CSV/SVG/DOT exports, and custom YAML rules.
- **No backend server**: No `cobolscope serve` HTTP API or database requirement.

### Anti-Goals (Failure Modes to Avoid)
- **Bloating initial portal load**: `cobol-rs.wasm` must **never** be fetched or instantiated on initial page load; it loads strictly on demand.
- **Breaking `file://` double-click usage**: All nightly portal navigation (Call Graph, Data Dictionary, Source Code, JCL Pipeline) must continue working over `file://` without requiring an HTTP server. *(Over `http://`/`https://`, `cobol-rs.wasm` streams on demand; over `file://`, Live Preview displays a clear notice if the browser blocks local `.wasm` fetch.)*
- **Feature-bloating `cobol-rs`**: No Cytoscape layout heuristics, JCL parsing, HTML rendering, or CobolScope-specific YAML rules inside `cobol-rs`.

---

## 3. Constraints

- **Python packaging & WASM distribution**:
  - `cobolscope` continues to build lean, CLI-only platform wheels for PyPI (`setup.py`, `uv` / `pip` compatible) without requiring Node.js or `wasm32` at `pip install` time (pre-built TypeScript `portal.bundle.js` / `portal.css` stay checked in).
  - **WASM on GitHub Releases (Settled)**: Pre-built `cobol_rs.js` and `cobol_rs_bg.wasm` stay **out of git and out of PyPI wheels**. A helper `scripts/build_wasm.py` (pinned to a verified `cobol-rs` commit/tag, reusing `../cobol-rs` when present) builds them for local dev and `pages.yml`, while `release.yml` attaches `cobol-rs-wasm.tar.gz` to GitHub Releases on `v*` tags. When `--enable-wasm` or `--demo` is passed at runtime, `cobolscope` checks `--wasm-dir` → local `templates/assets/wasm/` → user cache (`~/.cache/cobolscope/wasm/`). If not cached, on an interactive TTY it **prompts the user to confirm downloading** the release tarball (showing URL and cache path; non-interactive runs require `--yes` or `--wasm-dir`, or `scripts/build_wasm.py` for local clones).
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
  - `src/views/CodeViewer.ts` & `src/views/TabbedCodeHost.ts`: CodeMirror 6 viewer/editor with COBOL syntax, folding, `Ctrl+Click` navigation, copybook tabs, and `setEditable(true)` support for live editing.
  - `src/views/CallGraphView.ts`: Single persistent Cytoscape instance (Dagre/ELK/Breadthfirst), routine inspector, split code pane, and clickable external `CALL` jumps.
  - `src/views/DataDictionaryView.ts`: Windowed table, search/section/type filters, XLSX/CPY/CSV exports, inline split code pane, and in-process `Ctrl+Click` routine jumps.
  - `src/views/JclPipelineView.ts`: Persistent Cytoscape JCL graph + Steps & DD Allocations table with direct `EXEC PGM` jumps.
  - `src/wasm/workerPool.ts`: Lazy-loaded `cobol-rs.wasm` Web Worker pool (`cobol_rs.js` + `cobol_rs_bg.wasm`), with automatic main-thread fallback if `file://` restricts Worker instantiation.
  - `src/wasm/irAdapter.ts`: Converts IR v3 JSON from `cobol-rs.wasm` into `CallGraphPayload`, `DataDictionaryPayload`, and portfolio `call_bindings` (`CALL` links between workspace programs).
  - `src/wasm/portalExporter.ts`: Packages virtual workspace manifests, generated `data/<PROG>.js` scripts, `index.html`, and portal `assets/` into a downloadable offline `.zip` via `fflate`.
  - `src/views/LiveWorkspace.ts`: Opt-in UI for single-file live edit/preview or `.cbl`/`.cpy` folder drop, swapping `unitLoader` between the pre-built nightly portal and the in-memory WASM workspace cleanly.
- **`portal.html.j2`** remains a minimal shell: mounts `#app`, embeds `#cobolscope-manifest`, loads `assets/vendor.bundle.js` + `assets/portal.bundle.js` + `assets/portal.css`. (`cobol-rs.wasm` assets stay separate in `assets/wasm/` and are never loaded unless the user launches Live Workspace.)

### 5.2 `cobol-rs` Boundary (Clean Compiler Semantics Only)
Additions to `cobol-rs`:
1. **Authoritative Data Geometry in IR v3**: Ensure `cobol-rs` computes and emits canonical byte offsets, byte lengths, `OCCURS` stride, `REDEFINES` overlay bases, and PIC logical classification directly in IR v3.
2. **In-Memory Copybook Resolver**: Add `parse_source_in_memory(source, copybooks, options)` alongside the filesystem CLI.
3. **WASM Target (`wasm32-unknown-unknown` + `wasm-bindgen`)**: Export `parse_cobol(source, copybooks_json, format) -> ir_json`.

### 5.3 Nightly Copybook Bundle for Opt-In WASM Portals
- During a batch portal build in `cobolscope/pipeline/engine.py`, **only when `--enable-wasm` or `--demo` is passed** and `-I` copybook dirs are supplied, emit a lazy script `data/copybooks.js` (`window.__COBOLSCOPE_LOAD_COPYBOOKS__({...})`).
- **Referenced-only bundle *(our call)***: `data/copybooks.js` includes only the copybooks actually referenced by the batch's parsed programs (so giant shared `-I` copybook libraries don't bloat portals); Live Workspace merges any `.cpy` files dropped by the user (local files override bundled copybooks) before passing the map to `cobol-rs.wasm`.

### 5.4 Thin TS IR-to-View Adapter & Exporter (`frontend/src/wasm/`)
- **IR → `CallGraphPayload`**: Extracts paragraphs/sections as section-clustered Cytoscape nodes, builds `PERFORM` / `PERFORM THRU` / `GO TO` / `CALL` edges, and emits the `CallGraphPayload` consumed by `CallGraphView`. *(CLI-only exit-collapsing/reachability heuristics stay in Python — our call.)*
- **IR → `DataDictionaryPayload`**: Reads authoritative offsets/lengths/types from IR v3 data items, computes hierarchy depth/parents, `root_copybooks` (enabling `.cpy` + `.csv` exports; `.xlsx` auto-hides cleanly), and paragraph Where-Used references, emitting `DataDictionaryPayload`. *(Our call: `.svg` and `.xlsx` stay CLI-only.)*
- **Batch Linking (`buildWorkspaceManifest`)**: Aggregates multiple WASM-parsed `UnitPayload`s into a virtual `ManifestData` + `portfolio.call_bindings` matching both `CALL '<CALLEE>'` and `EXEC CICS LINK PROGRAM('<CALLEE>')` across workspace `program_id`s so `ConnectionsBar` works across uploaded programs *(our call)*.
- **Offline `.zip` Export (`portalExporter.ts`)**: Uses `fflate` to package `index.html` (with `demo_mode: false` and `wasm_enabled: false`), `manifest.json`, `data/<PROG>.js`, `portfolio_graph.js`, and core portal `assets/` (`portal.bundle.js`, `portal.css`, `vendor.bundle.js`), **explicitly excluding `assets/wasm/`** and `data/copybooks.js`.

---

## 6. Phased Delivery Order (3 Independent Milestones)

1. **Milestone 1 — TypeScript + Vite Portal Rewrite *(Done)***:
   - Ported core views (`Sidebar`, CodeMirror 6 `CodeViewer`, `TabbedCodeHost`, `CallGraphView`, `DataDictionaryView`, `JclPipelineView`, `ConnectionsBar`) into `frontend/src/`.
2. **Milestone 2 — `cobol-rs` Geometry Parity & WASM Build**:
   - In `cobol-rs`, verify IR v3 byte-offset/PIC/`REDEFINES` completeness alongside existing `MemoryCopybookResolver`/`parse_str`, and add a `wasm-bindgen` target (`wasm32-unknown-unknown`) outputting `cobol_rs.js` + `cobol_rs_bg.wasm`.
3. **Milestone 3 — Browser Live Workspace, Batch Portal & `.zip` Export**:
   - Emit lazy `data/copybooks.js` in `engine.py`, implement `workerPool.ts`, `irAdapter.ts`, `portalExporter.ts`, `LiveWorkspace.ts`, virtual manifest switching in `unitLoader.ts`, and verify single-file + multi-program folder batches in Playwright.
4. **Follow-on Spec — Custom GitHub Pages Interactive Demo**:
   - Defined separately in [`docs/superpowers/specs/2026-12-13-gh-pages-demo-design.md`](2026-12-13-gh-pages-demo-design.md).

---

## 7. Approved Calls

- **Skipping experimental Portfolio Explorers in Milestone 1**: `lineage`, `blast_radius`, and `subsystems` remain gated (`show_portfolio_explorers=False`) and are not ported into the Milestone 1 TS portal.
- **Opt-in `--enable-wasm` (no WASM by default)**: Standard `cobolscope` portal builds stay pure static HTML/JS; `--enable-wasm` opts in to `assets/wasm/` + `data/copybooks.js` + subtle `Local Workspace`, and `--demo` adds the prominent top-bar toggle for `gh-pages`.
- **Keep `.wasm` binaries out of git and PyPI wheels**: Published as `cobol-rs-wasm.tar.gz` on GitHub Releases (`release.yml`), built on-demand via pinned `scripts/build_wasm.py` for local dev/`pages.yml`, and excluded from `.zip` portal exports.
- **Our calls *(pending confirmation)***: `data/copybooks.js` bundles referenced copybooks only; `irAdapter.ts` handles `.csv` + `.cpy` exports (leaving `.xlsx`/`.svg`/exit-collapsing heuristics CLI-only) and cross-program links for both `CALL` and `EXEC CICS LINK`.
