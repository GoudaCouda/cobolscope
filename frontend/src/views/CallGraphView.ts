import type { CallGraphPayload, ParagraphLocation } from "../types/portal";
import { escapeHtml } from "../utils/html";
import { createTabbedCodeHost, type TabbedCodeHost } from "./TabbedCodeHost";

interface CyNodeData {
  id?: string;
  label?: string;
  is_cluster?: boolean;
  section?: string;
  start_line?: number;
  end_line?: number;
  statement_count?: number;
  cyclomatic_complexity?: number;
  external_calls?: string[];
  [key: string]: unknown;
}

interface CyCollection {
  length: number;
  remove: () => void;
  addClass: (cls: string) => CyCollection;
  removeClass: (cls: string) => CyCollection;
  filter: (fn: (n: CyNode) => boolean) => CyCollection;
  first: () => CyNode;
}

interface CyNode {
  length?: number;
  id: () => string;
  data: (key?: string) => unknown;
  closedNeighborhood: () => CyCollection;
  select: () => void;
}

interface CyInstance {
  on: (event: string, selectorOrFn: string | ((evt: { target: unknown }) => void), fn?: (evt: { target: CyNode }) => void) => void;
  batch: (fn: () => void) => void;
  elements: () => CyCollection;
  add: (elements: Record<string, unknown>[]) => void;
  resize: () => void;
  fit: (eles?: unknown, padding?: number) => void;
  zoom: (level?: number) => number;
  center: (eles?: unknown) => void;
  layout: (opts: Record<string, unknown>) => { run: () => void };
  nodes: () => CyCollection;
}

type CyFactory = (opts: Record<string, unknown>) => CyInstance;

export interface CallGraphViewOptions {
  getProgramIds: () => Set<string>;
  onSelectProgram: (progId: string) => void;
}

export interface CallGraphView {
  isAvailable: () => boolean;
  mount: (
    container: HTMLElement,
    payload: CallGraphPayload,
    sourceText: string,
    copybookSources?: Record<string, string>
  ) => boolean;
  selectRoutine: (routineName: string) => boolean;
  toggleCodePane: () => void;
}

