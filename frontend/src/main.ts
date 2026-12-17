import "./styles/portal.css";
import { dictionaryPayload, mountNativeDictionary } from "./views/NativeDictionary";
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
import { createPortalShell } from "./views/PortalShell";
import { createTabbedCodeHost } from "./views/TabbedCodeHost";
import { mountSidebar } from "./views/Sidebar";
import { createWasmWorkerPool } from "./wasm/workerPool";

export function bootstrapPortal(): void {
  const manifestEl = document.getElementById("cobolscope-manifest");
  if (!manifestEl) {
    const data = document.getElementById("cobolscope-dictionary");
    const view = document.getElementById("native-dict-view");
    if (data?.textContent && view) mountNativeDictionary(view, JSON.parse(data.textContent));
    return;
  }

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
  const portalSourceTbody = document.getElementById("portal-source-tbody");
  const portalSourceSearch = document.getElementById("portal-source-search") as HTMLInputElement | null;
  const sourceProgTitle = document.getElementById("sourceProgTitle");
  const tabGraph = document.getElementById("tab-graph") as HTMLButtonElement | null;
  const tabSource = document.getElementById("tab-source") as HTMLButtonElement | null;
  const tabDict = document.getElementById("tab-dict") as HTMLButtonElement | null;
  const tabWorkspace = document.getElementById("tab-workspace") as HTMLButtonElement | null;
  const btnNavBack = document.getElementById("btn-nav-back") as HTMLButtonElement | null;
  const btnNavForward = document.getElementById("btn-nav-forward") as HTMLButtonElement | null;
  const connectionsBarEl = document.getElementById("program-connections-bar");
  const demoControlsEl = document.getElementById("portal-demo-controls");
  const liveDrawerEl = document.getElementById("live-workspace-drawer");

  const shell = createPortalShell({
    unitLoader,
    isSandboxMode: () => Boolean(liveWorkspace?.isSandboxMode()),
    onRetryProgram: (pid) => {
      store.switchArtifact("workspace");
      liveWorkspace?.openProgramInEditor(pid);
    },
  });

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

  let pendingField: string | undefined;
  let pendingRoutine: string | undefined;
  const callGraphView = createCallGraphView({
    onSelectField: id => {
      pendingField = id;
      store.switchArtifact("data_dictionary");
    },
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
        shell.showErrorMessage(
          "Source Unavailable",
          `Could not load source file ${label}.`,
          null,
        );
      });
  }

  function renderPortalSource(
    url: string,
    unitKey?: string,
    unitDataUrl?: string,
    label = "PROGRAM.cbl",
  ): void {
    shell.showSourceView();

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
          if (!unitDataUrl && !url) {
      shell.showErrorMessage("Source Unavailable", `No source available for ${label}.`, null);
      return;
    }

    fetchSourceFallback(url, label);
        }
      });
      return;
    }

    if (!unitDataUrl && !url) {
      shell.showErrorMessage("Source Unavailable", `No source available for ${label}.`, null);
      return;
    }

    fetchSourceFallback(url, label);
  }

  function renderActiveJob(job: JobEntry): void {
    if (tabGraph) tabGraph.textContent = "Pipeline Graph";
    if (tabDict) tabDict.textContent = "Steps & Datasets";
    if (tabSource) tabSource.textContent = "JCL Source";
    if (sourceProgTitle) sourceProgTitle.textContent = job.job_name || "";

    const artifacts = job.artifacts || {};
    const hasUnit = Boolean(artifacts.unit_data);
    const hasGraph = Boolean(hasUnit || artifacts.html || artifacts.graph);
    const hasSource = Boolean(hasUnit || artifacts.source);
    if (tabGraph) tabGraph.disabled = !hasGraph;
    if (tabDict) tabDict.disabled = !hasGraph;
    if (tabSource) tabSource.disabled = !hasSource;

    const art = store.getState().activeArtifactType;
    tabGraph?.classList.toggle("active", art === "jcl_graph");
    tabDict?.classList.toggle("active", art === "jcl_steps");
    tabSource?.classList.toggle("active", art === "source");

    connectionsBar.renderJob(job, store.getState().programs);

    const targetUrl = artifacts.source || artifacts.html || artifacts.graph;
    if (!hasUnit && !targetUrl) {
      shell.showErrorMessage("Artifact Not Generated", `No artifact available for job ${job.job_name}.`, null);
      return;
    }

    if (art === "source") {
      renderPortalSource(artifacts.source || "", `job:${job.job_name}`, artifacts.unit_data, `${job.job_name}.jcl`);
      return;
    }

    if ((art === "jcl_graph" || art === "jcl_steps") && artifacts.unit_data) {
      const requestedMode = art as JobArtifactType;
      shell.mountNativeArtifact(
        `job:${job.job_name}`,
        artifacts.unit_data,
        store.captureSelectionGuard(),
        (payload) => {
          const jclEl = shell.getNativeJclEl();
          if (!(payload.jcl_graph || payload.jcl_model) || !jclEl) return false;
          const mounted = jclView.mount(jclEl, payload, requestedMode);
          if (mounted) shell.showNativeJcl();
          return mounted;
        },
      );
      return;
    }

    shell.showErrorMessage("Artifact Not Generated", `No native JCL data available for job ${job.job_name}.`, null);
  }

  function renderActiveProgram(prog: ProgramEntry): void {
    // Capture the destination in this guarded mount, even for a delayed unit load.
    const field = pendingField;
    const routine = pendingRoutine;
    pendingField = pendingRoutine = undefined;
    if (tabGraph) tabGraph.textContent = "Call Graph";
    if (tabDict) tabDict.textContent = "Data Dictionary";
    if (tabSource) tabSource.textContent = "Source Code";
    if (sourceProgTitle) sourceProgTitle.textContent = prog.program_id || "";

    const artifacts = prog.artifacts || {};
    const hasUnit = Boolean(artifacts.unit_data);
    const hasGraph = prog.has_call_graph ?? Boolean(hasUnit || artifacts.call_graph);
    const hasSource = Boolean(hasUnit || artifacts.source);
    const hasDict = Boolean(hasUnit || artifacts.data_dictionary_html || artifacts.data_dictionary);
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
      shell.showErrorMessage(
        `Compilation / Parse Failure: ${prog.program_id}`,
        liveWorkspace?.isSandboxMode()
          ? `Could not parse ${prog.program_id}. Open Manage Files to inspect the source, add any missing copybooks, and retry.`
          : `Native COBOL parser (cobol-rs) could not parse ${prog.program_id}. This usually occurs when referenced copybooks are not in the copybook search paths (-I) or dialect syntax differs.`,
        errDetail,
        prog.program_id,
      );
      return;
    }

    if (art === "source" && (hasSource || artifacts.source)) {
      renderPortalSource(
        artifacts.source || "",
        `program:${prog.program_id}`,
        artifacts.unit_data,
        `${prog.program_id}.cbl`,
      );
      return;
    }

    if (art === "call_graph" && artifacts.unit_data && callGraphView.isAvailable()) {
      shell.mountNativeArtifact(
        `program:${prog.program_id}`,
        artifacts.unit_data,
        store.captureSelectionGuard(),
        (payload) => {
          const graphEl = shell.getNativeGraphEl();
          if (!payload.call_graph || !graphEl) return false;
          shell.showNativeGraph();
          const ok = callGraphView.mount(
            graphEl,
            payload.call_graph,
            payload.source || "",
            payload.copybook_sources || {},
            payload.data_dictionary?.dictionary_rows,
          );
          if (ok && routine && !callGraphView.selectRoutine(routine)) {
            callGraphView.selectRoutine(routine.split(" > ").at(-1)!);
          }
          if (!ok) shell.hideAllViews();
          return ok;
        },
      );
      return;
    }

    if (art === "data_dictionary" && artifacts.unit_data) {
      shell.mountNativeArtifact(
        `program:${prog.program_id}`,
        artifacts.unit_data,
        store.captureSelectionGuard(),
        (payload) => {
          const dictEl = shell.getNativeDictEl();
          if (!payload.data_dictionary || !dictEl) return false;
          shell.showNativeDict();
          dataDictView.mount(
            dictEl,
            dictionaryPayload(payload.data_dictionary),
            payload.source || "",
            payload.copybook_sources || {},
            field,
          );
          return true;
        },
      );
      return;
    }

    shell.showErrorMessage(
      "Artifact Not Generated",
      `No ${art.replace("_", " ")} data was produced for ${prog.program_id}.`,
      null,
    );
  }

  function showBlankState(): void {
    shell.showBlankState();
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
      if (job) renderActiveJob(job);
    } else if (st.activeArtifactType === "workspace") {
      shell.showLiveDrawer();
      connectionsBar.clear();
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
    } else if (st.selectedProgramId) {
      const prog = store.getSelectedProgram();
      if (prog) renderActiveProgram(prog);
    } else {
      showBlankState();
    }

    if (!manifestData.batch_summary?.builder_mode) {
      const nextHash = store.buildUrlHash();
      if (nextHash && window.location.hash !== nextHash) {
        try {
          history.replaceState(null, "", nextHash);
        } catch {
          // Ignore history restrictions
        }
      }
    }
  }

  function handleJumpToRoutine(routine: string, section?: string): void {
    if (!routine) return;
    pendingRoutine = section ? `${section} > ${routine}` : routine;
    store.switchArtifact("call_graph");
  }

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
  } else if (st.programs.length === 0 && st.jobs.length > 0) {
    store.switchScope("jobs");
    if (st.jobs.length === 1) {
      store.selectJob(st.jobs[0].job_name);
      sidebar.collapse();
    } else {
      showBlankState();
    }
  } else if (st.programs.length > 0) {
    showBlankState();
  } else if (liveWorkspace && (manifestData.batch_summary?.builder_mode || manifestData.batch_summary?.wasm_enabled)) {
    void liveWorkspace.enterSandbox();
  } else {
    shell.showErrorMessage(
      "No Programs Found",
      "The batch manifest does not contain any COBOL programs.",
      null,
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
