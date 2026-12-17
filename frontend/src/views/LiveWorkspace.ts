import type { UnitLoader } from "../state/unitLoader";
import type { ManifestData } from "../types/portal";
import { createCodeViewer, type CodeViewer } from "./CodeViewer";
import {
  createLiveWorkspaceState,
  type WorkspaceDataset,
} from "./LiveWorkspaceState";
import type { WasmWorkerPool } from "../wasm/workerPool";

export type { WorkspaceDataset };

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
  openProgramInEditor: (programId: string) => void;
  destroy: () => void;
}

const DEBOUNCE_MS = 350;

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
  const builderMode = Boolean(baseManifest.batch_summary?.builder_mode);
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
      openProgramInEditor: () => {},
      destroy: () => {},
    };
  }

  let debounceTimer: ReturnType<typeof setTimeout> | null = null;
  let suppressEditorChange = false;

  let demoBtn: HTMLButtonElement | null = null;
  let tryBtn: HTMLButtonElement | null = null;

  let editorViewer: CodeViewer | null = null;
  let statusEl: HTMLElement | null = null;
  let progressWrapEl: HTMLElement | null = null;
  let progressFillEl: HTMLElement | null = null;
  let progressEl: HTMLElement | null = null;
  let jclNoticeEl: HTMLElement | null = null;
  let logListEl: HTMLElement | null = null;
  let readyCalloutEl: HTMLElement | null = null;
  let readySummaryEl: HTMLElement | null = null;
  let downloadZipBtn: HTMLButtonElement | null = null;
  let runAllBtn: HTMLButtonElement | null = null;
  let continueBtn: HTMLButtonElement | null = null;
  let filesBarEl: HTMLElement | null = null;
  let editorPaneEl: HTMLElement | null = null;
  let uploadPaneEl: HTMLElement | null = null;
  let editorBadgeEl: HTMLElement | null = null;
  let toggleEditorBtn: HTMLButtonElement | null = null;
  let fileInputEl: HTMLInputElement | null = null;
  let folderInputEl: HTMLInputElement | null = null;

  const logEntries: Array<{ text: string; level: "info" | "ok" | "err" }> = [];

  function setStatus(text: string, isError = false): void {
    if (!statusEl) return;
    statusEl.textContent = text;
    statusEl.classList.toggle("is-error", isError);
  }

  function appendLog(message: string, level: "info" | "ok" | "err"): void {
    const stamp = new Date().toTimeString().slice(0, 8);
    logEntries.push({ text: `[${stamp}] ${message}`, level });
    if (logEntries.length > 200) logEntries.shift();
    if (!logListEl) return;

    const item = document.createElement("div");
    item.className = `live-log-entry is-${level}`;
    if (level === "err" && message.includes(" -> ")) {
      const splitIdx = message.indexOf(" -> ");
      const titleEl = document.createElement("div");
      titleEl.className = "live-log-err-title";
      titleEl.textContent = `[${stamp}] ${message.slice(0, splitIdx)}`;
      const detailEl = document.createElement("pre");
      detailEl.className = "live-log-err-detail";
      detailEl.textContent = message.slice(splitIdx + 4);
      item.append(titleEl, detailEl);
    } else {
      item.textContent = `[${stamp}] ${message}`;
    }
    logListEl.appendChild(item);
    while (logListEl.childElementCount > 200 && logListEl.firstElementChild) {
      logListEl.removeChild(logListEl.firstElementChild);
    }
    logListEl.scrollTop = logListEl.scrollHeight;
  }

  function updateToggleState(active: boolean): void {
    if (demoBtn) demoBtn.hidden = !active;
    if (tryBtn) tryBtn.hidden = active;
  }

  function renderFilesBar(): void {
    if (!filesBarEl) return;
    const copybooks = state.getCopybooks();
    const copyKeys = Object.keys(copybooks).sort();
    filesBarEl.replaceChildren();
    if (copyKeys.length === 0) {
      filesBarEl.hidden = true;
      return;
    }
    filesBarEl.hidden = false;

    const grp = document.createElement("div");
    grp.className = "live-file-group";
    const lbl = document.createElement("span");
    lbl.className = "live-file-label";
    lbl.textContent = `Copybooks (${copyKeys.length}):`;
    grp.appendChild(lbl);

    copyKeys.forEach((name) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "live-file-chip is-copy";
      if (state.getActiveFileKind() === "copybook" && state.getActiveSourceName() === name) {
        btn.classList.add("active");
      }
      btn.textContent = name;
      btn.onclick = () => openEditorWithFile(name, copybooks[name] || "", "copybook");
      grp.appendChild(btn);
    });
    filesBarEl.appendChild(grp);
  }

  function syncUiState(): void {
    updateToggleState(state.isSandboxActive());
    const hasPrograms = state.hasPrograms();
    const parsedCount = state.getParsedProgramCount();

    if (downloadZipBtn) downloadZipBtn.disabled = !hasPrograms;
    if (runAllBtn) runAllBtn.hidden = state.getCobolSources().size === 0;
    if (readyCalloutEl) readyCalloutEl.hidden = parsedCount === 0;
    drawerHostEl.classList.toggle("has-ready", builderMode && parsedCount > 0);
    if (continueBtn) continueBtn.disabled = parsedCount === 0;
    if (readySummaryEl && parsedCount > 0) {
      readySummaryEl.textContent =
        parsedCount === 1
          ? "1 program parsed and ready to explore."
          : `${parsedCount} programs parsed and ready to explore.`;
    }
    renderFilesBar();
  }

  function setEditorVisible(visible: boolean): void {
    if (editorPaneEl) editorPaneEl.hidden = !visible;
    if (uploadPaneEl) uploadPaneEl.hidden = visible;
    if (toggleEditorBtn) {
      toggleEditorBtn.textContent = visible ? "Hide Editor" : "Paste / Write COBOL";
    }
  }

  function openEditorWithFile(name: string, content: string, kind: "cobol" | "copybook"): void {
    state.setActiveFile(name, kind);
    setEditorVisible(true);
    if (editorBadgeEl) editorBadgeEl.textContent = name;
    suppressEditorChange = true;
    try {
      editorViewer?.setSource(content);
    } finally {
      suppressEditorChange = false;
    }
    renderFilesBar();
  }

  function openProgramInEditor(programId: string): void {
    const found = state.getProgramSourceById(programId);
    if (found) {
      openEditorWithFile(found.name, found.content, "cobol");
    } else {
      setEditorVisible(true);
      if (editorBadgeEl) editorBadgeEl.textContent = `${programId}.cbl`;
    }
  }

  const state = createLiveWorkspaceState({
    demoMode,
    unitLoader,
    workerPool,
    getBaseManifest,
    applyWorkspaceDataset,
    onStatus: setStatus,
    onProgress: (text, percent) => {
      if (progressEl) progressEl.textContent = text;
      if (progressWrapEl) {
        progressWrapEl.hidden = !text && percent === undefined;
      }
      if (progressFillEl) {
        if (percent === null) {
          progressFillEl.classList.add("is-indeterminate");
          progressFillEl.style.width = "35%";
        } else {
          progressFillEl.classList.remove("is-indeterminate");
          const clamped = Math.max(0, Math.min(100, percent ?? 0));
          progressFillEl.style.width = `${clamped}%`;
        }
      }
    },
    onJclNotice: (text) => {
      if (!jclNoticeEl) return;
      if (!text) {
        jclNoticeEl.style.display = "none";
        jclNoticeEl.textContent = "";
      } else {
        jclNoticeEl.style.display = "block";
        jclNoticeEl.textContent = text;
      }
    },
    onLog: appendLog,
    onStateChange: syncUiState,
    onEditorLoadSource: (src) => {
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
    },
  });

  function scheduleEditorReparse(sourceText: string): void {
    if (!state.isSandboxActive()) return;
    if (debounceTimer) clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      void state.parseSingleSource(sourceText, state.getActiveSourceName());
    }, DEBOUNCE_MS);
  }

  function reparseCurrentFiles(): void {
    if (!state.isSandboxActive()) return;
    const sources = state.getCobolSources();
    if (sources.size > 0) {
      void state.runBatchOverMap(sources);
    } else if (editorViewer && editorViewer.getSource().trim().length > 0) {
      void state.parseSingleSource(editorViewer.getSource(), state.getActiveSourceName());
    }
  }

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
      tryBtn.title = "Analyze your own COBOL & copybooks privately in your browser";
      tryBtn.onclick = () => {
        void enterSandbox();
      };

      toggleHostEl.append(tryBtn, demoBtn);
    } else if (builderMode) {
      const backLink = document.createElement("a");
      backLink.href = "index.html";
      backLink.className = "tab-btn live-back-btn";
      backLink.style.textDecoration = "none";
      backLink.textContent = "← Back to Team Portal";
      toggleHostEl.appendChild(backLink);
    } else {
      const builderLink = document.createElement("a");
      builderLink.href = "builder.html";
      builderLink.className = "live-try-cta";
      builderLink.style.textDecoration = "none";
      builderLink.textContent = "Build Your Own Portal";
      builderLink.title = "Open the standalone self-service portal builder";
      toggleHostEl.appendChild(builderLink);
    }
  }

  function buildHeader(): HTMLElement {
    const header = document.createElement("div");
    header.className = "live-drawer-header";

    const titleWrap = document.createElement("div");
    titleWrap.className = "live-drawer-title-wrap";
    const title = document.createElement("strong");
    title.textContent = builderMode ? "Import COBOL & Export Portal (.zip)" : "Workspace Files";
    statusEl = document.createElement("span");
    statusEl.className = "live-status-pill";
    statusEl.textContent = "Ready";
    titleWrap.append(title, statusEl);

    const actions = document.createElement("div");
    actions.className = "live-drawer-actions";

    const formatSelect = document.createElement("select");
    formatSelect.className = "live-select";
    formatSelect.setAttribute("aria-label", "COBOL Source Format");
    formatSelect.innerHTML =
      `<option value="auto">Auto-detect Format</option>` +
      `<option value="fixed">Fixed Format</option>` +
      `<option value="variable">Variable / Free Format</option>` +
      `<option value="tandem">Tandem Format</option>`;
    formatSelect.value = state.getFormat();
    formatSelect.onchange = () => {
      const val = formatSelect.value;
      state.setFormat(
        val === "auto" || val === "variable" || val === "tandem" ? val : "fixed",
      );
      reparseCurrentFiles();
    };

    const tolerantLabel = document.createElement("label");
    tolerantLabel.className = "live-check-label";
    tolerantLabel.title = "Continue parsing and building graphs/dictionaries even when minor dialect syntax errors occur";
    const tolerantCheckbox = document.createElement("input");
    tolerantCheckbox.type = "checkbox";
    tolerantCheckbox.checked = state.getIgnoreSyntaxErrors();
    tolerantCheckbox.onchange = () => {
      state.setIgnoreSyntaxErrors(tolerantCheckbox.checked);
      reparseCurrentFiles();
    };
    tolerantLabel.append(tolerantCheckbox, "Tolerant syntax");

    runAllBtn = document.createElement("button");
    runAllBtn.type = "button";
    runAllBtn.className = "btn-secondary";
    runAllBtn.textContent = "Re-parse All";
    runAllBtn.hidden = true;
    runAllBtn.onclick = reparseCurrentFiles;

    downloadZipBtn = document.createElement("button");
    downloadZipBtn.type = "button";
    downloadZipBtn.className = "btn-primary";
    downloadZipBtn.textContent = "Download Portal (.zip)";
    downloadZipBtn.disabled = true;
    downloadZipBtn.onclick = () => {
      void state.exportPortalZip();
    };

    actions.append(formatSelect, tolerantLabel, runAllBtn, downloadZipBtn);
    header.append(titleWrap, actions);
    return header;
  }

  function buildEditorPane(): HTMLElement {
    const editorPane = document.createElement("div");
    editorPane.className = "live-editor-pane";
    editorPane.hidden = true;
    editorPaneEl = editorPane;

    const editorBar = document.createElement("div");
    editorBar.className = "ndict-code-header";

    editorBadgeEl = document.createElement("span");
    editorBadgeEl.className = "ndict-code-badge";
    editorBadgeEl.textContent = state.getActiveSourceName();

    const editorBarActions = document.createElement("div");
    editorBarActions.style.display = "flex";
    editorBarActions.style.gap = "6px";
    editorBarActions.style.alignItems = "center";

    const runFileBtn = document.createElement("button");
    runFileBtn.type = "button";
    runFileBtn.className = "btn-primary";
    runFileBtn.style.padding = "3px 10px";
    runFileBtn.style.fontSize = "11px";
    runFileBtn.textContent = "Parse & Generate Docs";
    runFileBtn.onclick = () => {
      if (!state.isSandboxActive() || !editorViewer) return;
      const src = editorViewer.getSource();
      const name = state.getActiveSourceName();
      if (state.getActiveFileKind() === "copybook") {
        state.setCopybook(name, src);
        renderFilesBar();
        if (state.getCobolSources().size > 0) {
          void state.runBatchOverMap(state.getCobolSources());
        }
      } else {
        state.setCobolSource(name, src);
        void state.parseSingleSource(src, name);
      }
    };

    const closeEditorBtn = document.createElement("button");
    closeEditorBtn.type = "button";
    closeEditorBtn.className = "btn-secondary";
    closeEditorBtn.style.padding = "2px 8px";
    closeEditorBtn.style.fontSize = "11px";
    closeEditorBtn.textContent = "Close";
    closeEditorBtn.onclick = () => {
      setEditorVisible(false);
    };

    editorBarActions.append(runFileBtn, closeEditorBtn);
    editorBar.append(editorBadgeEl, editorBarActions);

    const editorHost = document.createElement("div");
    editorHost.className = "live-editor-host";
    editorPane.append(editorBar, editorHost);

    editorViewer = createCodeViewer({
      container: editorHost,
      editable: true,
      onChange: (text) => {
        if (suppressEditorChange) return;
        const name = state.getActiveSourceName();
        if (state.getActiveFileKind() === "copybook") {
          state.setCopybook(name, text);
          return;
        }
        state.setCobolSource(name, text);
        if (text.trim().length === 0) return;
        scheduleEditorReparse(text);
      },
    });
    return editorPane;
  }

  function buildUploadPane(): HTMLElement {
    const uploadPane = document.createElement("div");
    uploadPane.className = "live-upload-pane";
    uploadPaneEl = uploadPane;

    const dropzone = document.createElement("div");
    dropzone.className = "live-dropzone";

    const heading = document.createElement("h2");
    heading.className = "live-dropzone-title";
    heading.textContent = "Drop your COBOL & copybooks here";

    const subtitle = document.createElement("p");
    subtitle.className = "live-dropzone-subtitle";
    subtitle.textContent = "Everything runs privately in your browser — nothing is uploaded.";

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
      void state.handleUploadedFiles(files);
    };

    folderInputEl = document.createElement("input");
    folderInputEl.type = "file";
    folderInputEl.setAttribute("webkitdirectory", "");
    folderInputEl.hidden = true;
    folderInputEl.onchange = () => {
      const files = folderInputEl?.files ? Array.from(folderInputEl.files) : [];
      if (folderInputEl) folderInputEl.value = "";
      void state.handleUploadedFiles(files);
    };

    const pickFilesBtn = document.createElement("button");
    pickFilesBtn.type = "button";
    pickFilesBtn.className = "btn-secondary";
    pickFilesBtn.textContent = "Upload Files";
    pickFilesBtn.onclick = () => fileInputEl?.click();

    const pickFolderBtn = document.createElement("button");
    pickFolderBtn.type = "button";
    pickFolderBtn.className = "btn-secondary";
    pickFolderBtn.textContent = "Upload Folder";
    pickFolderBtn.onclick = () => folderInputEl?.click();

    toggleEditorBtn = document.createElement("button");
    toggleEditorBtn.type = "button";
    toggleEditorBtn.className = "btn-secondary";
    toggleEditorBtn.textContent = "Paste / Write COBOL";
    toggleEditorBtn.onclick = () => {
      if (!editorPaneEl) return;
      if (editorPaneEl.hidden) {
        openEditorWithFile(state.nextBlankCobolFileName(), "", "cobol");
      } else {
        setEditorVisible(false);
      }
    };

    if (builderMode) toggleEditorBtn.hidden = true;

    uploadBtns.append(pickFilesBtn, pickFolderBtn, toggleEditorBtn, fileInputEl, folderInputEl);
    dropzone.append(heading, subtitle, uploadBtns);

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
      void state.handleUploadedFiles(files);
    };

    uploadPane.appendChild(dropzone);
    return uploadPane;
  }

  function buildActivityPane(): HTMLElement {
    const aside = document.createElement("aside");
    aside.className = "live-activity-pane";

    const paneHeader = document.createElement("div");
    paneHeader.className = "live-activity-header";
    paneHeader.textContent = "Processing Status";

    progressWrapEl = document.createElement("div");
    progressWrapEl.className = "live-progress-wrap";
    progressWrapEl.hidden = true;

    progressEl = document.createElement("div");
    progressEl.className = "live-progress-text";
    progressEl.setAttribute("data-live-progress", "");

    const progressTrack = document.createElement("div");
    progressTrack.className = "live-progress-track";
    progressFillEl = document.createElement("div");
    progressFillEl.className = "live-progress-fill";
    progressTrack.appendChild(progressFillEl);
    progressWrapEl.append(progressEl, progressTrack);

    jclNoticeEl = document.createElement("div");
    jclNoticeEl.className = "live-jcl-notice";
    jclNoticeEl.setAttribute("data-live-jcl-notice", "");
    jclNoticeEl.style.display = "none";

    logListEl = document.createElement("div");
    logListEl.className = "live-activity-log";
    logListEl.setAttribute("data-live-log", "");
    const emptyLine = document.createElement("div");
    emptyLine.className = "live-log-entry is-info";
    emptyLine.textContent = builderMode
      ? "Ready — drop or select your COBOL, copybook, and JCL files to generate an offline portal (.zip)."
      : "Ready — upload your COBOL or copybook files, or paste code to begin.";
    logListEl.appendChild(emptyLine);

    readyCalloutEl = document.createElement("div");
    readyCalloutEl.className = "live-ready-callout";
    readyCalloutEl.hidden = true;

    const readyTitle = document.createElement("strong");
    readyTitle.textContent = builderMode ? "Your portal ZIP is ready!" : "Your docs are ready!";
    readySummaryEl = document.createElement("p");
    readySummaryEl.className = "live-ready-summary";

    continueBtn = document.createElement("button");
    continueBtn.type = "button";
    continueBtn.className = "live-try-cta live-continue-btn";
    continueBtn.textContent = builderMode ? "Download Portal (.zip)" : "View Portal Results →";
    continueBtn.disabled = true;
    continueBtn.onclick = () => {
      if (builderMode) {
        void state.exportPortalZip();
      } else {
        state.openPortalResults();
      }
    };

    readyCalloutEl.append(readyTitle, readySummaryEl, continueBtn);
    if (!builderMode) {
      aside.append(paneHeader, progressWrapEl, jclNoticeEl, logListEl, readyCalloutEl);
    } else {
      aside.append(paneHeader, jclNoticeEl, logListEl);
    }
    return aside;
  }

  function renderDrawerDom(): void {
    drawerHostEl.replaceChildren();
    drawerHostEl.className = "live-workspace-drawer";

    filesBarEl = document.createElement("div");
    filesBarEl.className = "live-files-bar";
    filesBarEl.hidden = true;

    const body = document.createElement("div");
    body.className = "live-drawer-body";
    body.append(buildEditorPane(), buildUploadPane(), buildActivityPane());

    if (builderMode && readyCalloutEl && progressWrapEl) {
      drawerHostEl.append(buildHeader(), progressWrapEl, readyCalloutEl, filesBarEl, body);
    } else {
      drawerHostEl.append(buildHeader(), filesBarEl, body);
    }
  }

  async function enterSandbox(): Promise<void> {
    const parent = drawerHostEl.parentElement;
    if (parent) {
      for (const child of Array.from(parent.children)) {
        if (child !== drawerHostEl && child instanceof HTMLElement) {
          child.style.display = "none";
        }
      }
    }
    drawerHostEl.style.display = "flex";
    await state.enterSandbox();
  }

  function exitSandbox(): void {
    if (!state.isSandboxActive()) return;
    if (debounceTimer) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
    drawerHostEl.style.display = "none";
    state.exitSandbox();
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
    isSandboxMode: state.isSandboxActive,
    enterSandbox,
    exitSandbox,
    openProgramInEditor,
    destroy,
  };
}