export function createCallGraphView(options: CallGraphViewOptions): CallGraphView {
  let cy: CyInstance | null = null;
  let graphCodeHost: TabbedCodeHost | null = null;
  let currentEngine = "dagre";

  function buildShell(container: HTMLElement): void {
    if (container.dataset.initialized === "1") return;
    container.dataset.initialized = "1";
    container.innerHTML = `
      <div class="ngraph-toolbar">
        <div class="ngraph-stats" id="ngraph-stats"></div>
        <div class="ngraph-controls">
          <select id="ngraph-engine" class="ndict-select" title="Graph Layout Engine">
            <option value="dagre">Dagre (Hierarchical)</option>
            <option value="elk">ELK (Layered)</option>
            <option value="breadthfirst">Breadthfirst</option>
          </select>
          <button type="button" id="ngraph-fit" class="btn-secondary" style="padding:4px 10px;font-size:12px;">Fit</button>
          <button type="button" id="ngraph-toggle-code" class="btn-secondary" style="padding:4px 10px;font-size:12px;">Split Code (Alt+C)</button>
        </div>
      </div>
      <div class="ngraph-workspace">
        <div class="ngraph-canvas-wrap">
          <div id="ngraph-cy" class="ngraph-cy"></div>
          <div id="ngraph-inspector" class="ngraph-inspector" style="display:none;"></div>
          <div id="ngraph-legend" class="ngraph-legend" aria-label="Call graph legend">
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch is-entry"></span>Entry</span>
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch is-routine"></span>Routine</span>
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch is-exit"></span>Exit / Terminal</span>
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch is-dead"></span>Unreachable</span>
          </div>
        </div>
        <div class="ngraph-code-pane" id="ngraph-code-pane" style="display:none;">
          <div class="ndict-code-tabs" id="ngraph-code-tabs" hidden></div>
          <div class="ndict-code-header">
            <span class="ndict-code-badge" id="ngraph-code-badge">SOURCE</span>
            <button type="button" id="ngraph-code-close" class="btn-secondary" style="padding:2px 8px;font-size:11px;">Close</button>
          </div>
          <div class="source-table-wrap" style="flex:1;min-height:0;overflow:auto;">
            <table class="cobol-code-table"><tbody id="ngraph-code-tbody"></tbody></table>
          </div>
        </div>
      </div>
    `;

    document.getElementById("ngraph-fit")?.addEventListener("click", () => {
      fitGraph();
    });
    document.getElementById("ngraph-engine")?.addEventListener("change", (e) => {
      currentEngine = (e.target as HTMLSelectElement).value || "dagre";
      runLayout();
    });
    document.getElementById("ngraph-toggle-code")?.addEventListener("click", toggleCodePane);
    document.getElementById("ngraph-code-close")?.addEventListener("click", () => {
      const pane = document.getElementById("ngraph-code-pane");
      if (pane) pane.style.display = "none";
      cy?.resize();
    });

    graphCodeHost = createTabbedCodeHost({
      tbody: document.getElementById("ngraph-code-tbody"),
      tabsEl: document.getElementById("ngraph-code-tabs"),
      hideTabsWhenSingle: true,
      badgeEl: document.getElementById("ngraph-code-badge"),
      lineIdPrefix: "ngraph-line-",
      getProgramIds: options.getProgramIds,
      onSelectProgram: options.onSelectProgram,
    });
  }

  function toggleCodePane(): void {
    const pane = document.getElementById("ngraph-code-pane");
    if (!pane) return;
    pane.style.display = pane.style.display === "none" ? "flex" : "none";
    cy?.resize();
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
          height: 28,
          padding: "10px",
          "text-wrap": "wrap",
          "text-max-width": 160,
        },
      },
      {
        selector: "node[is_cluster]",
        style: {
          "background-color": "#f8fafc",
          "border-color": "#cbd5e1",
          "border-style": "dashed",
          "text-valign": "top",
          "text-margin-y": -6,
          "font-weight": 700,
          "font-size": 11,
          padding: "18px",
        },
      },
      {
        selector: "node[is_exit], node[is_error_trap], node[is_terminal]",
        style: { "border-color": "#d97706", "background-color": "#fffbeb" },
      },
      {
        selector: "node[node_type = 'entry'], node[is_entry], node[is_entry_point]",
        style: { "border-color": "#16a34a", "border-width": 2.5, "background-color": "#f0fdf4" },
      },
      {
        selector: "node[is_dead]",
        style: { "border-color": "#dc2626", "border-style": "dotted", "background-color": "#fef2f2" },
      },
      {
        selector: "node[fill_color]",
        style: {
          "background-color": "data(fill_color)",
        },
      },
      {
        selector: "node[color]",
        style: {
          "border-color": "data(color)",
        },
      },
      {
        selector: "node[text_color]",
        style: {
          color: "data(text_color)",
        },
      },
      {
        selector: "node:selected",
        style: { "border-color": "#0056b3", "border-width": 3, "background-color": "#ebf3fc" },
      },
      {
        selector: "edge",
        style: {
          width: 1.6,
          "line-color": "#94a3b8",
          "target-arrow-color": "#94a3b8",
          "target-arrow-shape": "triangle",
          "curve-style": "bezier",
          "arrow-scale": 0.85,
        },
      },
      {
        selector: "edge[edge_type = 'FALLTHROUGH']",
        style: {
          "line-style": "dashed",
          "line-color": "#cbd5e1",
          "target-arrow-color": "#cbd5e1",
        },
      },
      {
        selector: "edge[edge_type = 'DYNAMIC']",
        style: {
          "line-style": "dashed",
          "line-color": "#6366f1",
          "target-arrow-color": "#6366f1",
        },
      },
      {
        selector: "edge.highlighted",
        style: { width: 2.6, "line-color": "#0056b3", "target-arrow-color": "#0056b3", "z-index": 20 },
      },
      {
        selector: ".dimmed",
        style: { opacity: 0.22 },
      },
    ];
  }

  function ensureCy(): CyInstance | null {
    const factory = window.cytoscape as CyFactory | undefined;
    if (typeof factory !== "function") return null;
    if (cy) return cy;
    const el = document.getElementById("ngraph-cy");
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
      const node = evt.target;
      if (!node || node.data("is_cluster")) return;
      focusNode(node);
    });

    cy.on("tap", (evt) => {
      if (evt.target === cy) {
        cy?.elements().removeClass("dimmed highlighted");
        const insp = document.getElementById("ngraph-inspector");
        if (insp) insp.style.display = "none";
      }
    });

    return cy;
  }

  function focusNode(node: CyNode): void {
    if (!cy || !node) return;
    cy.elements().addClass("dimmed").removeClass("highlighted");
    node.closedNeighborhood().removeClass("dimmed").addClass("highlighted");
    node.select();

    const d = (node.data() || {}) as CyNodeData;
    const insp = document.getElementById("ngraph-inspector");
    if (insp) {
      const progIds = options.getProgramIds();
      const calls = Array.isArray(d.external_calls) ? d.external_calls : [];
      const callButtons = calls
        .filter((c) => progIds.has(c))
        .map((c) => `<button type="button" class="conn-pill ngraph-ext-call" data-prog="${escapeHtml(c)}">Open ${escapeHtml(c)}</button>`)
        .join(" ");

      insp.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">
          <strong style="font-family:monospace;font-size:13px;">${escapeHtml(d.label || d.id)}</strong>
          <button type="button" id="ngraph-insp-close" class="btn-secondary" style="padding:2px 6px;font-size:11px;">×</button>
        </div>
        <div style="font-size:11px;color:var(--text-secondary);display:flex;gap:10px;flex-wrap:wrap;margin-bottom:6px;">
          ${d.section ? `<span>Section: <b>${escapeHtml(d.section)}</b></span>` : ""}
          ${d.start_line ? `<span>Lines: <b>${d.start_line}-${d.end_line || d.start_line}</b></span>` : ""}
          ${d.statement_count !== undefined ? `<span>Stmts: <b>${d.statement_count}</b></span>` : ""}
          ${d.cyclomatic_complexity !== undefined ? `<span>CC: <b>${d.cyclomatic_complexity}</b></span>` : ""}
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          ${d.start_line ? '<button type="button" class="btn-secondary" id="ngraph-insp-code" style="padding:3px 8px;font-size:11px;">View Routine Code</button>' : ""}
          ${callButtons}
        </div>
      `;
      insp.style.display = "block";
      document.getElementById("ngraph-insp-close")?.addEventListener("click", () => {
        insp.style.display = "none";
      });
      insp.querySelectorAll(".ngraph-ext-call").forEach((btn) => {
        btn.addEventListener("click", () => {
          const target = (btn as HTMLElement).dataset.prog;
          if (target) options.onSelectProgram(target);
        });
      });
      document.getElementById("ngraph-insp-code")?.addEventListener("click", () => {
        const pane = document.getElementById("ngraph-code-pane");
        if (pane) pane.style.display = "flex";
        cy?.resize();
        if (graphCodeHost && d.start_line) {
          graphCodeHost.switchTab("__MAIN__", {
            startLine: d.start_line,
            endLine: d.end_line || d.start_line,
            badgeText: `[ROUTINE] ${d.label || d.id || ""}`,
          });
        }
      });
    }

    const pane = document.getElementById("ngraph-code-pane");
    if (pane && pane.style.display !== "none" && graphCodeHost && d.start_line) {
      graphCodeHost.switchTab("__MAIN__", {
        startLine: d.start_line,
        endLine: d.end_line || d.start_line,
        badgeText: `[ROUTINE] ${d.label || d.id || ""}`,
      });
    }
  }

  function fitGraph(): void {
    if (!cy) return;
    cy.fit(undefined, 36);
    if (typeof cy.zoom === "function" && cy.zoom() > 1.1) {
      cy.zoom(1.1);
      cy.center();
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
    if (currentEngine === "dagre" && typeof window.dagre !== "undefined") {
      opts = { name: "dagre", rankDir: "TB", nodeSep: 36, rankSep: 54, padding: 28, animate: false };
    } else if (currentEngine === "elk" && typeof window.ELK !== "undefined") {
      opts = {
        name: "elk",
        elk: { algorithm: "layered", "elk.direction": "DOWN" },
        padding: 28,
        animate: false,
      };
    }
    try {
      cy.layout(opts).run();
      fitGraph();
    } catch {
      cy.layout({ name: "breadthfirst", directed: true, padding: 28, animate: false }).run();
      fitGraph();
    }
  }

  return {
    isAvailable: () => typeof window.cytoscape === "function",
    toggleCodePane,
    mount(container, payload, sourceText, copybookSources = {}) {
      if (!container || !payload || typeof window.cytoscape !== "function") return false;
      buildShell(container);
      const g = payload.graph || {};
      const rawNodes = g.nodes as unknown;
      const normalizedNodes: CyNodeData[] = Array.isArray(rawNodes)
        ? (rawNodes as CyNodeData[])
        : rawNodes && typeof rawNodes === "object"
          ? (Object.values(rawNodes as Record<string, CyNodeData>))
          : [];
      const paraLocs: Record<string, ParagraphLocation> = {};
      normalizedNodes.forEach((n) => {
        const name = String(n.label || n.id || "").toUpperCase();
        if (name && typeof n.start_line === "number" && n.start_line > 0) {
          paraLocs[name] = { start_line: n.start_line, end_line: n.end_line || n.start_line };
        }
      });
      (payload.cytoElements || []).forEach((el) => {
        const d = (el.data || {}) as CyNodeData;
        const name = String(d.label || d.id || "").toUpperCase();
        if (name && typeof d.start_line === "number" && d.start_line > 0 && !paraLocs[name]) {
          paraLocs[name] = { start_line: d.start_line, end_line: d.end_line || d.start_line };
        }
      });
      graphCodeHost?.setSources({
        mainLabel: `${g.program_id || "PROGRAM"}.cbl`,
        mainSource: sourceText || "",
        copybooks: copybookSources,
        paragraphLocations: paraLocs,
      });

      const statsEl = document.getElementById("ngraph-stats");
      if (statsEl) {
        const nodeCount = normalizedNodes.length;
        const edgeCount = Array.isArray(g.edges) ? g.edges.length : 0;
        statsEl.innerHTML = `<span><b>${nodeCount}</b> routines</span><span><b>${edgeCount}</b> edges</span>`;
      }

      const rawEng = payload.initialEnginePreference || "dagre";
      const eng =
        rawEng === "elk" || rawEng === "breadthfirst" || rawEng === "dagre"
          ? rawEng
          : "dagre";
      currentEngine = eng;
      const engSel = document.getElementById("ngraph-engine") as HTMLSelectElement | null;
      if (engSel) engSel.value = eng;

      const insp = document.getElementById("ngraph-inspector");
      if (insp) insp.style.display = "none";

      const instance = ensureCy();
      if (!instance) return false;
      instance.batch(() => {
        instance.elements().remove();
        instance.add(payload.cytoElements || []);
      });
      instance.resize();
      runLayout();
      return true;
    },
    selectRoutine(routineName) {
      if (!cy || !routineName) return false;
      const target = String(routineName).toUpperCase().trim();
      const match = cy
        .nodes()
        .filter((n) => {
          const lbl = String(n.data("label") || n.id() || "").toUpperCase().trim();
          return lbl === target || String(n.id()).toUpperCase().endsWith(`:${target}`);
        })
        .first();
      if (match && (match.length === undefined || match.length > 0)) {
        focusNode(match);
        cy.center(match);
        return true;
      }
      return false;
    },
  };
}
