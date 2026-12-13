# TypeScript + Vite Portal Rewrite (Milestone 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the untyped Jinja2-embedded portal JavaScript (`cobolscope/templates/portal/js/*.j2`) with a strict TypeScript + Vite frontend in `frontend/` compiling to static `cobolscope/templates/assets/portal.bundle.js` and `portal.css`.

**Architecture:** `frontend/` builds an IIFE bundle (`portal.bundle.js`) and stylesheet (`portal.css`) using Vite 6 + TypeScript 5, reusing the existing `assets/vendor.bundle.js` (`cytoscape`, `dagre`, `elkjs`) loaded once by `portal.html.j2`. `portal.html.j2` becomes a minimal mount shell that embeds `#cobolscope-manifest`, loads `assets/vendor.bundle.js` + `assets/portal.bundle.js` + `assets/portal.css`, and delegates all 4 core views (`CallGraphView`, `DataDictionaryView`, `CodeViewer`, `JclPipelineView`), navigation history, and `#program-connections-bar` to typed TypeScript modules.

**Tech Stack:** TypeScript 5 (strict), Vite 6 (IIFE library build), Vitest + jsdom, Cytoscape/Dagre/ELK (via `assets/vendor.bundle.js`), Python/Jinja2 (`cobolscope/templates/portal.html.j2`, `cobolscope/assets.py`).

**Spec:** [`docs/superpowers/specs/2026-12-13-ts-portal-wasm-preview-design.md`](../specs/2026-12-13-ts-portal-wasm-preview-design.md)

## Global Constraints

- Zero external CDN requests; compiled assets live in `cobolscope/templates/assets/portal.bundle.js` and `cobolscope/templates/assets/portal.css`.
- Normal portal browsing must remain 100% `file://`-safe (lazy `<script>` `data/<unit>.js` loading, no `fetch()` requirement).
- `pip install` / `uv tool install` must NOT require Node.js (pre-built `cobolscope/templates/assets/portal.bundle.js` and `portal.css` are checked in and included via `package-data`).
- Keep `cobolscope/` free of test harnesses, `cobc` invocations, and test fixtures (`AGENTS.md`).
- Verify Python changes with `ruff check cobolscope tests` and `pytest`.

## Review Focus

- `file://` origin with no `data/<unit>.js` (legacy `manifest.json` passed to `cobolscope --portal`) falls back cleanly to cached `<iframe>` or `fetch()` without uncaught errors.
- Large COBOL files (>300 lines, e.g. 5,000 lines) virtualize DOM rows in `CodeViewer` and scroll/highlight target lines accurately.
- Large portfolios (>250 programs) debounce search and cap initial sidebar DOM nodes with working "Show all" expansion.
- Rapidly clicking between Program A and Program B while `data/A.js` is still loading discards stale async callbacks (`isStillActive` guard).
- Single-program portals (`programs.length === 1 && jobs.length === 0`) auto-open directly into that program with the sidebar collapsed.

---

### Task 1: Vite + TypeScript + Vitest Scaffold & Shared Portal Contracts

**Files:**
- Modify: `frontend/package.json`
- Create: `frontend/tsconfig.json`
- Create: `frontend/vite.config.ts`
- Create: `frontend/src/types/portal.ts`
- Create: `frontend/src/__tests__/types.test.ts`

**Interfaces:**
- Consumes: `manifest.json` and `data/<unit>.js` shapes emitted by `cobolscope/pipeline/engine.py`.
- Produces: `ManifestData`, `ProgramEntry`, `JobEntry`, `UnitPayload`, `CallGraphPayload`, `DataDictionaryPayload`, `DictionaryRow`, `JclPayload` in `frontend/src/types/portal.ts`.

- [ ] **Step 1: Write the failing Vitest type/contract smoke test**

Create `frontend/src/__tests__/types.test.ts`:
```ts
import { describe, expect, it } from "vitest";
import type { ManifestData, UnitPayload } from "../types/portal";

describe("Portal TypeScript contracts", () => {
  it("accepts a valid manifest and program unit payload", () => {
    const manifest: ManifestData = {
      batch_summary: { total_programs_found: 1, succeeded: 1 },
      programs: [{ program_id: "PGMA", status: "SUCCESS", artifacts: { unit_data: "data/PGMA.js" } }],
      jobs: [],
    };
    const unit: UnitPayload = {
      unit_type: "program",
      program_id: "PGMA",
      source: "       IDENTIFICATION DIVISION.",
    };
    expect(manifest.programs?.[0].program_id).toBe("PGMA");
    expect(unit.unit_type).toBe("program");
  });
});
```

- [ ] **Step 2: Configure `frontend/package.json`, `tsconfig.json`, `vite.config.ts`, and install devDependencies**

