import type { UnitLoader } from "../state/unitLoader";
import type {
  CallBinding,
  CobolRsIr,
  ManifestData,
  ProgramEntry,
  UnitPayload,
} from "../types/portal";
import { createCodeViewer, type CodeViewer } from "./CodeViewer";
import { adaptIrToUnitPayload } from "../wasm/irAdapter";
import {
  buildPortalZipBytes,
  buildStaticManifest,
  triggerBlobDownload,
} from "../wasm/portalExporter";
import type { WasmWorkerPool } from "../wasm/workerPool";

export interface WorkspaceDataset {
  programs: ProgramEntry[];
  callBindings: CallBinding[];
  activeProgramId?: string;
  isSandbox: boolean;
  openPortal?: boolean;
}

export interface LiveWorkspaceOptions {
  toggleHostEl: HTMLElement;
  drawerHostEl: HTMLElement;
  unitLoader: UnitLoader;
  workerPool: WasmWorkerPool;
  getBaseManifest: () => ManifestData;
  applyWorkspaceDataset: (dataset: WorkspaceDataset) => void;
}

export interface LiveWorkspaceController {
  isSandboxMode: () => boolean;
  enterSandbox: () => Promise<void>;
  exitSandbox: () => void;
  destroy: () => void;
}

const STARTER_COPYBOOK_NAME = "CUSTREC.cpy";
const STARTER_COPYBOOK_SOURCE = [
  "       01  CUST-RECORD.",
  "           05  CUST-ID          PIC X(8).",
  "           05  CUST-NAME        PIC X(24).",
  "           05  CUST-BALANCE     PIC S9(7)V99 COMP-3.",
].join("\n");

const STARTER_COBOL_NAME = "DEMOPLAY.cbl";
const STARTER_COBOL_SOURCE = [
  "       IDENTIFICATION DIVISION.",
  "       PROGRAM-ID. DEMOPLAY.",
  "       DATA DIVISION.",
  "       WORKING-STORAGE SECTION.",
  "       COPY CUSTREC.",
  "       01  WS-STATUS            PIC X(2) VALUE 'OK'.",
  "       PROCEDURE DIVISION.",
  "       MAIN-PARA.",
  "           MOVE '00001001' TO CUST-ID.",
  "           PERFORM VALIDATE-CUST.",
  "           STOP RUN.",
  "       VALIDATE-CUST.",
  "           IF CUST-ID = SPACES",
  "               MOVE 'ER' TO WS-STATUS",
  "           END-IF.",
].join("\n");

const DEBOUNCE_MS = 350;

function readCssOrScriptFallback(selector: string): Uint8Array {
  if (typeof document === "undefined") return new Uint8Array();
  const el = document.querySelector(selector);
  const text = el?.textContent || "";
  return new TextEncoder().encode(text);
}

async function loadCoreAssets(): Promise<Record<string, Uint8Array>> {
  const assetSpecs: Array<{ key: string; url: string; fallbackSelector?: string }> = [
    { key: "assets/portal.css", url: "assets/portal.css", fallbackSelector: "head style" },
    { key: "assets/vendor.bundle.js", url: "assets/vendor.bundle.js" },
    { key: "assets/portal.bundle.js", url: "assets/portal.bundle.js" },
  ];

  const assets: Record<string, Uint8Array> = {};
  await Promise.all(
    assetSpecs.map(async ({ key, url, fallbackSelector }) => {
      if (typeof fetch === "function") {
        try {
          const res = await fetch(url);
          if (res.ok) {
            assets[key] = new Uint8Array(await res.arrayBuffer());
            return;
          }
        } catch {
          // Fall back to inline/empty bytes when offline or in unit tests
        }
      }
      assets[key] = fallbackSelector ? readCssOrScriptFallback(fallbackSelector) : new Uint8Array();
    }),
  );
  return assets;
}

function formatWasmInitError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  const isFileProtocol =
    typeof window !== "undefined" && window.location?.protocol === "file:";
  if (isFileProtocol) {
    return `WASM unavailable over file:// (${raw}). Serve over HTTP / local server.`;
  }
  return `WASM init failed: ${raw}`;
}

function mergeCopybooks(
  bundled: Record<string, string>,
  sandbox: Record<string, string>,
): Record<string, string> {
  const merged: Record<string, string> = {};
  const sandboxLower = new Set(Object.keys(sandbox).map((k) => k.toLowerCase()));
  for (const [k, v] of Object.entries(bundled)) {
    if (!sandboxLower.has(k.toLowerCase())) {
      merged[k] = v;
    }
  }
  for (const [k, v] of Object.entries(sandbox)) {
    merged[k] = v;
  }
  return merged;
}

