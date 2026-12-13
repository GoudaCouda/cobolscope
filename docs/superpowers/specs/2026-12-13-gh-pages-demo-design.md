# Custom GitHub Pages Interactive Demo Design

**Date**: 2026-12-13  
**Status**: Approved  
**Depends On**: [TypeScript Portal & Client-Side WASM Preview Design (Milestones 2 & 3)](2026-12-13-ts-portal-wasm-preview-design.md)  
**Selected Approach**: Approach 1 — Unified Portal Shell + `demo_mode` Flag + `LiveWorkspace` Sandbox

---

## 1. Intent & Why

Today, `gh-pages` hosts an older static snapshot of the IBM Bank of Z portal (`b1806ed`). Visitors can browse pre-built sample graphs, but they cannot test CobolScope on their own COBOL programs without installing tools locally.

At the same time, many target users are mainframe developers who rarely touch local CLIs (`pip`/`uv`/`cargo`), and internal coworkers need an easy way to share interactive demos or try CobolScope immediately in a browser. Turning `https://goudacouda.github.io/cobolscope/` into a live, client-side **Try Your Own Code** demo lets anyone inspect the real Bank of Z portal on arrival *and* run CobolScope on their own `.cbl` + `.cpy` files right there in the browser with zero backend and zero data leaving their machine.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Immediate proof first**: Landing on `gh-pages` opens straight into the full working **Bank of Z Portal** (not an empty landing screen or marketing form).
- **Prominent `"Try Your Own Code"` toggle in the top toolbar**:
  - Rendered **only** when `demo_mode: true` is set in `manifest.json` (enabled via CLI `--demo`, which implicitly enables `--enable-wasm`), keeping internal corporate portals uncluttered (and keeping standard CLI builds pure HTML/JS unless `--enable-wasm` or `--demo` is passed).
  - Switching into **Sandbox Mode** gives visitors two zero-setup ways to test CobolScope and view results immediately:
    1. **Edit / Paste Sample COBOL**: Opens CodeMirror 6 in editable mode (`setEditable(true)`) preloaded with a starter COBOL program + optional copybook, re-parsing live on edits/run (~50–150 ms in `cobol-rs.wasm`) and updating the Call Graph and Data Dictionary side-by-side.
    2. **Drop Files or Whole Folder** (`drag-and-drop` or `<input webkitdirectory>`): Parses multiple `.cbl` + `.cpy` files in the `cobol-rs.wasm` Web Worker pool with a live progress bar, then switches the Portal in-place into their custom multi-program workspace (`Sidebar`, `Call Graph`, `Data Dictionary`, `Source Code` with copybook tabs, cross-program `CALL` / `EXEC CICS LINK` links in `ConnectionsBar`).
- **One-click Offline Export**: From the custom workspace, visitors can click **Download Portal (`.zip`)** (`portalExporter.ts` via `fflate`) to export a self-contained static portal (`index.html`, core `assets/`, `data/*.js`, `manifest.json`) with `demo_mode: false`, `wasm_enabled: false`, and **without `assets/wasm/`** (pure static offline docs), plus client-side `.csv` and `.cpy` dictionary exports. *(Our call: `.xlsx` and `.svg` remain CLI-only.)*
- **Automated `gh-pages` builds**: Replace manual `gh-pages` pushes with a GitHub Actions workflow (`.github/workflows/pages.yml`) that builds the Bank of Z portal with `--demo` and bundles `assets/wasm/` (`cobol_rs.js` + `cobol_rs_bg.wasm`) on `main` updates.

### Non-Goals
- **No JCL or reachability in browser sandbox**: Experimental JCL parsing and pushdown reachability remain CLI/Python-only in v1; if a visitor drops `.jcl` files, show a clear non-blocking notice that `.jcl` pipeline parsing requires the Python CLI (`cobolscope`) while continuing to parse all `.cbl`/`.cpy` files.
- **No server-side upload, accounts, or analytics backend**: Everything executes 100% client-side on static GitHub Pages.

### Anti-Goals
- **Blocking initial page load with WASM**: `cobol_rs_bg.wasm` (~1–2 MB gzipped) must only fetch when the user clicks **"Try Your Own Code"** (never when browsing Bank of Z).
- **Losing Bank of Z context irreversibly**: Visitors must be able to toggle cleanly back and forth between **Bank of Z Demo** and **Your Workspace** without losing either state.
- **Cluttering corporate portals with demo UI**: Internal portals built without `--demo` must never display the prominent top-bar demo toggle or starter playground copy.

---

## 3. Architecture & UX Flow

