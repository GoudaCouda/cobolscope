import "./styles/portal.css";
import { createPortalStore } from "./state/store";
import { createUnitLoader } from "./state/unitLoader";
import type {
  CallBinding,
  JobArtifactType,
  JobEntry,
  ManifestData,
  ProgramArtifactType,
  ProgramEntry,
  UnitPayload,
  UnitScope,
} from "./types/portal";
import { escapeHtml } from "./utils/html";
import { createCallGraphView } from "./views/CallGraphView";
import { createCodeViewer, formatCodeLineHtml } from "./views/CodeViewer";
import { createConnectionsBar } from "./views/ConnectionsBar";
import { createDataDictionaryView } from "./views/DataDictionaryView";
import { createJclPipelineView } from "./views/JclPipelineView";
import { createLiveWorkspace, type LiveWorkspaceController } from "./views/LiveWorkspace";
import { createTabbedCodeHost } from "./views/TabbedCodeHost";
import { mountSidebar } from "./views/Sidebar";
import { createWasmWorkerPool } from "./wasm/workerPool";

const MAX_CACHED_FRAMES = 6;

export function bootstrapPortal(): void {
  const manifestEl = document.getElementById("cobolscope-manifest");
  if (!manifestEl) return;

  let manifestData: ManifestData = {};
  try {
    manifestData = JSON.parse((manifestEl.textContent || "{}").trim()) as ManifestData;
  } catch (err) {
    console.error("Failed to parse embedded manifest:", err);
  }

  const unitLoader = createUnitLoader(document);
  const store = createPortalStore(manifestData);
  let liveWorkspace: LiveWorkspaceController | null = null;
  const sidebar = mountSidebar(store, {
    onProgramClick: (pid) => {
      if (store.getState().activeArtifactType === "workspace" && liveWorkspace?.isSandboxMode()) {
        store.selectProgram(pid, "workspace");
        liveWorkspace.openProgramInEditor(pid);
        sidebar.collapse();
        return;
      }
      store.selectProgram(pid);
      sidebar.collapse();
    },
  });

  const portalSidebar = document.getElementById("portal-sidebar");
  const sidebarSplitter = document.getElementById("sidebar-splitter");
  const singlePaneView = document.getElementById("single-pane-view");
  const blankStateEl = document.getElementById("blank-state-container");
  const contentFrame = document.getElementById("content-frame") as HTMLIFrameElement | null;
  const nativeGraphEl = document.getElementById("native-graph-view");
  const nativeDictEl = document.getElementById("native-dict-view");
  const nativeJclEl = document.getElementById("native-jcl-view");
  const sourceContainer = document.getElementById("source-container");
  const portalSourceTbody = document.getElementById("portal-source-tbody");
  const portalSourceSearch = document.getElementById("portal-source-search") as HTMLInputElement | null;
  const sourceProgTitle = document.getElementById("sourceProgTitle");
  const messageContainer = document.getElementById("message-container");
  const messageTitle = document.getElementById("message-title");
  const messageText = document.getElementById("message-text");
  const messageTrace = document.getElementById("message-trace");
  const openTabBtn = document.getElementById("open-tab-btn") as HTMLAnchorElement | null;
  const tabGraph = document.getElementById("tab-graph") as HTMLButtonElement | null;
  const tabSource = document.getElementById("tab-source") as HTMLButtonElement | null;
  const tabDict = document.getElementById("tab-dict") as HTMLButtonElement | null;
  const tabWorkspace = document.getElementById("tab-workspace") as HTMLButtonElement | null;
  const btnNavBack = document.getElementById("btn-nav-back") as HTMLButtonElement | null;
  const btnNavForward = document.getElementById("btn-nav-forward") as HTMLButtonElement | null;
  const connectionsBarEl = document.getElementById("program-connections-bar");
  const demoControlsEl = document.getElementById("portal-demo-controls");
  const liveDrawerEl = document.getElementById("live-workspace-drawer");

  const framePool = new Map<string, HTMLIFrameElement>();
  let activeFrame: HTMLIFrameElement | null = contentFrame;
  let activeCallBindingsOverride: CallBinding[] | null = null;
  let datasetGeneration = 0;

  const getProgramIds = () => new Set(store.getState().programs.map((p) => p.program_id));

  const portalCodeHost = createTabbedCodeHost({
    tbody: portalSourceTbody,
    tabsEl: document.getElementById("portal-source-tabs"),
    hideTabsWhenSingle: true,
    lineIdPrefix: "portal-line-",
    getProgramIds,
    onSelectProgram: (pid) => {
      store.selectProgram(pid);
      sidebar.collapse();
    },
  });
  const portalCodeViewer = portalCodeHost.viewer;

  const connectionsBar = createConnectionsBar(connectionsBarEl, {
    onSelectProgram: (pid) => {
      store.selectProgram(pid);
      sidebar.collapse();
    },
    onSelectJob: (jname) => {
      store.selectJob(jname);
      sidebar.collapse();
    },
  });

  const callGraphView = createCallGraphView({
    getProgramIds,
    onSelectProgram: (pid) => {
      store.selectProgram(pid);
      sidebar.collapse();
    },
  });

  const dataDictView = createDataDictionaryView({
    onJumpToRoutine: (routine, section) => handleJumpToRoutine(routine, section),
    getProgramIds,
    onSelectProgram: (pid) => {
      store.selectProgram(pid);
      sidebar.collapse();
    },
  });

  const jclView = createJclPipelineView({
    getProgramIds,
    onSelectProgram: (pid) => {
      store.selectProgram(pid);
      sidebar.collapse();
    },
  });

  function hideAllViews(): void {
    if (contentFrame) contentFrame.style.display = "none";
    if (nativeGraphEl) nativeGraphEl.style.display = "none";
    if (nativeDictEl) nativeDictEl.style.display = "none";
    if (nativeJclEl) nativeJclEl.style.display = "none";
    if (sourceContainer) sourceContainer.style.display = "none";
    if (messageContainer) messageContainer.style.display = "none";
    if (liveDrawerEl) liveDrawerEl.style.display = "none";
    framePool.forEach((f) => {
      f.style.display = "none";
    });
  }

  function showCachedFrame(targetUrl: string): HTMLIFrameElement | null {
    hideAllViews();
    const existing = framePool.get(targetUrl);
    if (existing) {
      framePool.delete(targetUrl);
      framePool.set(targetUrl, existing);
      existing.style.display = "block";
      activeFrame = existing;
      return existing;
    }

    if (framePool.size >= MAX_CACHED_FRAMES) {
      const oldestKey = framePool.keys().next().value;
      if (oldestKey !== undefined) {
        const oldestFrame = framePool.get(oldestKey);
        framePool.delete(oldestKey);
        if (oldestFrame && oldestFrame !== contentFrame && oldestFrame.parentNode) {
          oldestFrame.parentNode.removeChild(oldestFrame);
        } else if (oldestFrame === contentFrame && contentFrame) {
          delete contentFrame.dataset.poolUrl;
          contentFrame.src = "about:blank";
        }
      }
    }

    let frame: HTMLIFrameElement;
    if (contentFrame && !contentFrame.dataset.poolUrl) {
      frame = contentFrame;
    } else {
      frame = document.createElement("iframe");
      frame.className = "portal-pooled-frame";
      singlePaneView?.appendChild(frame);
    }
    frame.dataset.poolUrl = targetUrl;
    frame.style.display = "block";
    frame.src = targetUrl;
    framePool.set(targetUrl, frame);
    activeFrame = frame;
    return frame;
  }

  function showErrorMessage(
    title: string,
    text: string,
    trace: string | null,
    retryProgramId?: string,
  ): void {
    hideAllViews();
    if (messageContainer) messageContainer.style.display = "flex";
    if (messageTitle) messageTitle.textContent = title;
    if (messageText) messageText.textContent = text;
    if (messageTrace) {
      if (trace) {
        messageTrace.style.display = "block";
        messageTrace.textContent = trace;
      } else {
        messageTrace.style.display = "none";
      }
    }
    const card = document.getElementById("message-card");
    const existingBtn = document.getElementById("message-retry-btn");
    if (existingBtn) existingBtn.remove();
    if (card && retryProgramId && liveWorkspace?.isSandboxMode()) {
      const btn = document.createElement("button");
      btn.id = "message-retry-btn";
      btn.type = "button";
      btn.className = "btn-primary";
      btn.style.marginTop = "14px";
      btn.textContent = "Fix in Manage Files →";
      btn.onclick = () => {
        store.switchArtifact("workspace");
        liveWorkspace?.openProgramInEditor(retryProgramId);
      };
      card.appendChild(btn);
    }
  }

  function applySourcePayload(label: string, payload: UnitPayload): void {
    portalCodeHost.setSources({
      mainLabel: label,
      mainSource: payload.source || "",
      copybooks: payload.copybook_sources || {},
      paragraphLocations: payload.data_dictionary?.paragraph_locations,
    });
  }

  function fetchSourceFallback(url: string, label: string): void {
    fetch(url)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.text();
      })
      .then((text) => {
        unitLoader.setCachedSource(url, text);
        portalCodeHost.setSources({ mainLabel: label, mainSource: text });
      })
      .catch(() => {
        showCachedFrame(url);
      });
  }

  function renderPortalSource(
    url: string,
    unitKey?: string,
    unitDataUrl?: string,
    label = "PROGRAM.cbl"
  ): void {
    hideAllViews();
    if (sourceContainer) sourceContainer.style.display = "flex";

    const cachedPayload = unitKey ? unitLoader.getCachedUnit(unitKey) : undefined;
    if (cachedPayload && typeof cachedPayload.source === "string") {
      applySourcePayload(label, cachedPayload);
      return;
    }

    const cached =
      (unitKey ? unitLoader.getCachedSource(unitKey) : undefined) ??
      unitLoader.getCachedSource(url);
    if (cached !== undefined) {
      portalCodeHost.setSources({ mainLabel: label, mainSource: cached });
      return;
    }

    if (unitKey && unitDataUrl) {
      portalCodeHost.setSources({ mainLabel: label, mainSource: "" });
      const isStillActive = store.captureSelectionGuard();
      unitLoader.loadUnit(unitKey, unitDataUrl).then((payload) => {
        if (!isStillActive()) return;
        if (payload && typeof payload.source === "string") {
          unitLoader.setCachedSource(unitKey, payload.source);
          applySourcePayload(label, payload);
        } else {
          fetchSourceFallback(url, label);
        }
      });
      return;
    }

    fetchSourceFallback(url, label);
  }

  function mountNativeArtifact(
    unitKey: string,
    unitDataUrl: string,
    tryMount: (payload: UnitPayload) => boolean,
    fallbackUrl: string
  ): void {
    const isStillActive = store.captureSelectionGuard();
    unitLoader.loadUnit(unitKey, unitDataUrl).then((payload) => {
      if (!isStillActive()) return;
      if (payload && tryMount(payload)) return;
      showCachedFrame(fallbackUrl);
    });
  }

  function renderActiveJob(job: JobEntry): void {
    if (tabGraph) tabGraph.textContent = "Pipeline Graph";
    if (tabDict) tabDict.textContent = "Steps & Datasets";
    if (tabSource) tabSource.textContent = "JCL Source";
    if (sourceProgTitle) sourceProgTitle.textContent = job.job_name || "";

    const artifacts = job.artifacts || {};
    const hasGraph = Boolean(artifacts.html || artifacts.graph);
    const hasSource = Boolean(artifacts.source);
    if (tabGraph) tabGraph.disabled = !hasGraph;
    if (tabDict) tabDict.disabled = !hasGraph;
    if (tabSource) tabSource.disabled = !hasSource;

    const art = store.getState().activeArtifactType;
    tabGraph?.classList.toggle("active", art === "jcl_graph");
    tabDict?.classList.toggle("active", art === "jcl_steps");
    tabSource?.classList.toggle("active", art === "source");

    connectionsBar.renderJob(job, store.getState().programs);

    let targetUrl: string | undefined;
    if (art === "jcl_graph") targetUrl = artifacts.html || artifacts.graph;
    else if (art === "jcl_steps") targetUrl = artifacts.html ? `${artifacts.html}#pane-steps` : artifacts.graph;
    else if (art === "source") targetUrl = artifacts.source;

    if (!targetUrl) {
      showErrorMessage("Artifact Not Generated", `No artifact available for job ${job.job_name}.`, null);
      if (openTabBtn) openTabBtn.style.display = "none";
      return;
    }

    if (openTabBtn) {
      openTabBtn.style.display = "inline-flex";
      openTabBtn.href = targetUrl;
    }

    if (art === "source") {
      renderPortalSource(targetUrl, `job:${job.job_name}`, artifacts.unit_data, `${job.job_name}.jcl`);
      return;
    }

    if ((art === "jcl_graph" || art === "jcl_steps") && artifacts.unit_data) {
      const requestedMode = art as JobArtifactType;
      mountNativeArtifact(
        `job:${job.job_name}`,
        artifacts.unit_data,
        (payload) => {
          if (!(payload.jcl_graph || payload.jcl_model) || !nativeJclEl) return false;
          hideAllViews();
          nativeJclEl.style.display = "flex";
          return jclView.mount(nativeJclEl, payload, requestedMode);
        },
        targetUrl
      );
      return;
    }

    showCachedFrame(targetUrl);
  }

  function renderActiveProgram(prog: ProgramEntry): void {
    if (tabGraph) tabGraph.textContent = "Call Graph";
    if (tabDict) tabDict.textContent = "Data Dictionary";
    if (tabSource) tabSource.textContent = "Source Code";
    if (sourceProgTitle) sourceProgTitle.textContent = prog.program_id || "";

    const artifacts = prog.artifacts || {};
    const hasGraph = Boolean(artifacts.call_graph);
    const hasSource = Boolean(artifacts.source);
    const hasDict = Boolean(artifacts.data_dictionary_html || artifacts.data_dictionary);
    if (tabGraph) tabGraph.disabled = !hasGraph;
    if (tabSource) tabSource.disabled = !hasSource;
    if (tabDict) tabDict.disabled = !hasDict;

    const art = store.getState().activeArtifactType;
    tabGraph?.classList.toggle("active", art === "call_graph");
    tabSource?.classList.toggle("active", art === "source");
    tabDict?.classList.toggle("active", art === "data_dictionary");

    const basePortfolio = window.COBOLSCOPE_PORTFOLIO_GRAPH || manifestData.portfolio;
    const portfolio =
      activeCallBindingsOverride !== null
        ? { ...basePortfolio, call_bindings: activeCallBindingsOverride }
        : basePortfolio;
    connectionsBar.renderProgram(prog, store.getState().programs, portfolio);

    if (prog.status !== "SUCCESS") {
      const errDetail =
        prog.error && prog.error !== "null" && prog.error !== "None"
          ? prog.error
          : "No specific error details reported by parser. Check copybook search paths (-I) or dialect syntax.";
      showErrorMessage(
        `Compilation / Parse Failure: ${prog.program_id}`,
        liveWorkspace?.isSandboxMode()
          ? `Could not parse ${prog.program_id}. Open Manage Files to inspect the source, add any missing copybooks, and retry.`
          : `Native COBOL parser (cobol-rs) could not parse ${prog.program_id}. This usually occurs when referenced copybooks are not in the copybook search paths (-I) or dialect syntax differs.`,
        errDetail,
        prog.program_id,
      );
      if (openTabBtn) openTabBtn.style.display = "none";
      return;
    }

    let targetUrl: string | undefined;
    if (art === "call_graph") targetUrl = artifacts.call_graph;
    else if (art === "source") targetUrl = artifacts.source;
    else if (art === "data_dictionary") {
      targetUrl = artifacts.data_dictionary_html || artifacts.data_dictionary;
    }

    if (!targetUrl) {
      showErrorMessage(
        "Artifact Not Generated",
        `No ${art.replace("_", " ")} artifact was produced for ${prog.program_id}.`,
        null
      );
      if (openTabBtn) openTabBtn.style.display = "none";
      return;
    }

    if (openTabBtn) {
      openTabBtn.style.display = "inline-flex";
      openTabBtn.href = targetUrl;
    }

    if (art === "source") {
      renderPortalSource(targetUrl, `program:${prog.program_id}`, artifacts.unit_data, `${prog.program_id}.cbl`);
      return;
    }

    if (art === "call_graph" && artifacts.unit_data && callGraphView.isAvailable()) {
      mountNativeArtifact(
        `program:${prog.program_id}`,
        artifacts.unit_data,
        (payload) => {
          if (!payload.call_graph || !nativeGraphEl) return false;
          hideAllViews();
          nativeGraphEl.style.display = "flex";
          return callGraphView.mount(
            nativeGraphEl,
            payload.call_graph,
            payload.source || "",
            payload.copybook_sources || {}
          );
        },
        targetUrl
      );
      return;
    }

    if (art === "data_dictionary" && artifacts.unit_data) {
      mountNativeArtifact(
        `program:${prog.program_id}`,
        artifacts.unit_data,
        (payload) => {
          if (!payload.data_dictionary || !nativeDictEl) return false;
          hideAllViews();
          nativeDictEl.style.display = "flex";
          dataDictView.mount(
            nativeDictEl,
            payload.data_dictionary,
            payload.source || "",
            payload.copybook_sources || {}
          );
          return true;
        },
        targetUrl
      );
      return;
    }

    showCachedFrame(targetUrl);
  }

  function showBlankState(): void {
    hideAllViews();
    connectionsBar.clear();
    if (tabGraph) {
      tabGraph.disabled = true;
      tabGraph.classList.remove("active");
    }
    if (tabSource) {
      tabSource.disabled = true;
      tabSource.classList.remove("active");
    }
    if (tabDict) {
      tabDict.disabled = true;
      tabDict.classList.remove("active");
    }
    if (openTabBtn) openTabBtn.style.display = "none";
    if (blankStateEl) blankStateEl.style.display = "flex";
  }

  let lastRenderedKey = "";

  function syncUiFromStore(): void {
    if (btnNavBack) btnNavBack.disabled = !store.canNavBack();
    if (btnNavForward) btnNavForward.disabled = !store.canNavForward();

    const st = store.getState();
    const renderKey = `${datasetGeneration}|${st.currentScope}|${st.selectedProgramId || ""}|${st.selectedJobName || ""}|${st.activeArtifactType}`;
    if (renderKey === lastRenderedKey) return;
    lastRenderedKey = renderKey;

    tabWorkspace?.classList.remove("active");
    if (st.currentScope === "jobs" && st.selectedJobName) {
      const job = store.getSelectedJob();
      if (job) {
        if (blankStateEl) blankStateEl.style.display = "none";
        renderActiveJob(job);
      }
    } else if (st.activeArtifactType === "workspace") {
      hideAllViews();
      connectionsBar.clear();
      if (blankStateEl) blankStateEl.style.display = "none";
      if (openTabBtn) openTabBtn.style.display = "none";
      const selectedProg = store.getSelectedProgram();
      const artifacts = selectedProg?.artifacts || {};
      if (tabGraph) {
        tabGraph.disabled = !artifacts.call_graph;
        tabGraph.classList.remove("active");
      }
      if (tabSource) {
        tabSource.disabled = !artifacts.source;
        tabSource.classList.remove("active");
      }
      if (tabDict) {
        tabDict.disabled = !(artifacts.data_dictionary_html || artifacts.data_dictionary);
        tabDict.classList.remove("active");
      }
      if (tabWorkspace) {
        tabWorkspace.hidden = false;
        tabWorkspace.classList.add("active");
      }
      if (liveDrawerEl) liveDrawerEl.style.display = "flex";
    } else if (st.selectedProgramId) {
      const prog = store.getSelectedProgram();
      if (prog) {
        if (blankStateEl) blankStateEl.style.display = "none";
        renderActiveProgram(prog);
      }
    } else {
      showBlankState();
    }

    const nextHash = store.buildUrlHash();
    if (nextHash && window.location.hash !== nextHash) {
      try {
        history.replaceState(null, "", nextHash);
      } catch {
        // Ignore history restrictions
      }
    }
  }

  function handleJumpToRoutine(routine: string, section?: string): void {
    if (!routine) return;
    store.switchArtifact("call_graph");
    if (callGraphView.isAvailable()) {
      window.setTimeout(() => {
        callGraphView.selectRoutine(routine);
      }, 60);
    }
    const sendSelection = () => {
      try {
        activeFrame?.contentWindow?.postMessage(
          { type: "COBOLSCOPE_SELECT_ROUTINE", routine, section },
          "*"
        );
      } catch {
        // Ignore cross-origin frame post errors
      }
    };
    sendSelection();
    window.setTimeout(sendSelection, 100);
    activeFrame?.addEventListener("load", sendSelection, { once: true });
  }

  // Sidebar splitter resize
  if (sidebarSplitter && portalSidebar) {
    let isDragging = false;
    sidebarSplitter.addEventListener("mousedown", () => {
      isDragging = true;
      sidebarSplitter.classList.add("dragging");
      document.body.style.cursor = "col-resize";
      document.body.style.userSelect = "none";
    });
    document.addEventListener("mousemove", (e) => {
      if (!isDragging) return;
      const clamped = Math.max(200, Math.min(540, e.clientX));
      portalSidebar.style.width = `${clamped}px`;
      localStorage.setItem("cobolscope_portal_sidebar_width", String(clamped));
    });
    document.addEventListener("mouseup", () => {
      if (!isDragging) return;
      isDragging = false;
      sidebarSplitter.classList.remove("dragging");
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    });
  }

  // Keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    if (e.altKey && e.key.toLowerCase() === "c") {
      e.preventDefault();
      callGraphView.toggleCodePane();
    } else if (e.key === "/" && document.activeElement?.tagName !== "INPUT") {
      e.preventDefault();
      sidebar.toggle(true);
      document.getElementById("prog-search")?.focus();
    } else if (e.key === "Escape") {
      const searchEl = document.getElementById("prog-search") as HTMLInputElement | null;
      if (searchEl && document.activeElement === searchEl && searchEl.value) {
        searchEl.value = "";
        store.setSearchQuery("");
      }
    }
  });

  window.addEventListener("message", (e) => {
    if (e.data && e.data.type === "COBOLSCOPE_JUMP_TO_ROUTINE") {
      handleJumpToRoutine(e.data.routine, e.data.section);
    }
  });

  window.addEventListener("hashchange", () => {
    store.applyUrlHash(window.location.hash);
  });

  // Expose compatibility globals for template inline handlers & unit tests
  const win = window as unknown as Record<string, unknown>;
  win.CobolScopeCodeViewer = { createCodeViewer, formatCodeLineHtml, escapeHtml };
  win.toggleSidebar = (forceOpen?: boolean) => sidebar.toggle(forceOpen);
  win.switchScope = (scope: UnitScope) => store.switchScope(scope);
  win.switchArtifact = (art: ProgramArtifactType) => store.switchArtifact(art);
  win.navBack = () => store.navBack();
  win.navForward = () => store.navForward();
  win.selectProgram = (pid: string, tab?: ProgramArtifactType | null) => {
    if (!tab && store.getState().activeArtifactType === "workspace" && liveWorkspace?.isSandboxMode()) {
      store.selectProgram(pid, "workspace");
      liveWorkspace.openProgramInEditor(pid);
      sidebar.collapse();
      return;
    }
    store.selectProgram(pid, tab || null);
    sidebar.collapse();
  };
  win.selectJob = (jname: string, tab?: JobArtifactType | null) => {
    store.selectJob(jname, tab || null);
    sidebar.collapse();
  };
  win.handleJumpToRoutine = handleJumpToRoutine;
  win.onPortalSourceSearch = (e: KeyboardEvent) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const val = (portalSourceSearch?.value || "").trim();
    if (val) portalCodeViewer.jumpOrSearch(val, { highlightMatch: true });
  };
  win.clearSearch = () => {
    const el = document.getElementById("prog-search") as HTMLInputElement | null;
    if (el) el.value = "";
    const clr = document.getElementById("search-clear");
    if (clr) clr.style.display = "none";
    store.setSearchQuery("");
  };
  win.setStatusFilter = (f: "all" | "success" | "failed") => store.setStatusFilter(f);

  store.subscribe(syncUiFromStore);

  if (demoControlsEl && liveDrawerEl) {
    const workerPool = createWasmWorkerPool();
    liveWorkspace = createLiveWorkspace({
      toggleHostEl: demoControlsEl,
      drawerHostEl: liveDrawerEl,
      unitLoader,
      workerPool,
      getBaseManifest: () => manifestData,
      applyWorkspaceDataset: (dataset) => {
        datasetGeneration += 1;
        lastRenderedKey = "";
        activeCallBindingsOverride = dataset.isSandbox ? dataset.callBindings : null;
        if (tabWorkspace) {
          tabWorkspace.hidden = !dataset.isSandbox;
          if (!dataset.isSandbox) tabWorkspace.classList.remove("active");
        }
        const nextJobs = dataset.isSandbox ? [] : (manifestData.jobs || []);
        const curArt = store.getState().activeArtifactType;
        let preferredArt: ProgramArtifactType | null = null;
        if (dataset.isSandbox) {
          if (dataset.openPortal) {
            preferredArt = "call_graph";
          } else if (dataset.programs.length === 0 || curArt === "workspace") {
            preferredArt = "workspace";
          } else if (
            curArt === "call_graph" ||
            curArt === "source" ||
            curArt === "data_dictionary"
          ) {
            preferredArt = curArt;
          }
        }
        store.setDataset(dataset.programs, nextJobs, dataset.activeProgramId, preferredArt);
        sidebar.render();
        if (!dataset.isSandbox && manifestData.batch_summary?.demo_mode) {
          sidebar.toggle(true);
        }
      },
    });
  }

  // Initial route selection
  const st = store.getState();
  if (window.location.hash && store.applyUrlHash(window.location.hash)) {
    sidebar.collapse();
  } else if (
    st.programs.length === 1 &&
    st.jobs.length === 0 &&
    st.programs[0].status === "SUCCESS"
  ) {
    store.selectProgram(st.programs[0].program_id);
    sidebar.collapse();
  } else if (st.programs.length > 0) {
    showBlankState();
  } else {
    showErrorMessage(
      "No Programs Found",
      "The batch manifest does not contain any COBOL programs.",
      null
    );
  }
  if (manifestData.batch_summary?.demo_mode) {
    sidebar.toggle(true);
  }
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrapPortal);
  } else {
    bootstrapPortal();
  }
}