function deriveProgramStem(fileName: string): string {
  const normalized = fileName.replace(/\\/g, "/");
  const base = normalized.slice(normalized.lastIndexOf("/") + 1);
  return base.replace(/\.(cbl|cob|cobol|pco|sqb)$/i, "").toUpperCase() || "PROGRAM";
}

function collectFilesFromDataTransfer(dt: DataTransfer | null): File[] {
  if (!dt) return [];
  if (dt.files && dt.files.length > 0) {
    return Array.from(dt.files);
  }
  return [];
}

export function createLiveWorkspace(options: LiveWorkspaceOptions): LiveWorkspaceController {
  const {
    toggleHostEl,
    drawerHostEl,
    unitLoader,
    workerPool,
    getBaseManifest,
    applyWorkspaceDataset,
  } = options;

  const baseManifest = getBaseManifest();
  const demoMode = Boolean(baseManifest.batch_summary?.demo_mode);
  const wasmEnabled = Boolean(baseManifest.batch_summary?.wasm_enabled);

  if (!demoMode && !wasmEnabled) {
    toggleHostEl.replaceChildren();
    toggleHostEl.style.display = "none";
    drawerHostEl.replaceChildren();
    drawerHostEl.style.display = "none";
    return {
      isSandboxMode: () => false,
      enterSandbox: async () => {},
      exitSandbox: () => {},
      destroy: () => {},
    };
  }

  let sandboxActive = false;
  let initialized = false;
  let editorFormat: "fixed" | "variable" | "tandem" = "fixed";
  let ignoreSyntaxErrors = false;
  let activeEditorSourceName = STARTER_COBOL_NAME;
  let debounceTimer: ReturnType<typeof setTimeout> | null = null;
  let parseGeneration = 0;
  let suppressEditorChange = false;

  let sandboxPrograms: ProgramEntry[] = [];
  let sandboxCallBindings: CallBinding[] = [];
  let lastSandboxProgramId: string | undefined;
  const sandboxUnits = new Map<string, UnitPayload>();
  const sandboxCobolSources = new Map<string, string>();
  const sandboxCopybooks: Record<string, string> = {};
  const baseUnitBackup = new Map<string, UnitPayload>();

  let demoBtn: HTMLButtonElement | null = null;
  let tryBtn: HTMLButtonElement | null = null;
  let compactToggleBtn: HTMLButtonElement | null = null;

  let editorViewer: CodeViewer | null = null;
  let statusEl: HTMLElement | null = null;
  let progressEl: HTMLElement | null = null;
  let jclNoticeEl: HTMLElement | null = null;
  let downloadZipBtn: HTMLButtonElement | null = null;
  let runAllBtn: HTMLButtonElement | null = null;
  let continueBtn: HTMLButtonElement | null = null;
  let filesBarEl: HTMLElement | null = null;
  let editorPaneEl: HTMLElement | null = null;
  let toggleEditorBtn: HTMLButtonElement | null = null;
  let fileInputEl: HTMLInputElement | null = null;
  let folderInputEl: HTMLInputElement | null = null;
  let activeFileKind: "cobol" | "copybook" = "cobol";

  function renderToggleControls(): void {
    toggleHostEl.replaceChildren();
    toggleHostEl.style.display = "inline-flex";

    if (demoMode) {
      demoBtn = document.createElement("button");
      demoBtn.type = "button";
      demoBtn.className = "tab-btn live-back-btn";
      demoBtn.dataset.liveMode = "demo";
      demoBtn.textContent = "← Back to Bank of Z";
      demoBtn.hidden = true;
      demoBtn.onclick = () => exitSandbox();

      tryBtn = document.createElement("button");
      tryBtn.type = "button";
      tryBtn.className = "live-try-cta";
      tryBtn.dataset.liveMode = "sandbox";
      tryBtn.textContent = "Try Your Own Code";
      tryBtn.title = "Run CobolScope on your own COBOL & copybooks in-browser via WASM";
      tryBtn.onclick = () => {
        void enterSandbox();
      };

      toggleHostEl.append(tryBtn, demoBtn);
    } else {
      compactToggleBtn = document.createElement("button");
      compactToggleBtn.type = "button";
      compactToggleBtn.className = "tab-btn live-compact-btn";
      compactToggleBtn.textContent = "Local WASM Sandbox";
      compactToggleBtn.onclick = () => {
        if (sandboxActive) {
          exitSandbox();
        } else {
          void enterSandbox();
        }
      };
      toggleHostEl.appendChild(compactToggleBtn);
    }
  }

  function updateToggleState(): void {
    if (demoBtn) demoBtn.hidden = !sandboxActive;
    if (tryBtn) tryBtn.hidden = sandboxActive;
    if (compactToggleBtn) compactToggleBtn.classList.toggle("active", sandboxActive);
  }

  function setStatus(text: string, isError = false): void {
    if (!statusEl) return;
    statusEl.textContent = text;
    statusEl.classList.toggle("is-error", isError);
  }

  function getBaseCopybooks(): Record<string, string> {
    return demoMode ? {} : unitLoader.getCopybooks();
  }

  function updateDownloadZipState(): void {
    const hasPrograms = sandboxPrograms.length > 0;
    if (downloadZipBtn) {
      downloadZipBtn.disabled = !hasPrograms;
    }
    if (continueBtn) {
      continueBtn.disabled = !hasPrograms;
      continueBtn.hidden = !hasPrograms;
    }
    if (runAllBtn) {
      runAllBtn.hidden = sandboxCobolSources.size === 0;
    }
    renderFilesBar();
  }

  function openEditorWithFile(name: string, content: string, kind: "cobol" | "copybook"): void {
    activeEditorSourceName = name;
    activeFileKind = kind;
    if (editorPaneEl) editorPaneEl.hidden = false;
    if (toggleEditorBtn) toggleEditorBtn.textContent = "Hide Editor";
    suppressEditorChange = true;
    try {
      editorViewer?.setSource(content);
    } finally {
      suppressEditorChange = false;
    }
    renderFilesBar();
  }

  function renderFilesBar(): void {
    if (!filesBarEl) return;
    const cobolKeys = Array.from(sandboxCobolSources.keys()).sort();
    const copyKeys = Object.keys(sandboxCopybooks).sort();
    filesBarEl.replaceChildren();
    if (cobolKeys.length === 0 && copyKeys.length === 0) {
      filesBarEl.hidden = true;
      return;
    }
    filesBarEl.hidden = false;

    const statusById = new Map<string, string>();
    sandboxPrograms.forEach((p) => statusById.set(p.program_id, p.status));

    if (cobolKeys.length > 0) {
      const grp = document.createElement("div");
      grp.className = "live-file-group";
      const lbl = document.createElement("span");
      lbl.className = "live-file-label";
      lbl.textContent = "COBOL:";
      grp.appendChild(lbl);
      cobolKeys.forEach((name) => {
        const btn = document.createElement("button");
        btn.type = "button";
        const st = statusById.get(deriveProgramStem(name));
        btn.className = "live-file-chip";
        if (activeFileKind === "cobol" && activeEditorSourceName === name) btn.classList.add("active");
        if (st === "SUCCESS") btn.classList.add("is-ok");
        else if (st === "FAILED") btn.classList.add("is-err");
        btn.textContent = st === "SUCCESS" ? `${name} ✓` : st === "FAILED" ? `${name} ✗` : name;
        btn.onclick = () => {
          openEditorWithFile(name, sandboxCobolSources.get(name) || "", "cobol");
        };
        grp.appendChild(btn);
      });
      filesBarEl.appendChild(grp);
    }

    if (copyKeys.length > 0) {
      const grp = document.createElement("div");
      grp.className = "live-file-group";
      const lbl = document.createElement("span");
      lbl.className = "live-file-label";
      lbl.textContent = "Copybooks:";
      grp.appendChild(lbl);
      copyKeys.forEach((name) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "live-file-chip is-copy";
        if (activeFileKind === "copybook" && activeEditorSourceName === name) btn.classList.add("active");
        btn.textContent = name;
        btn.onclick = () => {
          openEditorWithFile(name, sandboxCopybooks[name] || "", "copybook");
        };
        grp.appendChild(btn);
      });
      filesBarEl.appendChild(grp);
    }
  }

  function backupBaseUnitIfNeeded(unitKey: string): void {
    if (baseUnitBackup.has(unitKey)) return;
    const existing = unitLoader.getCachedUnit(unitKey);
    if (existing) {
      baseUnitBackup.set(unitKey, existing);
    }
  }

  function applySandboxUnitsToLoader(): void {
    sandboxUnits.forEach((payload, unitKey) => {
      backupBaseUnitIfNeeded(unitKey);
      unitLoader.registerUnit(unitKey, payload);
    });
  }

  function restoreBaseUnitsInLoader(): void {
    sandboxUnits.forEach((_payload, unitKey) => {
      const backup = baseUnitBackup.get(unitKey);
      if (backup) {
        unitLoader.registerUnit(unitKey, backup);
      } else {
        unitLoader.removeUnit(unitKey);
      }
    });
  }

  function upsertSandboxProgram(
    programEntry: ProgramEntry,
    unitPayload: UnitPayload | null,
    bindings: CallBinding[],
  ): void {
    const idx = sandboxPrograms.findIndex((p) => p.program_id === programEntry.program_id);
    if (idx >= 0) {
      sandboxPrograms[idx] = programEntry;
    } else {
      sandboxPrograms.push(programEntry);
    }

    if (unitPayload) {
      const unitKey = `program:${programEntry.program_id}`;
      backupBaseUnitIfNeeded(unitKey);
      sandboxUnits.set(unitKey, unitPayload);
      unitLoader.registerUnit(unitKey, unitPayload);
    }

    const filteredBindings = sandboxCallBindings.filter(
      (b) => (b.caller_program || b.caller) !== programEntry.program_id,
    );
    sandboxCallBindings = [...filteredBindings, ...bindings];
    lastSandboxProgramId = programEntry.program_id;
  }

  async function parseSingleEditorSource(source: string, sourceName: string): Promise<void> {
    const gen = ++parseGeneration;
    setStatus(`Parsing ${sourceName}...`);
    const effectiveCopybooks = mergeCopybooks(getBaseCopybooks(), sandboxCopybooks);
    try {
      const irJson = await workerPool.parseProgram({
        source,
        sourceName,
        copybooksJson: JSON.stringify(effectiveCopybooks),
        format: editorFormat,
        ignoreSyntaxErrors,
      });
      if (gen !== parseGeneration) return;

      const ir = JSON.parse(irJson) as CobolRsIr;
      const adapted = adaptIrToUnitPayload(ir, source, sourceName);
      if (Object.keys(effectiveCopybooks).length > 0) {
        adapted.unitPayload.copybook_sources = effectiveCopybooks;
      }
      upsertSandboxProgram(adapted.programEntry, adapted.unitPayload, adapted.callBindings);
      updateDownloadZipState();
      setStatus(`Parsed ${adapted.programEntry.program_id}`);

      if (sandboxActive) {
        applyWorkspaceDataset({
          programs: [...sandboxPrograms],
          callBindings: [...sandboxCallBindings],
          activeProgramId: adapted.programEntry.program_id,
          isSandbox: true,
        });
      }
    } catch (err) {
      if (gen !== parseGeneration) return;
      const message = err instanceof Error ? err.message : String(err);
      const pid = deriveProgramStem(sourceName);
      upsertSandboxProgram(
        {
          program_id: pid,
          status: "FAILED",
          error: message,
        },
        null,
        [],
      );
      updateDownloadZipState();
      setStatus(`Parse error: ${message}`, true);
      if (sandboxActive) {
        applyWorkspaceDataset({
          programs: [...sandboxPrograms],
          callBindings: [...sandboxCallBindings],
          activeProgramId: pid,
          isSandbox: true,
        });
      }
    }
  }

  function scheduleEditorReparse(sourceText: string): void {
    if (!sandboxActive) return;
    if (debounceTimer) clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      void parseSingleEditorSource(sourceText, activeEditorSourceName);
    }, DEBOUNCE_MS);
  }

  async function handleUploadedFiles(fileList: File[]): Promise<void> {
    if (fileList.length === 0) return;
    try {
      await workerPool.ensureReady();
    } catch (err) {
      const msg = formatWasmInitError(err);
      setStatus(msg, true);
      if (jclNoticeEl) {
        jclNoticeEl.style.display = "block";
        jclNoticeEl.textContent = msg;
      }
      return;
    }

    const fileMap = new Map<string, string>();
    await Promise.all(
      fileList.map(async (file) => {
        const key = (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name;
        const text = await file.text();
        fileMap.set(key, text);
      }),
    );

    let hasNewCopybook = false;
    for (const [name, content] of fileMap.entries()) {
      const lower = name.toLowerCase();
      if (/\.(cbl|cob|cobol|pco|sqb)$/i.test(lower)) {
        sandboxCobolSources.set(name, content);
      } else if (/\.(cpy|copy)$/i.test(lower)) {
        hasNewCopybook = true;
      }
    }

    const batchInput = new Map<string, string>(fileMap);
    if (hasNewCopybook && sandboxCobolSources.size > 0) {
      for (const [cachedName, cachedSrc] of sandboxCobolSources.entries()) {
        if (!batchInput.has(cachedName)) {
          batchInput.set(cachedName, cachedSrc);
        }
      }
    }

    await runBatchOverMap(batchInput);
  }

  async function runBatchOverMap(batchInput: Map<string, string>): Promise<void> {
    if (batchInput.size === 0) return;
    if (progressEl) {
      progressEl.textContent = `0 / ${batchInput.size} files queued...`;
    }
    if (jclNoticeEl) {
      jclNoticeEl.style.display = "none";
      jclNoticeEl.textContent = "";
    }

    const mergedExistingCopybooks = mergeCopybooks(getBaseCopybooks(), sandboxCopybooks);
    const batchResult = await workerPool.parseBatch(
      batchInput,
      editorFormat,
      (done, total, currentFile) => {
        if (progressEl) {
          progressEl.textContent = `${done} / ${total} programs parsed (${currentFile})`;
        }
      },
      mergedExistingCopybooks,
      ignoreSyntaxErrors,
    );

    for (const [key, val] of Object.entries(batchResult.copybooks)) {
      if (!(key in getBaseCopybooks()) || key in sandboxCopybooks || !batchInput.has(key)) {
        sandboxCopybooks[key] = val;
      }
    }
    // Ensure any newly uploaded copybook from batchInput is tracked in sandboxCopybooks
    for (const [name, content] of batchInput.entries()) {
      const base = name.replace(/\\/g, "/").split("/").pop() || name;
      if (/\.(cpy|copy)$/i.test(base)) {
        for (const existingKey of Object.keys(sandboxCopybooks)) {
          if (existingKey.toLowerCase() === base.toLowerCase() && existingKey !== base) {
            delete sandboxCopybooks[existingKey];
          }
        }
        sandboxCopybooks[base] = content;
      }
    }

    if (batchResult.skippedJclFiles.length > 0 && jclNoticeEl) {
      jclNoticeEl.style.display = "block";
      jclNoticeEl.textContent = `Skipped ${batchResult.skippedJclFiles.length} JCL file(s) (${batchResult.skippedJclFiles.join(", ")}) — browser WASM parses COBOL & copybooks only.`;
    }

    const effectiveCopybooks = mergeCopybooks(getBaseCopybooks(), sandboxCopybooks);
    let firstParsedProgramId: string | undefined;
    for (const [fileName, irJson] of batchResult.results.entries()) {
      const ir = JSON.parse(irJson) as CobolRsIr;
      const src = batchInput.get(fileName) || sandboxCobolSources.get(fileName) || "";
      const adapted = adaptIrToUnitPayload(ir, src, fileName);
      if (Object.keys(effectiveCopybooks).length > 0) {
        adapted.unitPayload.copybook_sources = { ...effectiveCopybooks };
      }
      upsertSandboxProgram(adapted.programEntry, adapted.unitPayload, adapted.callBindings);
      if (!firstParsedProgramId) {
        firstParsedProgramId = adapted.programEntry.program_id;
        activeEditorSourceName = fileName;
        if (debounceTimer) {
          clearTimeout(debounceTimer);
          debounceTimer = null;
        }
        suppressEditorChange = true;
        try {
          editorViewer?.setSource(src);
        } finally {
          suppressEditorChange = false;
        }
      }
    }

    for (const [fileName, errMsg] of batchResult.errors.entries()) {
      const pid = deriveProgramStem(fileName);
      upsertSandboxProgram({ program_id: pid, status: "FAILED", error: errMsg }, null, []);
      if (!firstParsedProgramId) firstParsedProgramId = pid;
    }

    if (batchResult.results.size === 0 && batchResult.errors.size === 0 && progressEl) {
      const copyCount = Object.keys(sandboxCopybooks).length;
      progressEl.textContent =
        copyCount > 0
          ? `Copybook(s) saved (${copyCount} total). Drop or select a .cbl file to parse.`
          : "0 / 0 COBOL programs found in selection.";
    }

    updateDownloadZipState();
    setStatus(
      batchResult.results.size === 0 && batchResult.errors.size === 0
        ? `Saved ${Object.keys(sandboxCopybooks).length} copybook(s)`
        : `Batch complete: ${batchResult.results.size} parsed, ${batchResult.errors.size} failed`,
      batchResult.errors.size > 0,
    );

    if (sandboxActive && sandboxPrograms.length > 0) {
      applyWorkspaceDataset({
        programs: [...sandboxPrograms],
        callBindings: [...sandboxCallBindings],
        activeProgramId: firstParsedProgramId || lastSandboxProgramId,
        isSandbox: true,
      });
    }
  }

  function renderDrawerDom(): void {
    drawerHostEl.replaceChildren();
    drawerHostEl.className = "live-workspace-drawer";

    const header = document.createElement("div");
    header.className = "live-drawer-header";

    const titleWrap = document.createElement("div");
    titleWrap.className = "live-drawer-title-wrap";
    const title = document.createElement("strong");
    title.textContent = "Workspace Files";
    statusEl = document.createElement("span");
    statusEl.className = "live-status-pill";
    statusEl.textContent = "Ready";
    titleWrap.append(title, statusEl);

    const actions = document.createElement("div");
    actions.className = "live-drawer-actions";

    const formatSelect = document.createElement("select");
    formatSelect.className = "live-select";
    formatSelect.ariaLabel = "COBOL Source Format";
    formatSelect.innerHTML =
      `<option value="fixed">Fixed Format</option>` +
      `<option value="variable">Variable / Free Format</option>` +
      `<option value="tandem">Tandem Format</option>`;
    formatSelect.value = editorFormat;
    formatSelect.onchange = () => {
      const val = formatSelect.value;
      editorFormat = val === "variable" || val === "tandem" ? val : "fixed";
      if (!sandboxActive) return;
      if (sandboxCobolSources.size > 0) {
        void runBatchOverMap(sandboxCobolSources);
      } else if (editorViewer && editorViewer.getSource().trim().length > 0) {
        void parseSingleEditorSource(editorViewer.getSource(), activeEditorSourceName);
      }
    };

    const tolerantLabel = document.createElement("label");
    tolerantLabel.className = "live-check-label";
    tolerantLabel.title = "Continue parsing and building graphs/dictionaries even when minor dialect syntax errors occur";
    const tolerantCheckbox = document.createElement("input");
    tolerantCheckbox.type = "checkbox";
    tolerantCheckbox.checked = ignoreSyntaxErrors;
    tolerantCheckbox.onchange = () => {
      ignoreSyntaxErrors = tolerantCheckbox.checked;
      if (!sandboxActive) return;
      if (sandboxCobolSources.size > 0) {
        void runBatchOverMap(sandboxCobolSources);
      } else if (editorViewer && editorViewer.getSource().trim().length > 0) {
        void parseSingleEditorSource(editorViewer.getSource(), activeEditorSourceName);
      }
    };
    tolerantLabel.append(tolerantCheckbox, "Tolerant syntax");

    downloadZipBtn = document.createElement("button");
    downloadZipBtn.type = "button";
    downloadZipBtn.className = "tab-btn live-download-btn";
    downloadZipBtn.textContent = "Download Portal (.zip)";
    downloadZipBtn.disabled = true;

    runAllBtn = document.createElement("button");
    runAllBtn.type = "button";
    runAllBtn.className = "tab-btn";
    runAllBtn.textContent = "Run All";
    runAllBtn.hidden = true;
    runAllBtn.onclick = () => {
      if (!sandboxActive) return;
      if (sandboxCobolSources.size > 0) {
        void runBatchOverMap(sandboxCobolSources);
      } else if (editorViewer && editorViewer.getSource().trim().length > 0) {
        void parseSingleEditorSource(editorViewer.getSource(), activeEditorSourceName);
      }
    };
    downloadZipBtn.onclick = async () => {
      if (sandboxPrograms.length === 0) return;
      const staticManifest = buildStaticManifest(
        getBaseManifest(),
        sandboxPrograms,
        sandboxCallBindings,
        "CobolScope Sandbox Export",
      );
      const unitsRecord: Record<string, UnitPayload> = {};
      sandboxUnits.forEach((payload, key) => {
        unitsRecord[key] = payload;
      });
      const coreAssets = await loadCoreAssets();
      const htmlTemplate =
        typeof document !== "undefined"
          ? `<!DOCTYPE html>\n${document.documentElement.outerHTML}`
          : "<!DOCTYPE html><html><body></body></html>";
      const zipBytes = buildPortalZipBytes({
        htmlTemplate,
        manifest: staticManifest,
        units: unitsRecord,
        coreAssets,
      });
      triggerBlobDownload("cobolscope-portal.zip", zipBytes, "application/zip");
    };

    continueBtn = document.createElement("button");
    continueBtn.type = "button";
    continueBtn.className = "live-try-cta live-continue-btn";
    continueBtn.textContent = "View Portal Results →";
    continueBtn.hidden = true;
    continueBtn.disabled = true;
    continueBtn.onclick = () => {
      if (!sandboxActive || sandboxPrograms.length === 0) return;
      applyWorkspaceDataset({
        programs: [...sandboxPrograms],
        callBindings: [...sandboxCallBindings],
        activeProgramId: lastSandboxProgramId,
        isSandbox: true,
        openPortal: true,
      });
    };

    actions.append(formatSelect, tolerantLabel, runAllBtn, downloadZipBtn, continueBtn);
    header.append(titleWrap, actions);

    filesBarEl = document.createElement("div");
    filesBarEl.className = "live-files-bar";
    filesBarEl.hidden = true;

    const body = document.createElement("div");
    body.className = "live-drawer-body";

    const editorPane = document.createElement("div");
    editorPane.className = "live-editor-pane";
    editorPane.hidden = true;
    editorPaneEl = editorPane;

    const editorBar = document.createElement("div");
    editorBar.className = "live-editor-bar";
    const runFileBtn = document.createElement("button");
    runFileBtn.type = "button";
    runFileBtn.className = "tab-btn";
    runFileBtn.textContent = "Run File";
    runFileBtn.onclick = () => {
      if (!sandboxActive || !editorViewer) return;
      const src = editorViewer.getSource();
      if (activeFileKind === "copybook") {
        sandboxCopybooks[activeEditorSourceName] = src;
        if (sandboxCobolSources.size > 0) {
          void runBatchOverMap(sandboxCobolSources);
        }
      } else {
        sandboxCobolSources.set(activeEditorSourceName, src);
        void parseSingleEditorSource(src, activeEditorSourceName);
      }
    };
    const loadExampleBtn = document.createElement("button");
    loadExampleBtn.type = "button";
    loadExampleBtn.className = "tab-btn";
    loadExampleBtn.textContent = "Load Sample (DEMOPLAY.cbl)";
    loadExampleBtn.onclick = () => {
      if (!sandboxActive) return;
      if (Object.keys(sandboxCopybooks).length === 0) {
        sandboxCopybooks[STARTER_COPYBOOK_NAME] = STARTER_COPYBOOK_SOURCE;
      }
      sandboxCobolSources.set(STARTER_COBOL_NAME, STARTER_COBOL_SOURCE);
      openEditorWithFile(STARTER_COBOL_NAME, STARTER_COBOL_SOURCE, "cobol");
      void parseSingleEditorSource(STARTER_COBOL_SOURCE, STARTER_COBOL_NAME);
    };
    editorBar.append(runFileBtn, loadExampleBtn);

    const editorHost = document.createElement("div");
    editorHost.className = "live-editor-host";
    editorPane.append(editorBar, editorHost);

    editorViewer = createCodeViewer({
      container: editorHost,
      editable: true,
      onChange: (text) => {
        if (!suppressEditorChange) {
          if (activeFileKind === "copybook") {
            sandboxCopybooks[activeEditorSourceName] = text;
            return;
          }
          sandboxCobolSources.set(activeEditorSourceName, text);
          if (text.trim().length === 0) return;
          scheduleEditorReparse(text);
        }
      },
    });

    const uploadPane = document.createElement("div");
    uploadPane.className = "live-upload-pane";

    const dropzone = document.createElement("div");
    dropzone.className = "live-dropzone";
    dropzone.innerHTML = `
      <div class="live-dropzone-text">Drop <code>.cbl</code>, <code>.cpy</code>, or folders here</div>
    `;

    const uploadBtns = document.createElement("div");
    uploadBtns.className = "live-upload-buttons";

    fileInputEl = document.createElement("input");
    fileInputEl.type = "file";
    fileInputEl.multiple = true;
    fileInputEl.accept = ".cbl,.cob,.cobol,.pco,.sqb,.cpy,.copy,.jcl";
    fileInputEl.hidden = true;
    fileInputEl.onchange = () => {
      const files = fileInputEl?.files ? Array.from(fileInputEl.files) : [];
      if (fileInputEl) fileInputEl.value = "";
      void handleUploadedFiles(files);
    };

    folderInputEl = document.createElement("input");
    folderInputEl.type = "file";
    folderInputEl.setAttribute("webkitdirectory", "");
    folderInputEl.hidden = true;
    folderInputEl.onchange = () => {
      const files = folderInputEl?.files ? Array.from(folderInputEl.files) : [];
      if (folderInputEl) folderInputEl.value = "";
      void handleUploadedFiles(files);
    };

    const pickFilesBtn = document.createElement("button");
    pickFilesBtn.type = "button";
    pickFilesBtn.className = "tab-btn";
    pickFilesBtn.textContent = "Upload Files";
    pickFilesBtn.onclick = () => fileInputEl?.click();

    const pickFolderBtn = document.createElement("button");
    pickFolderBtn.type = "button";
    pickFolderBtn.className = "tab-btn";
    pickFolderBtn.textContent = "Upload Folder";
    pickFolderBtn.onclick = () => folderInputEl?.click();

    toggleEditorBtn = document.createElement("button");
    toggleEditorBtn.type = "button";
    toggleEditorBtn.className = "tab-btn";
    toggleEditorBtn.textContent = "Paste / Write COBOL";
    toggleEditorBtn.onclick = () => {
      if (!editorPaneEl || !toggleEditorBtn) return;
      const show = editorPaneEl.hidden;
      editorPaneEl.hidden = !show;
      toggleEditorBtn.textContent = show ? "Hide Editor" : "Paste / Write COBOL";
    };

    uploadBtns.append(pickFilesBtn, pickFolderBtn, toggleEditorBtn, fileInputEl, folderInputEl);
    dropzone.appendChild(uploadBtns);

    dropzone.ondragover = (ev) => {
      ev.preventDefault();
      dropzone.classList.add("drag-over");
    };
    dropzone.ondragleave = () => {
      dropzone.classList.remove("drag-over");
    };
    dropzone.ondrop = (ev) => {
      ev.preventDefault();
      dropzone.classList.remove("drag-over");
      const files = collectFilesFromDataTransfer(ev.dataTransfer);
      void handleUploadedFiles(files);
    };

    progressEl = document.createElement("div");
    progressEl.className = "live-progress-text";
    progressEl.setAttribute("data-live-progress", "");

    jclNoticeEl = document.createElement("div");
    jclNoticeEl.className = "live-jcl-notice";
    jclNoticeEl.setAttribute("data-live-jcl-notice", "");
    jclNoticeEl.style.display = "none";

    uploadPane.append(dropzone, progressEl, jclNoticeEl);
    body.append(editorPane, uploadPane);
    drawerHostEl.append(header, filesBarEl, body);
  }

  async function enterSandbox(): Promise<void> {
    sandboxActive = true;
    updateToggleState();
    drawerHostEl.style.display = "flex";
    setStatus("Loading WASM...");

    try {
      await workerPool.ensureReady();
    } catch (err) {
      if (!sandboxActive) return;
      const msg = formatWasmInitError(err);
      setStatus(msg, true);
      if (jclNoticeEl) {
        jclNoticeEl.style.display = "block";
        jclNoticeEl.textContent = msg;
      }
      return;
    }

    if (!sandboxActive) return;
    if (jclNoticeEl && jclNoticeEl.textContent?.startsWith("WASM ")) {
      jclNoticeEl.style.display = "none";
      jclNoticeEl.textContent = "";
    }

    if (!initialized) {
      initialized = true;
      setStatus("Ready — upload files or paste COBOL");
      applyWorkspaceDataset({
        programs: [],
        callBindings: [],
        activeProgramId: undefined,
        isSandbox: true,
      });
      return;
    }

    setStatus(lastSandboxProgramId ? `Ready (${lastSandboxProgramId})` : "Ready");
    applySandboxUnitsToLoader();
    applyWorkspaceDataset({
      programs: [...sandboxPrograms],
      callBindings: [...sandboxCallBindings],
      activeProgramId: lastSandboxProgramId,
      isSandbox: true,
      openPortal: sandboxPrograms.length > 0,
    });
  }

  function exitSandbox(): void {
    if (!sandboxActive) return;
    sandboxActive = false;
    if (debounceTimer) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
    updateToggleState();
    drawerHostEl.style.display = "none";

    restoreBaseUnitsInLoader();
    const manifest = getBaseManifest();
    applyWorkspaceDataset({
      programs: [...(manifest.programs || [])],
      callBindings: [...(manifest.portfolio?.call_bindings || [])],
      isSandbox: false,
    });
  }

  function destroy(): void {
    if (debounceTimer) clearTimeout(debounceTimer);
    editorViewer?.destroy();
    toggleHostEl.replaceChildren();
    drawerHostEl.replaceChildren();
  }

  renderToggleControls();
  renderDrawerDom();
  drawerHostEl.style.display = "none";

  return {
    isSandboxMode: () => sandboxActive,
    enterSandbox,
    exitSandbox,
    destroy,
  };
}