### 3.1 Top Toolbar & Mode Toggle (When `manifest.demo_mode === true`)
```text
[COBOLSCOPE] [Programs] [←] [→] | [Call Graph] [Source Code] [Data Dictionary] | [Demo: Bank of Z ▾ | Try Your Own Code] [Download .zip]
```
- **Default state on load (`Bank of Z Demo`)**:
  - Standard portal browsing (`Sidebar` populated with Bank of Z programs, `cobol-rs.wasm` NOT loaded).
  - Top toolbar displays a clear pill/toggle: **`Try Your Own Code`**.
- **Active sandbox state (`Try Your Own Code`)**:
  - Lazy-loads `cobol-rs.wasm` Web Worker pool on first entry (with a compact loading badge if still initializing).
  - Reveals a compact workspace header / drawer inside the portal offering:
    - **`Quick Editor`**: Editable CodeMirror 6 `.cbl` + copybook buffer preloaded with an editable starter sample (or any selected program copied in for tweaking), updating Call Graph + Data Dictionary live.
    - **`Upload / Drop Folder`**: Drag-and-drop `.cbl` + `.cpy` files (or pick a directory via `webkitdirectory`), showing live parse progress (`12 / 24 programs parsed`) and populating the Portal Sidebar with their files right away.
    - **`Download Portal (.zip)`**: Enabled as soon as ≥1 program parses cleanly, packaging `index.html` (`demo_mode: false`) + `assets/` + `data/*.js` + `manifest.json` via `fflate`.
    - **`Back to Bank of Z`**: Instant toggle back to the preloaded sample corpus without clearing the user's loaded workspace.

### 3.2 Python CLI Flag & GitHub Pages Workflow
- **CLI / Engine (`cobolscope/cli.py`, `cobolscope/pipeline/engine.py`, `cobolscope/portal.py`)**:
  - Add `--enable-wasm` (`PipelineConfig.enable_wasm: bool = False`), `--demo` (`PipelineConfig.demo_mode: bool = False`, implies `enable_wasm=True`), `--wasm-dir <DIR>`, and `--yes` to CLI batch portal mode.
  - Standard builds without either flag emit zero WASM assets or `data/copybooks.js`. When enabled, emit `wasm_enabled: true` (and `demo_mode: true` for `--demo`), bundle referenced copybooks into `data/copybooks.js`, and stage `cobol_rs.js` + `cobol_rs_bg.wasm` from `--wasm-dir` → local `cobolscope/templates/assets/wasm/` → user cache (`~/.cache/cobolscope/wasm/`). If missing, an interactive TTY **prompts for confirmation (`[y/N]`)** before downloading `cobol-rs-wasm.tar.gz` from GitHub Releases (non-interactive runs fail cleanly unless `--yes` or `--wasm-dir` is passed, or `scripts/build_wasm.py` was run locally).
- **GitHub Actions (`.github/workflows/pages.yml`)**:
  - Trigger on pushes to `main` (touching `cobolscope/`, `frontend/`, or `tests/fixtures/bank_of_z/`) and manual dispatch.
  - Builds `cobol-rs` CLI + WASM (`python scripts/build_native.py` and `python scripts/build_wasm.py` against a pinned `cobol-rs` ref, or downloads matching release tarball), builds `frontend/`, runs:
    ```bash
    cobolscope tests/fixtures/bank_of_z/cobol -I tests/fixtures/bank_of_z/copy --graph --dict --demo -o _site/
    ```
  - Publishes `_site/` via GitHub Pages (`actions/deploy-pages@v4`).

---

## 4. Approaches Considered

1. **Approach 1 — Unified Portal Shell + `demo_mode` Flag + `LiveWorkspace` *(Picked)***
   - Reuses the exact Portal shell (`unitLoader.ts`, `Sidebar`, `CallGraphView`, `DataDictionaryView`, `CodeViewer`, `ConnectionsBar`) via `LiveWorkspace.ts` + `portalExporter.ts`.
   - *Why picked*: Visitors experience the real CobolScope Portal UI on their own code immediately, coworkers get the exact same multi-program `.zip` generation locally, and zero UI components are duplicated.
2. **Approach 2 — Separate `demo.html` Playground Page**
   - Build a standalone playground SPA for `gh-pages` separate from `portal.html.j2`.
   - *Why rejected*: Splits UI maintenance across two apps and wouldn't help internal coworkers generate multi-program docs in the portal.
3. **Approach 3 — Main-Thread In-Session Only (No Workers / No `.zip`)**
   - Parse on the UI thread with no export.
   - *Why rejected*: Multi-program drops freeze the browser tab and visitors can't export offline docs.

---

## 5. Open Decisions Left to Builder
- Exact wording, colors, and icon placement for the **`Try Your Own Code`** segmented toggle and progress bar inside `portal.css` / `LiveWorkspace.ts`.
- Maximum concurrent Web Worker cap (`min(4, navigator.hardwareConcurrency || 2)`) and worker-pool recycling threshold for very large folder drops.
- Exact serialization details for extracting/rewriting the offline `index.html` shell inside `portalExporter.ts`.
