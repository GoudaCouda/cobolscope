import type { PortalStore } from "../state/store";
import type { JobEntry, ProgramEntry } from "../types/portal";
import { escapeHtml } from "../utils/html";

export interface SidebarController {
  render: () => void;
  toggle: (forceOpen?: boolean) => void;
  collapse: () => void;
}

const SIDEBAR_RENDER_LIMIT = 250;

export interface SidebarOptions {
  onProgramClick?: (programId: string) => void;
}

export function mountSidebar(store: PortalStore, options?: SidebarOptions): SidebarController {
  const portalSidebar = document.getElementById("portal-sidebar");
  const sidebarSplitter = document.getElementById("sidebar-splitter");
  const sidebarTitle = document.getElementById("sidebar-title");
  const btnScopePrograms = document.getElementById("btn-scope-programs");
  const btnScopeJobs = document.getElementById("btn-scope-jobs");
  const progSearchInput = document.getElementById("prog-search") as HTMLInputElement | null;
  const searchClearBtn = document.getElementById("search-clear");
  const progCountLabel = document.getElementById("prog-count-label");
  const programListEl = document.getElementById("program-list");
  const sidebarToggleBtnLabel = document.getElementById("btn-toggle-sidebar-label");
  const filterAll = document.getElementById("filter-all");
  const filterSuccess = document.getElementById("filter-success");
  const filterFailed = document.getElementById("filter-failed");

  function createProgramItem(p: ProgramEntry, selectedId: string | null): HTMLElement {
    const item = document.createElement("div");
    item.className = "program-item" + (p.program_id === selectedId ? " active" : "");
    item.dataset.id = p.program_id;
    item.onclick = () => {
      if (options?.onProgramClick) {
        options.onProgramClick(p.program_id);
      } else {
        store.selectProgram(p.program_id);
        collapse();
      }
    };

    const hasGraph = Boolean(p.artifacts?.call_graph);
    const hasSource = Boolean(p.artifacts?.source);
    const hasDict = Boolean(p.artifacts?.data_dictionary_html || p.artifacts?.data_dictionary);
    const isOk = p.status === "SUCCESS";

    item.innerHTML = `
      <div class="program-item-header">
        <span class="program-id">${escapeHtml(p.program_id)}</span>
        <span class="badge ${isOk ? "badge-status-ok" : "badge-status-fail"}">${isOk ? "OK" : "ERR"}</span>
      </div>
      <div class="program-meta-row">
        ${
          isOk
            ? `
          <span class="badge badge-metric">${p.total_paragraphs || 0} routines</span>
          ${hasGraph ? '<span class="badge badge-artifact">Graph</span>' : ""}
          ${hasSource ? '<span class="badge badge-artifact">Source</span>' : ""}
          ${hasDict ? '<span class="badge badge-artifact">Dict</span>' : ""}
        `
            : `<span class="badge badge-status-fail">Parsing error</span>`
        }
      </div>
    `;
    return item;
  }

  function createJobItem(j: JobEntry, selectedJobName: string | null): HTMLElement {
    const item = document.createElement("div");
    item.className = "program-item" + (j.job_name === selectedJobName ? " active" : "");
    item.dataset.id = j.job_name;
    item.onclick = () => {
      store.selectJob(j.job_name);
      collapse();
    };
    const progsText = (j.programs_executed || []).slice(0, 3).join(", ");
    item.innerHTML = `
      <div class="program-item-header">
        <span class="program-id">${escapeHtml(j.job_name)}</span>
        <span class="badge badge-status-ok">${j.steps_count || 0} steps</span>
      </div>
      <div class="program-meta-row">
        ${progsText ? `<span class="badge badge-artifact">${escapeHtml(progsText)}</span>` : ""}
      </div>
    `;
    return item;
  }

  function render(): void {
    if (!programListEl) return;
    const st = store.getState();
    const q = st.searchQuery.toLowerCase().trim();

    btnScopePrograms?.classList.toggle("active", st.currentScope === "programs");
    btnScopeJobs?.classList.toggle("active", st.currentScope === "jobs");
    if (sidebarTitle) {
      sidebarTitle.textContent = st.currentScope === "programs" ? "PROGRAMS" : "JCL BATCH JOBS";
    }
    if (progSearchInput) {
      progSearchInput.placeholder =
        st.currentScope === "programs"
          ? "Search programs (ID, name)..."
          : "Search jobs (name, program)...";
    }
    if (sidebarToggleBtnLabel) {
      sidebarToggleBtnLabel.textContent = st.currentScope === "programs" ? "Programs" : "Jobs";
    }

    filterAll?.classList.toggle("active", st.statusFilter === "all");
    filterSuccess?.classList.toggle("active", st.statusFilter === "success");
    filterFailed?.classList.toggle("active", st.statusFilter === "failed");

    if (st.currentScope === "jobs") {
      const filteredJobs = st.jobs.filter((j) => {
        if (!q) return true;
        const matchName = j.job_name?.toLowerCase().includes(q);
        const matchProg = j.programs_executed?.some((p) => p.toLowerCase().includes(q));
        return Boolean(matchName || matchProg);
      });
      if (progCountLabel) {
        progCountLabel.textContent = `Showing ${filteredJobs.length} of ${st.jobs.length}`;
      }
      if (filteredJobs.length === 0) {
        programListEl.innerHTML =
          '<div style="padding:24px;text-align:center;color:var(--text-muted);font-size:12px;">No matching JCL jobs found.</div>';
        return;
      }
      const frag = document.createDocumentFragment();
      filteredJobs.forEach((j) => frag.appendChild(createJobItem(j, st.selectedJobName)));
      programListEl.replaceChildren(frag);
      return;
    }

    const filtered = st.programs.filter((p) => {
      if (st.statusFilter === "success" && p.status !== "SUCCESS") return false;
      if (st.statusFilter === "failed" && p.status === "SUCCESS") return false;
      if (!q) return true;
      return Boolean(p.program_id && p.program_id.toLowerCase().includes(q));
    });

    if (progCountLabel) {
      progCountLabel.textContent = `Showing ${filtered.length} of ${st.programs.length}`;
    }
    if (filtered.length === 0) {
      programListEl.innerHTML =
        '<div style="padding:24px;text-align:center;color:var(--text-muted);font-size:12px;">No matching programs found.</div>';
      return;
    }

    const visibleProgs = filtered.slice(0, SIDEBAR_RENDER_LIMIT);
    const frag = document.createDocumentFragment();
    visibleProgs.forEach((p) => frag.appendChild(createProgramItem(p, st.selectedProgramId)));

    if (filtered.length > visibleProgs.length) {
      const moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.className = "btn-secondary";
      moreBtn.style.cssText =
        "width:calc(100% - 16px); margin:8px; padding:6px 10px; font-size:12px;";
      moreBtn.textContent = `Show all ${filtered.length} programs (${filtered.length - visibleProgs.length} more)...`;
      moreBtn.onclick = () => {
        const allFrag = document.createDocumentFragment();
        filtered
          .slice(visibleProgs.length)
          .forEach((p) => allFrag.appendChild(createProgramItem(p, store.getState().selectedProgramId)));
        moreBtn.replaceWith(allFrag);
      };
      frag.appendChild(moreBtn);
    }

    programListEl.replaceChildren(frag);
  }

  function toggle(forceOpen?: boolean): void {
    if (!portalSidebar) return;
    const isCollapsed = portalSidebar.classList.contains("collapsed");
    const shouldOpen = forceOpen !== undefined ? forceOpen : isCollapsed;
    if (shouldOpen) {
      portalSidebar.classList.remove("collapsed");
      if (sidebarSplitter) sidebarSplitter.style.display = "block";
      const savedWidth = localStorage.getItem("cobolscope_portal_sidebar_width") || "320";
      portalSidebar.style.width = `${savedWidth}px`;
    } else {
      portalSidebar.classList.add("collapsed");
      if (sidebarSplitter) sidebarSplitter.style.display = "none";
    }
  }

  function collapse(): void {
    toggle(false);
  }

  btnScopePrograms?.addEventListener("click", () => store.switchScope("programs"));
  btnScopeJobs?.addEventListener("click", () => store.switchScope("jobs"));
  filterAll?.addEventListener("click", () => store.setStatusFilter("all"));
  filterSuccess?.addEventListener("click", () => store.setStatusFilter("success"));
  filterFailed?.addEventListener("click", () => store.setStatusFilter("failed"));

  let searchTimer: number | null = null;
  progSearchInput?.addEventListener("input", () => {
    const val = progSearchInput.value;
    if (searchClearBtn) searchClearBtn.style.display = val ? "inline-flex" : "none";
    if (searchTimer !== null) window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => {
      searchTimer = null;
      store.setSearchQuery(val);
    }, 120);
  });

  searchClearBtn?.addEventListener("click", () => {
    if (progSearchInput) progSearchInput.value = "";
    if (searchClearBtn) searchClearBtn.style.display = "none";
    store.setSearchQuery("");
  });

  store.subscribe(() => render());
  render();

  return { render, toggle, collapse };
}
