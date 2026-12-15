import type {
  ArtifactType,
  JobArtifactType,
  JobEntry,
  ManifestData,
  ProgramArtifactType,
  ProgramEntry,
  UnitScope,
} from "../types/portal";

export interface NavHistoryEntry {
  scope: UnitScope;
  id: string;
  artifact: ArtifactType;
}

export interface PortalState {
  programs: ProgramEntry[];
  jobs: JobEntry[];
  currentScope: UnitScope;
  selectedProgramId: string | null;
  selectedJobName: string | null;
  activeArtifactType: ArtifactType;
  searchQuery: string;
  statusFilter: "all" | "success" | "failed";
}

export type StoreListener = (state: PortalState) => void;

export interface PortalStore {
  getState: () => PortalState;
  subscribe: (fn: StoreListener) => () => void;
  getSelectedProgram: () => ProgramEntry | undefined;
  getSelectedJob: () => JobEntry | undefined;
  switchScope: (scope: UnitScope) => void;
  selectProgram: (progId: string, preferredArtifact?: ProgramArtifactType | null) => void;
  selectJob: (jobName: string, preferredArtifact?: JobArtifactType | null) => void;
  switchArtifact: (type: ProgramArtifactType) => void;
  setSearchQuery: (q: string) => void;
  setStatusFilter: (filter: "all" | "success" | "failed") => void;
  showBlankState: () => void;
  setDataset: (
    programs: ProgramEntry[],
    jobs: JobEntry[],
    activeProgramId?: string,
    preferredArtifact?: ProgramArtifactType | null
  ) => void;
  canNavBack: () => boolean;
  canNavForward: () => boolean;
  navBack: () => void;
  navForward: () => void;
  captureSelectionGuard: () => () => boolean;
  applyUrlHash: (hash: string) => boolean;
  buildUrlHash: () => string;
}