Update `frontend/package.json` with `typescript`, `vite`, `vitest`, `jsdom`, and scripts `"dev": "vite build --watch"`, `"build": "vite build"`, `"typecheck": "tsc --noEmit"`, `"test": "vitest run"`. Configure `vite.config.ts` to build `src/main.ts` as an IIFE bundle (`name: "CobolScopePortal"`, `formats: ["iife"]`) outputting `portal.bundle.js` and `portal.css` into `../cobolscope/templates/assets/`. Run `npm install` in `frontend/`.

- [ ] **Step 3: Run test to verify it fails before `types/portal.ts` exists**

Run: `npm --prefix frontend test`
Expected: FAIL resolving `../types/portal`.

- [ ] **Step 4: Implement `frontend/src/types/portal.ts`**

Define strict TypeScript interfaces for `ManifestData`, `ProgramEntry`, `JobEntry`, `UnitPayload`, `CallGraphPayload`, `DataDictionaryPayload`, `DictionaryRow`, `JclModel`, `JclStep`, and global `window.__COBOLSCOPE_LOAD_UNIT__`.

- [ ] **Step 5: Run typecheck and Vitest**

Run: `npm --prefix frontend run typecheck && npm --prefix frontend test`
Expected: PASS (0 TS errors, 1 test file passed).

- [ ] **Step 6: Commit**

```bash
git add frontend/package.json frontend/package-lock.json frontend/tsconfig.json frontend/vite.config.ts frontend/src/types/portal.ts frontend/src/__tests__/types.test.ts
git commit -m "chore(frontend): scaffold Vite, strict TypeScript, Vitest, and portal contracts"
```

---

### Task 2: Portal Store, Back/Forward History & Lazy `data/<unit>.js` Loader

**Files:**
- Create: `frontend/src/state/unitLoader.ts`
- Create: `frontend/src/state/store.ts`
- Create: `frontend/src/__tests__/store.test.ts`

**Interfaces:**
- Consumes: `ManifestData`, `UnitPayload` from `src/types/portal.ts`.
- Produces: `UnitLoader` (`loadUnit`, `registerUnit`, `getCachedUnit`), `PortalStore` (`selectProgram`, `selectJob`, `switchArtifact`, `navBack`, `navForward`, `canNavBack`, `canNavForward`, `getState`, `subscribe`).

- [ ] **Step 1: Write failing tests for unit loader, Back/Forward history, and stale-callback guard**

In `frontend/src/__tests__/store.test.ts`, test:
1. `window.__COBOLSCOPE_LOAD_UNIT__("program:PGMA", payload)` resolves pending `loadUnit("program:PGMA", "data/PGMA.js")` promises and caches the result.
2. Navigating `PGMA -> PGMB -> navBack() -> navForward()` updates active unit and `canNavBack()` / `canNavForward()`.
3. Calling `mountNativeArtifact` when `PGMA` resolves *after* user switched to `PGMB` discards `PGMA`'s callback (`isStillActive()` returns `false`).
4. Missing `unit_data` URL resolves `null` cleanly without throwing.

- [ ] **Step 2: Run test to verify it fails**

Run: `npm --prefix frontend test -- store.test.ts`
Expected: FAIL with module not found.

- [ ] **Step 3: Implement `frontend/src/state/unitLoader.ts` and `frontend/src/state/store.ts`**

Implement `<script>` tag injection with `unitPending` deduplication, `unitCache`, `onerror` cleanup, Back/Forward `navHistory` stack, and URL hash parsing/syncing (`#program=...&tab=...`, `#job=...&tab=...`).

- [ ] **Step 4: Run tests to verify pass**

Run: `npm --prefix frontend test -- store.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/state/unitLoader.ts frontend/src/state/store.ts frontend/src/__tests__/store.test.ts
git commit -m "feat(frontend): add typed portal store, Back/Forward history, and lazy unit loader"
```

---

### Task 3: Virtualized `CodeViewer` & Windowed `Sidebar`

**Files:**
- Create: `frontend/src/views/CodeViewer.ts`
- Create: `frontend/src/views/Sidebar.ts`
- Create: `frontend/src/__tests__/codeViewer.test.ts`
- Create: `frontend/src/__tests__/sidebar.test.ts`

**Interfaces:**
- Consumes: `ProgramEntry`, `JobEntry` from `src/types/portal.ts`; `PortalStore` from `src/state/store.ts`.
- Produces: `createCodeViewer(config)` (`setSource`, `highlightLines`, `focusLine`, `highlightWord`, `jumpOrSearch`, `clearWordHighlight`), `SidebarView` (`render`, `toggle`, `collapse`, `switchScope`).

