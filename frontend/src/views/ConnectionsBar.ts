import type { JobEntry, PortfolioSummary, ProgramEntry } from "../types/portal";

export interface ConnectionsBarCallbacks {
  onSelectProgram: (progId: string) => void;
  onSelectJob: (jobName: string) => void;
}

interface PillSpec {
  text: string;
  title: string;
  onClick: () => void;
}

interface PillGroup {
  label: string;
  items: PillSpec[];
}

export interface ConnectionsBar {
  renderProgram: (
    prog: ProgramEntry,
    programs: ProgramEntry[],
    portfolio?: PortfolioSummary
  ) => void;
  renderJob: (job: JobEntry, programs: ProgramEntry[]) => void;
  clear: () => void;
}

export function createConnectionsBar(
  barEl: HTMLElement | null,
  callbacks: ConnectionsBarCallbacks
): ConnectionsBar {
  function renderPill(item: PillSpec): HTMLButtonElement {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "conn-pill";
    btn.textContent = item.text;
    btn.title = item.title;
    btn.onclick = item.onClick;
    return btn;
  }

  function renderGroups(groups: PillGroup[]): void {
    if (!barEl) return;
    const nonEmpty = groups.filter((g) => g.items.length > 0);
    if (nonEmpty.length === 0) {
      barEl.style.display = "none";
      barEl.replaceChildren();
      return;
    }

    const frag = document.createDocumentFragment();
    nonEmpty.forEach((group) => {
      const wrap = document.createElement("div");
      wrap.className = "conn-group";
      const lbl = document.createElement("span");
      lbl.className = "conn-label";
      lbl.textContent = group.label;
      wrap.appendChild(lbl);

      group.items.slice(0, 12).forEach((item) => wrap.appendChild(renderPill(item)));
      if (group.items.length > 12) {
        const more = document.createElement("span");
        more.className = "conn-more";
        more.textContent = `+${group.items.length - 12}`;
        wrap.appendChild(more);
      }
      frag.appendChild(wrap);
    });
    barEl.replaceChildren(frag);
    barEl.style.display = "flex";
  }

  return {
    renderProgram(prog, programs, portfolio) {
      const progIds = new Set(programs.map((p) => p.program_id));
      const jclItems: PillSpec[] = [];
      const seenJobs = new Set<string>();
      (prog.jcl_invocations || []).forEach((inv) => {
        if (!inv.job_name || seenJobs.has(inv.job_name)) return;
        seenJobs.add(inv.job_name);
        jclItems.push({
          text: inv.step_name ? `${inv.job_name}.${inv.step_name}` : inv.job_name,
          title: `Open JCL Job ${inv.job_name}`,
          onClick: () => callbacks.onSelectJob(inv.job_name),
        });
      });

      const bindings = Array.isArray(portfolio?.call_bindings) ? portfolio.call_bindings : [];
      const callees: PillSpec[] = [];
      const callers: PillSpec[] = [];
      const seenCallees = new Set<string>();
      const seenCallers = new Set<string>();

      bindings.forEach((b) => {
        const caller = b.caller_program || b.caller;
        const callee = b.callee_program || b.callee;
        if (caller === prog.program_id && callee && progIds.has(callee) && !seenCallees.has(callee)) {
          seenCallees.add(callee);
          callees.push({
            text: callee,
            title: `Jump to called program ${callee}`,
            onClick: () => callbacks.onSelectProgram(callee),
          });
        }
        if (callee === prog.program_id && caller && progIds.has(caller) && !seenCallers.has(caller)) {
          seenCallers.add(caller);
          callers.push({
            text: caller,
            title: `Jump to caller program ${caller}`,
            onClick: () => callbacks.onSelectProgram(caller),
          });
        }
      });

      renderGroups([
        { label: "JCL", items: jclItems },
        { label: "Calls", items: callees },
        { label: "Called by", items: callers },
      ]);
    },

    renderJob(job, programs) {
      const progIds = new Set(programs.map((p) => p.program_id));
      const seen = new Set<string>();
      const items: PillSpec[] = [];
      (job.programs_executed || []).forEach((pid) => {
        if (!pid || seen.has(pid) || !progIds.has(pid)) return;
        seen.add(pid);
        items.push({
          text: pid,
          title: `Jump to program ${pid}`,
          onClick: () => callbacks.onSelectProgram(pid),
        });
      });
      renderGroups([{ label: "Executes", items }]);
    },

    clear() {
      if (!barEl) return;
      barEl.style.display = "none";
      barEl.replaceChildren();
    },
  };
}