export function createPortalStore(manifest: ManifestData): PortalStore {
  const state: PortalState = {
    programs: manifest.programs || [],
    jobs: manifest.jobs || [],
    currentScope: "programs",
    selectedProgramId: null,
    selectedJobName: null,
    activeArtifactType: "call_graph",
    searchQuery: "",
    statusFilter: "all",
  };

  const listeners = new Set<StoreListener>();
  const navHistory: NavHistoryEntry[] = [];
  let navHistoryIndex = -1;
  let isRestoringHistory = false;

  function notify(): void {
    listeners.forEach((fn) => fn(state));
  }

  function pushNavHistory(scope: UnitScope, id: string, artifact: ArtifactType): void {
    if (isRestoringHistory || !id) return;
    const cur = navHistory[navHistoryIndex];
    if (cur && cur.scope === scope && cur.id === id && cur.artifact === artifact) return;
    if (navHistoryIndex < navHistory.length - 1) {
      navHistory.splice(navHistoryIndex + 1);
    }
    navHistory.push({ scope, id, artifact });
    navHistoryIndex = navHistory.length - 1;
  }

  function selectProgram(progId: string, preferredArtifact: ProgramArtifactType | null = null): void {
    const prog = state.programs.find((p) => p.program_id === progId);
    if (!prog) return;
    state.currentScope = "programs";
    state.selectedProgramId = progId;
    state.selectedJobName = null;

    const artifacts = prog.artifacts || {};
    const hasUnit = Boolean(artifacts.unit_data);
    const hasGraph = prog.has_call_graph ?? Boolean(hasUnit || artifacts.call_graph);
    const hasSource = Boolean(hasUnit || artifacts.source);
    const hasDict = Boolean(hasUnit || artifacts.data_dictionary_html || artifacts.data_dictionary);

    const targetArt = preferredArtifact ?? state.activeArtifactType;
    if (prog.status !== "SUCCESS") {
      if (
        targetArt === "call_graph" ||
        targetArt === "source" ||
        targetArt === "data_dictionary" ||
        targetArt === "workspace"
      ) {
        state.activeArtifactType = targetArt;
      }
    } else if (
      (targetArt === "call_graph" && hasGraph) ||
      (targetArt === "source" && hasSource) ||
      (targetArt === "data_dictionary" && hasDict) ||
      targetArt === "workspace"
    ) {
      state.activeArtifactType = targetArt as ProgramArtifactType;
    } else if (hasGraph) {
      state.activeArtifactType = "call_graph";
    } else if (hasDict) {
      state.activeArtifactType = "data_dictionary";
    } else if (hasSource) {
      state.activeArtifactType = "source";
    } else {
      state.activeArtifactType = "call_graph";
    }

    pushNavHistory("programs", progId, state.activeArtifactType);
    notify();
  }

  function selectJob(jobName: string, preferredArtifact: JobArtifactType | null = null): void {
    const job = state.jobs.find((j) => j.job_name === jobName);
    if (!job) return;
    state.currentScope = "jobs";
    state.selectedJobName = jobName;
    state.selectedProgramId = null;

    if (preferredArtifact && (["jcl_graph", "jcl_steps", "source"] as string[]).includes(preferredArtifact)) {
      state.activeArtifactType = preferredArtifact;
    } else {
      state.activeArtifactType = "jcl_graph";
    }

    pushNavHistory("jobs", jobName, state.activeArtifactType);
    notify();
  }

  function switchScope(scope: UnitScope): void {
    if (state.currentScope === scope) return;
    state.currentScope = scope;
    notify();
  }

  function switchArtifact(type: ProgramArtifactType): void {
    if (state.currentScope === "jobs") {
      if (type === "call_graph") state.activeArtifactType = "jcl_graph";
      else if (type === "data_dictionary") state.activeArtifactType = "jcl_steps";
      else state.activeArtifactType = "source";
      if (state.selectedJobName) {
        pushNavHistory("jobs", state.selectedJobName, state.activeArtifactType);
      }
      notify();
      return;
    }

    state.activeArtifactType = type;
    if (state.selectedProgramId) {
      pushNavHistory("programs", state.selectedProgramId, state.activeArtifactType);
    }
    notify();
  }

  function applyNavEntry(entry: NavHistoryEntry | undefined): void {
    if (!entry) return;
    isRestoringHistory = true;
    try {
      if (entry.scope === "jobs") {
        selectJob(entry.id, entry.artifact as JobArtifactType);
      } else {
        selectProgram(entry.id, entry.artifact as ProgramArtifactType);
      }
    } finally {
      isRestoringHistory = false;
      notify();
    }
  }

  function applyUrlHash(rawHash: string): boolean {
    const clean = rawHash.replace(/^#/, "");
    if (!clean) return false;
    const params = new URLSearchParams(clean);
    const jobName = params.get("job");
    const progId = params.get("program");
    const tab = params.get("tab");
    if (jobName) {
      selectJob(jobName, (tab as JobArtifactType) || null);
      return true;
    }
    if (progId) {
      selectProgram(progId, (tab as ProgramArtifactType) || null);
      return true;
    }
    return false;
  }

  function buildUrlHash(): string {
    const params = new URLSearchParams();
    if (state.currentScope === "jobs" && state.selectedJobName) {
      params.set("job", state.selectedJobName);
      params.set("tab", state.activeArtifactType);
    } else if (state.selectedProgramId) {
      params.set("program", state.selectedProgramId);
      params.set("tab", state.activeArtifactType);
    }
    const qs = params.toString();
    return qs ? `#${qs}` : "";
  }

  return {
    getState: () => state,
    subscribe: (fn) => {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    getSelectedProgram: () => state.programs.find((p) => p.program_id === state.selectedProgramId),
    getSelectedJob: () => state.jobs.find((j) => j.job_name === state.selectedJobName),
    switchScope,
    selectProgram,
    selectJob,
    switchArtifact,
    setSearchQuery: (q) => {
      state.searchQuery = q;
      notify();
    },
    setStatusFilter: (filter) => {
      state.statusFilter = filter;
      notify();
    },
    showBlankState: () => {
      state.selectedProgramId = null;
      state.selectedJobName = null;
      notify();
    },
    setDataset: (programs, jobs, activeProgramId, preferredArtifact = null) => {
      state.programs = programs;
      state.jobs = jobs;
      state.currentScope = "programs";
      state.selectedJobName = null;
      state.selectedProgramId = null;

      if (activeProgramId && programs.some((p) => p.program_id === activeProgramId)) {
        selectProgram(activeProgramId, preferredArtifact);
        return;
      }
      if (programs.length === 1 && jobs.length === 0) {
        selectProgram(programs[0].program_id, preferredArtifact);
        return;
      }
      if (preferredArtifact === "workspace") {
        state.activeArtifactType = "workspace";
      } else if (state.activeArtifactType === "workspace") {
        state.activeArtifactType = "call_graph";
      }
      notify();
    },
    canNavBack: () => navHistoryIndex > 0,
    canNavForward: () => navHistoryIndex >= 0 && navHistoryIndex < navHistory.length - 1,
    navBack: () => {
      if (navHistoryIndex <= 0) return;
      navHistoryIndex -= 1;
      applyNavEntry(navHistory[navHistoryIndex]);
    },
    navForward: () => {
      if (navHistoryIndex < 0 || navHistoryIndex >= navHistory.length - 1) return;
      navHistoryIndex += 1;
      applyNavEntry(navHistory[navHistoryIndex]);
    },
    captureSelectionGuard: () => {
      const snapScope = state.currentScope;
      const snapProg = state.selectedProgramId;
      const snapJob = state.selectedJobName;
      const snapArt = state.activeArtifactType;
      return () =>
        state.currentScope === snapScope &&
        state.selectedProgramId === snapProg &&
        state.selectedJobName === snapJob &&
        state.activeArtifactType === snapArt;
    },
    applyUrlHash,
    buildUrlHash,
  };
}