- [ ] **Step 1: Write failing tests for `CodeViewer` virtualization (>300 lines) and `Sidebar` windowing (>250 programs)**

In `codeViewer.test.ts`:
- Verify a 5,000-line COBOL source with a scroll container renders only the viewport + overscan window (`tbody.children.length < 150`) and `highlightLines(2500, 2502)` scrolls and marks line `2500` `.line-highlighted`.
- Verify comment lines (`*` in col 7) and identifier tokens (`data-word`) are escaped/highlighted safely.
In `sidebar.test.ts`:
- Verify 400 programs render at most 250 `.program-item` nodes initially plus a "Show all 400 programs (150 more)..." button that expands the rest on click.
- Verify debounced search filters both Programs and JCL Jobs scopes.

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm --prefix frontend test -- codeViewer.test.ts sidebar.test.ts`
Expected: FAIL.

- [ ] **Step 3: Implement `CodeViewer.ts` and `Sidebar.ts`**

Port virtualization, line formatting cache, and split resizer into `CodeViewer.ts`; port debounced search, status chips, Programs/Jobs toggle, and 250-item windowing into `Sidebar.ts`. Also expose `window.CobolScopeCodeViewer` for backward compatibility if needed.

- [ ] **Step 4: Run tests to verify pass**

Run: `npm --prefix frontend test -- codeViewer.test.ts sidebar.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/views/CodeViewer.ts frontend/src/views/Sidebar.ts frontend/src/__tests__/codeViewer.test.ts frontend/src/__tests__/sidebar.test.ts
git commit -m "feat(frontend): add virtualized CodeViewer and windowed Sidebar"
```

---

### Task 4: `DataDictionaryView` & Cross-Program Connections Bar

**Files:**
- Create: `frontend/src/views/DataDictionaryView.ts`
- Create: `frontend/src/views/ConnectionsBar.ts`
- Create: `frontend/src/__tests__/dataDictionary.test.ts`

**Interfaces:**
- Consumes: `DataDictionaryPayload`, `ProgramEntry`, `JobEntry` from `src/types/portal.ts`; `createCodeViewer` from `src/views/CodeViewer.ts`.
- Produces: `DataDictionaryView` (`mount`), `ConnectionsBar` (`renderProgram`, `renderJob`, `clear`).

- [ ] **Step 1: Write failing tests for `DataDictionaryView` and `ConnectionsBar`**

In `dataDictionary.test.ts`:
- Verify `mount()` renders summary stats, populates section/type dropdowns, windows >250 rows, filters by search/section/type, and opens the inline `CodeViewer` on row click.
- Verify `Ctrl+Click` on a Where-Used breadcrumb invokes `onJumpToRoutine(para, section)`.
- Verify `ConnectionsBar` renders clickable `JCL`, `Calls`, `Called by`, and `Executes` pills that call `onSelectProgram` / `onSelectJob`.

- [ ] **Step 2: Run test to verify it fails**

Run: `npm --prefix frontend test -- dataDictionary.test.ts`
Expected: FAIL.

- [ ] **Step 3: Implement `DataDictionaryView.ts` and `ConnectionsBar.ts`**

Port the native Data Dictionary table, CSV export, inline `CodeViewer`, and `#program-connections-bar` into typed TypeScript modules.

- [ ] **Step 4: Run test to verify pass**

Run: `npm --prefix frontend test -- dataDictionary.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/views/DataDictionaryView.ts frontend/src/views/ConnectionsBar.ts frontend/src/__tests__/dataDictionary.test.ts
git commit -m "feat(frontend): add DataDictionaryView and ConnectionsBar"
```

---

### Task 5: `CallGraphView` & `JclPipelineView` (Persistent Cytoscape)

**Files:**
- Create: `frontend/src/views/CallGraphView.ts`
- Create: `frontend/src/views/JclPipelineView.ts`
- Create: `frontend/src/__tests__/graphViews.test.ts`

**Interfaces:**
- Consumes: `CallGraphPayload`, `JclPayload` from `src/types/portal.ts`; `createCodeViewer` from `src/views/CodeViewer.ts`; global `cytoscape`.
- Produces: `CallGraphView` (`mount`, `selectRoutine`, `isAvailable`), `JclPipelineView` (`mount`, `isAvailable`).

- [ ] **Step 1: Write failing tests for persistent Cytoscape reuse and fallback**

In `graphViews.test.ts` (with a mocked `window.cytoscape` factory):
- Verify `CallGraphView.mount()` initializes `cytoscape(...)` once and reuses the same instance (`batch -> elements().remove() -> add(...)`) across consecutive program mounts.
- Verify `CallGraphView.isAvailable()` returns `false` cleanly when `window.cytoscape` is undefined (legacy fallback).
- Verify `JclPipelineView.mount(..., "jcl_steps")` renders the Steps & DD Allocations table with clickable `EXEC PGM` buttons.

