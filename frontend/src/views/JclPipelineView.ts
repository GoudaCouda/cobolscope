import type { JobArtifactType, JclModel, UnitPayload } from "../types/portal";
import { escapeHtml } from "../utils/html";

interface CyInstance {
  on: (event: string, selectorOrFn: string | ((evt: { target: unknown }) => void), fn?: (evt: { target: { data: () => Record<string, unknown> } }) => void) => void;
  batch: (fn: () => void) => void;
  elements: () => { remove: () => void; length: number };
  add: (elements: Record<string, unknown>[]) => void;
  resize: () => void;
  fit: (eles?: unknown, padding?: number) => void;
  zoom?: (level?: number) => number;
  center?: (eles?: unknown) => void;
  layout: (opts: Record<string, unknown>) => { run: () => void };
}

type CyFactory = (opts: Record<string, unknown>) => CyInstance;

export interface JclPipelineViewOptions {
  getProgramIds: () => Set<string>;
  onSelectProgram: (progId: string) => void;
}

export interface JclPipelineView {
  isAvailable: () => boolean;
  mount: (container: HTMLElement, payload: UnitPayload, mode: JobArtifactType) => boolean;
}

export function createJclPipelineView(options: JclPipelineViewOptions): JclPipelineView {
  let cy: CyInstance | null = null;
  let currentEngine = "elk";

  function buildShell(container: HTMLElement): void {
    if (container.dataset.initialized === "1") return;
    container.dataset.initialized = "1";
    container.innerHTML = `
      <div class="ngraph-toolbar">
        <div class="ngraph-stats" id="njcl-stats"></div>
        <div class="ngraph-controls">
          <select id="njcl-engine" class="ndict-select" title="JCL Layout Engine">
            <option value="elk">ELK (Layered)</option>
            <option value="dagre">Dagre (Hierarchical)</option>
            <option value="breadthfirst">Breadthfirst</option>
          </select>
          <button type="button" id="njcl-fit" class="btn-secondary" style="padding:4px 10px;font-size:12px;">Fit</button>
        </div>
      </div>
      <div class="ngraph-workspace" id="njcl-graph-pane">
        <div class="ngraph-canvas-wrap">
          <div id="njcl-cy" class="ngraph-cy"></div>
          <div id="njcl-inspector" class="ngraph-inspector" style="display:none;"></div>
        </div>
      </div>
      <div class="ndict-table-wrap" id="njcl-steps-pane" style="display:none;">
        <table class="ndict-table">
          <thead>
            <tr>
              <th style="width:60px;text-align:center;">#</th>
              <th style="width:140px;">Step Name</th>
              <th style="width:140px;">Target / PGM</th>
              <th>DD Allocations</th>
            </tr>
          </thead>
          <tbody id="njcl-steps-tbody"></tbody>
        </table>
      </div>
    `;

    document.getElementById("njcl-fit")?.addEventListener("click", fitGraph);
    document.getElementById("njcl-engine")?.addEventListener("change", (e) => {
      currentEngine = (e.target as HTMLSelectElement).value || "elk";
      runLayout();
    });
  }

  function getCytoStyle(): Record<string, unknown>[] {
    return [
      {
        selector: "node",
        style: {
          "background-color": "#ffffff",
          "border-color": "#94a3b8",
          "border-width": 1.5,
          color: "#0f172a",
          label: "data(label)",
          "font-size": 11,
          "font-family": "ui-monospace, SFMono-Regular, Menlo, monospace",
          "text-valign": "center",
          "text-halign": "center",
          shape: "round-rectangle",
          width: "label",
          height: 30,
          padding: "10px",
          "text-wrap": "wrap",
          "text-max-width": 180,
        },
      },
      {
        selector: "node[node_type = 'step']",
        style: { "border-color": "#0056b3", "border-width": 2, "background-color": "#ebf3fc", "font-weight": 700 },
      },
      {
        selector: "node[node_type = 'dataset']",
        style: { shape: "barrel", "border-color": "#0f766e", "background-color": "#f0fdfa" },
      },
      {
        selector: "node[is_temp]",
        style: { "border-style": "dashed", "border-color": "#d97706", "background-color": "#fffbeb" },
      },
      {
        selector: "node:selected",
        style: { "border-color": "#1d4ed8", "border-width": 3 },
      },
      {
        selector: "edge",
        style: {
          width: 1.6,
          "line-color": "#94a3b8",
          "target-arrow-color": "#94a3b8",
          "target-arrow-shape": "triangle",
          "curve-style": "bezier",
          label: "data(label)",
          "font-size": 9,
          "text-background-color": "#ffffff",
          "text-background-opacity": 0.9,
          "text-background-padding": "2px",
        },
      },
    ];
  }

  function ensureCy(): CyInstance | null {
    const factory = window.cytoscape as CyFactory | undefined;
    if (typeof factory !== "function") return null;
    if (cy) return cy;
    const el = document.getElementById("njcl-cy");
    if (!el) return null;

    cy = factory({
      container: el,
      elements: [],
      style: getCytoStyle(),
      wheelSensitivity: 0.25,
      minZoom: 0.08,
      maxZoom: 3,
    });

    cy.on("tap", "node", (evt) => {
      const d = evt.target.data() || {};
      const insp = document.getElementById("njcl-inspector");
      if (!insp) return;
      const progIds = options.getProgramIds();
      const targetPgm = String(d.target || d.program || "");
      const canOpenProg = Boolean(targetPgm && progIds.has(targetPgm));
      insp.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">
          <strong style="font-family:monospace;font-size:13px;">${escapeHtml(d.label || d.id)}</strong>
          <button type="button" id="njcl-insp-close" class="btn-secondary" style="padding:2px 6px;font-size:11px;">×</button>
        </div>
        <div style="font-size:11px;color:var(--text-secondary);margin-bottom:6px;">
          ${d.node_type ? `<span>Type: <b>${escapeHtml(d.node_type)}</b></span> ` : ""}
          ${d.dsn ? `<span>DSN: <b>${escapeHtml(d.dsn)}</b></span> ` : ""}
          ${targetPgm ? `<span>PGM: <b>${escapeHtml(targetPgm)}</b></span>` : ""}
        </div>
        ${canOpenProg ? `<button type="button" class="conn-pill" id="njcl-open-pgm" data-prog="${escapeHtml(targetPgm)}">Open ${escapeHtml(targetPgm)}</button>` : ""}
      `;
      insp.style.display = "block";
      document.getElementById("njcl-insp-close")?.addEventListener("click", () => {
        insp.style.display = "none";
      });
      document.getElementById("njcl-open-pgm")?.addEventListener("click", () => {
        if (targetPgm) options.onSelectProgram(targetPgm);
      });
    });

    cy.on("tap", (evt) => {
      if (evt.target === cy) {
        const insp = document.getElementById("njcl-inspector");
        if (insp) insp.style.display = "none";
      }
    });

    return cy;
  }

  function fitGraph(): void {
    if (!cy) return;
    cy.fit(undefined, 48);
    if (typeof cy.zoom === "function" && cy.zoom() > 0.9) {
      cy.zoom(0.9);
      cy.center?.();
    }
  }

  function runLayout(): void {
    if (!cy || cy.elements().length === 0) return;
    let opts: Record<string, unknown> = {
      name: "breadthfirst",
      directed: true,
      padding: 28,
      animate: false,
    };
    if (currentEngine === "elk" && typeof window.ELK !== "undefined") {
      opts = {
        name: "elk",
        elk: { algorithm: "layered", "elk.direction": "RIGHT" },
        padding: 28,
        animate: false,
      };
    } else if (currentEngine === "dagre" && typeof window.dagre !== "undefined") {
      opts = { name: "dagre", rankDir: "LR", nodeSep: 36, rankSep: 54, padding: 28, animate: false };
    }
    try {
      cy.layout(opts).run();
      fitGraph();
    } catch {
      cy.layout({ name: "breadthfirst", directed: true, padding: 28, animate: false }).run();
      fitGraph();
    }
  }

  function renderStepsTable(model: JclModel): void {
    const tbody = document.getElementById("njcl-steps-tbody");
    if (!tbody) return;
    const progIds = options.getProgramIds();
    const steps = model.steps || [];
    const frag = document.createDocumentFragment();

    steps.forEach((s, idx) => {
      const tr = document.createElement("tr");
      const target = s.target || "";
      const targetHtml =
        target && progIds.has(target)
          ? `<button type="button" class="conn-pill njcl-step-pgm" data-prog="${escapeHtml(target)}">${escapeHtml(target)}</button>`
          : `<span style="font-family:monospace;">${escapeHtml(target || "—")}</span>`;

      const dds = (s.dd_statements || [])
        .map((dd) => {
          const disp = Array.isArray(dd.disp) ? dd.disp.join(",") : dd.disp || "";
          const dsnLabel = dd.dsn || (dd.is_sysin ? "SYSIN" : typeof dd.disp === "string" ? dd.disp : "");
          return `<span class="ndict-badge" style="background:#f1f5f9;color:#334155;">${escapeHtml(dd.ddname)}: ${escapeHtml(dsnLabel)}${disp ? ` (${escapeHtml(disp)})` : ""}</span>`;
        })
        .join(" ");

      tr.innerHTML = `
        <td style="text-align:center;font-family:monospace;">${idx + 1}</td>
        <td style="font-family:monospace;font-weight:600;">${escapeHtml(s.step_name || "")}</td>
        <td>${targetHtml}</td>
        <td><div style="display:flex;flex-wrap:wrap;gap:4px;">${dds || '<span style="color:var(--text-muted)">—</span>'}</div></td>
      `;
      tr.querySelectorAll(".njcl-step-pgm").forEach((btn) => {
        btn.addEventListener("click", () => {
          const pgm = (btn as HTMLElement).dataset.prog;
          if (pgm) options.onSelectProgram(pgm);
        });
      });
      frag.appendChild(tr);
    });
    tbody.replaceChildren(frag);
  }

  return {
    isAvailable: () => typeof window.cytoscape === "function",
    mount(container, payload, mode) {
      if (!container || !payload) return false;
      buildShell(container);
      const model = payload.jcl_model || {};
      const steps = model.steps || [];
      const statsEl = document.getElementById("njcl-stats");
      if (statsEl) {
        statsEl.innerHTML = `<span><b>${escapeHtml(payload.job_name || "")}</b></span><span><b>${steps.length}</b> steps</span>`;
      }

      const graphPane = document.getElementById("njcl-graph-pane");
      const stepsPane = document.getElementById("njcl-steps-pane");
      if (mode === "jcl_steps") {
        if (graphPane) graphPane.style.display = "none";
        if (stepsPane) stepsPane.style.display = "block";
        renderStepsTable(model);
        return true;
      }

      if (typeof window.cytoscape !== "function" || !payload.jcl_graph) return false;
      if (stepsPane) stepsPane.style.display = "none";
      if (graphPane) graphPane.style.display = "flex";
      const insp = document.getElementById("njcl-inspector");
      if (insp) insp.style.display = "none";

      const instance = ensureCy();
      if (!instance) return false;
      instance.batch(() => {
        instance.elements().remove();
        instance.add(payload.jcl_graph || []);
      });
      instance.resize();
      runLayout();
      return true;
    },
  };
}
