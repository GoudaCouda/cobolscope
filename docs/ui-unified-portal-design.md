# Unified Single-Shell Portal Design (Approach A)

> **Status**: Draft for approval  
> **Scope**: UI architecture overhaul, performance remediation, and template/CLI standardization on `main` (and carried to `dev`).

---

## 1. Problem Statement

CobolScope currently generates standalone HTML pages (`call_graph.html.j2`, `data_dictionary.html.j2`, `jcl_job.html.j2`) and wraps them inside `portal.html.j2` using an `<iframe>`. This causes four compounding problems as portfolios grow:

1. **Iframe & Bundle Thrashing**: Every program or tab switch reloads an `<iframe>`, re-parsing ~4.6 MB of JS (`vendor.bundle.js` + `cobolscope-viewer.bundle.js`) and discarding pan/zoom/inspector state.
2. **Non-Virtualized DOM Bloat**:
   - `shared/code_viewer.js.j2` builds `<tr>`, `<td>`, `<code>`, and `<span class="code-word">` for every line and token up front.
   - `portal/js/sidebar.js.j2` clears and rebuilds the entire sidebar DOM on every search keystroke (no debounce) and every selection.
   - `data_dictionary/table.js.j2` renders all Data Dictionary rows into `#dictTableBody` at once.
3. **Duplicated UI Subsystems**: Three separate code viewer implementations, two asset-loading models (`assets.py` bundles vs. inline Jinja `{% include %}`), and duplicated CSS across `call_graph/`, `data_dictionary/`, `portal/`, and `shared/`.
4. **Disconnected Cross-Program Navigation**: Programs are isolated in iframes, preventing smooth `CALL` / copybook / JCL step jumps with a Back/Forward breadcrumb stack.

---

## 2. Target Architecture

Everything interactive HTML defaults to **one unified, zero-server static Portal shell** (`index.html` + shared `assets/` + lazy-loaded data scripts), whether analyzing a single file or a 1,000-program portfolio.

### 2.1 Output Layout & `file://` Compatibility
- **`index.html`**: Lightweight single-shell workbench. Loads shared CSS/JS **once**.
- **`assets/`**: Shared vendor + app bundle (`cytoscape`, `dagre`, `elk`, unified workbench controller) cached across the entire session.
- **`data/<unit_id>.js`**: Lazy-loaded per-program / per-job JSONP-style data scripts (`window.__COBOLSCOPE_LOAD_UNIT__(id, payload)`), allowing dynamic `<script>` injection over `file://` with **zero CORS errors** and **zero upfront memory** for unviewed programs.
- **`data/search_index.js`** *(optional/lazy)*: Lightweight symbol/program/JCL index for instant global search (`Ctrl+K`).
- **Single-file runs** (`cobolscope prog.cbl --graph --dict -o out/` or `-o out.html`):
  - Default to the same unified shell (with 1 unit, sidebar auto-collapsed, and `--standalone` / single-HTML inline mode available only if explicitly requested for single-file sharing).
  - Non-HTML exports (`--dict-format md|csv|xlsx`, `--graph-format svg|dot`, AST JSON) remain direct file outputs.

### 2.2 Performance & Virtualization Standards
- **Virtualized Code Viewer (1 shared instance)**: Render only the visible viewport window (+ ~30-line overscan buffer) inside a fixed-height scroll container; tokenize lines on demand.
- **Virtualized Data Dictionary Table**: Windowed row rendering in `#dictTableBody` so 10,000-item Data Divisions scroll at 60 fps.
- **Debounced & Windowed Sidebar**: 150 ms search debounce + windowed/grouped program/job list (grouped by subsystem/folder when available).
- **Persistent Cytoscape Canvas**: Reuse one Cytoscape instance across program/JCL switches (`cy.elements().remove(); cy.add(...)`), avoiding repeated library initialization.

### 2.3 Cross-Program Navigation & Workflow
- **Navigation History Stack**: Every jump (`CALL 'PGMB'`, copybook reference, JCL `EXEC PGM=PGMB`, or `Ctrl+Click` from Data Dictionary Where-Used) pushes `{ unitType, unitId, view, focusTarget }` onto a Back/Forward history stack with clickable breadcrumbs in the top bar.
- **Unified Persistent Split Code Pane**: One resizable code drawer shared across Call Graph, Data Dictionary, and Source views—keeping line highlight, occurrence highlight, and scroll position synchronized as you switch tabs.

---

## 3. Cleanup & Standardization Inventory

| Area | Current State | Target / Cleanup Action |
| :--- | :--- | :--- |
| **HTML Entrypoints** | 4 templates (`portal.html.j2`, `call_graph.html.j2`, `data_dictionary.html.j2`, `jcl_job.html.j2`) | **1 shell** (`portal.html.j2`) rendering Graph, Dictionary, JCL, and Source views natively without `<iframe>`. |
| **Code Viewers** | 3 implementations (`call_graph/js/code_viewer.js.j2`, `shared/code_viewer.js.j2`, inline dictionary code pane) | **1 virtualized Code Viewer** component shared by all views. Remove `call_graph/code_viewer.*`. |
| **Asset Bundling** | Mixed `assets.py` + `frontend/build.js` + inline `{% include %}` JS | Standardize on **one** `frontend/` build/bundle pipeline + clean CSS tokens (`portal/styles.css` + `shared/`). |
| **Data Serialization** | Giant inline `manifest` + `*_graph.html` + `*_dict.html` + `*.txt` | Compact `manifest.json` (metadata only) + lazy `data/<unit>.js` payloads (graph JSON + dictionary rows + source lines). |
| **CLI Defaults** | Single file emits standalone `*_graph.html`; dir emits portal | Single file & directory both emit the unified portal shell by default; keep non-HTML formats (`md`, `csv`, `xlsx`, `svg`, `dot`, `json`) as-is. |
| **Experimental Views** | `lineage`, `blast_radius`, `subsystems` gated on `main` | Migrate cleanly into the same `data/<unit>.js` + shell architecture on `dev` once the core shell lands. |

---

## 4. Phased Delivery Plan

1. **Phase 1 — Unified Shell, Lazy Data Payloads & Virtualized Code/Sidebar**:
   - Emit `data/<unit>.js` payloads alongside `manifest.json`.
   - Replace `shared/code_viewer.js.j2` and `sidebar.js.j2` with virtualized, debounced implementations.
   - Remove duplicated `call_graph` / `data_dictionary` code viewers in favor of the shell's shared code pane.
2. **Phase 2 — Native Graph, Dictionary & JCL Views + Cross-Program Navigation**:
   - Mount Cytoscape Call Graph / JCL Graph and virtualized Data Dictionary directly inside the shell (no `<iframe>`).
   - Add Back/Forward history stack, breadcrumbs, and clickable cross-program `CALL` / JCL `EXEC PGM` / Where-Used jumps.
3. **Phase 3 — Default Single-File to Unified Portal & Legacy Cleanup**:
   - Route single-file HTML runs through the unified portal shell by default.
   - Delete obsolete standalone HTML/iframe glue and update tests (`test_portal_ui_and_cli_fixes.py`, `test_code_viewer.py`, `test_cli.py`).