- [ ] **Step 2: Run test to verify it fails**

Run: `npm --prefix frontend test -- graphViews.test.ts`
Expected: FAIL.

- [ ] **Step 3: Implement `CallGraphView.ts` and `JclPipelineView.ts`**

Port the persistent Cytoscape graph views, layout engine selector (`dagre`, `elk`, `breadthfirst`), `Fit`, routine/JCL inspectors, `Alt+C` split code pane, and cross-program `Open <PROGRAM>` jumps.

- [ ] **Step 4: Run test to verify pass**

Run: `npm --prefix frontend test -- graphViews.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/views/CallGraphView.ts frontend/src/views/JclPipelineView.ts frontend/src/__tests__/graphViews.test.ts
git commit -m "feat(frontend): add persistent Cytoscape CallGraphView and JclPipelineView"
```

---

### Task 6: Portal Entrypoint, Minimal `portal.html.j2`, Asset Packaging & Full Verification

**Files:**
- Create: `frontend/src/main.ts`
- Create: `frontend/src/styles/portal.css`
- Create: `frontend/src/__tests__/main.test.ts`
- Modify: `cobolscope/templates/portal.html.j2`
- Modify: `cobolscope/assets.py`
- Modify: `cobolscope/portal.py` (only if asset mode / inline fallback needs adjustment for `generate_portal(minimal_manifest)`)
- Modify: `.github/workflows/ci.yml` (add `npm --prefix frontend ci && npm --prefix frontend test && npm --prefix frontend run build` check)

**Interfaces:**
- Consumes: All modules from Tasks 1–5.
- Produces: `cobolscope/templates/assets/portal.bundle.js`, `cobolscope/templates/assets/portal.css`, and minimal `portal.html.j2`.

- [ ] **Step 1: Write failing integration test for `main.ts` bootstrap (single-program auto-open + legacy fallback)**

In `frontend/src/__tests__/main.test.ts`:
- Verify bootstrapping with 1 `SUCCESS` program and 0 jobs auto-opens that program and collapses the sidebar.
- Verify bootstrapping with >1 programs starts in blank state until a program is selected or hash is present.
- Verify `file://` / missing `unit_data` falls back cleanly to `#content-frame`.

- [ ] **Step 2: Implement `frontend/src/main.ts` and `frontend/src/styles/portal.css`**

Wire DOM bootstrap, `#btn-nav-back` / `#btn-nav-forward`, artifact tabs, `#program-connections-bar`, `CallGraphView`, `DataDictionaryView`, `JclPipelineView`, `CodeViewer`, and `iframe` fallback for legacy manifests.

- [ ] **Step 3: Build `portal.bundle.js` and `portal.css`**

Run: `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build`
Expected: `cobolscope/templates/assets/portal.bundle.js` and `cobolscope/templates/assets/portal.css` generated cleanly.

- [ ] **Step 4: Wire `cobolscope/templates/portal.html.j2` and `cobolscope/assets.py`**

Update `cobolscope/assets.py` so `copy_static_assets` copies `portal.bundle.js` and `portal.css` alongside `vendor.bundle.js`. Update `portal.html.j2` to load `assets/vendor.bundle.js`, `assets/portal.bundle.js`, and `assets/portal.css` (inlining `portal.bundle.js` / `portal.css` when `generate_portal(minimal_manifest)` is called standalone without an `assets/` directory, while keeping `show_portfolio_explorers` gated cleanly).

- [ ] **Step 5: Run full verification (TS + Python lint + Python tests)**

Run:
- `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build`
- `ruff check cobolscope tests`
- `pytest -q` (and Playwright UI tests in `tests/test_portal_ui_and_cli_fixes.py`)
Expected: All checks pass!

- [ ] **Step 6: Commit**

```bash
git add frontend/ cobolscope/templates/portal.html.j2 cobolscope/templates/assets/portal.bundle.js cobolscope/templates/assets/portal.css cobolscope/assets.py cobolscope/portal.py .github/workflows/ci.yml
git commit -m "feat(portal): switch portal shell to compiled TypeScript + Vite bundle"
```

---

> **Next Plans (After Milestone 1 Ships):**
> - **Milestone 2 Plan**: `cobol-rs` in-memory copybook API, authoritative IR v3 PIC/byte-offset geometry, and `wasm32` build.
> - **Milestone 3 Plan**: `data/copybooks.js` emission in `engine.py`, `frontend/src/wasm/irAdapter.ts`, and `LivePreview.ts`.
