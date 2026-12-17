import type { CallGraphPayload, DictionaryRow, ParagraphLocation, ProcedureTransfer } from "../types/portal";
import { escapeHtml } from "../utils/html";
import { openLevel3FlowchartModal, type LinearStatement } from "./Level3FlowchartModal";
import { createTabbedCodeHost, type TabbedCodeHost } from "./TabbedCodeHost";
import { routineChart, type Instruction } from "./routineChart";

interface CyNodeData {
  source_file?: string;
  flow?: Instruction[];
  id?: string;
  label?: string;
  name?: string;
  is_cluster?: boolean;
  is_clone?: boolean;
  clone_index?: number;
  clone_total?: number;
  section?: string;
  type_label?: string;
  lines?: string;
  io_badge?: string;
  io_summary?: Record<string, number>;
  node_type?: string;
  is_entry?: boolean;
  is_entry_point?: boolean;
  is_terminal?: boolean;
  is_exit?: boolean;
  is_dead?: boolean;
  reachability?: "reachable" | "unreachable" | "unknown";
  start_line?: number;
  end_line?: number;
  statement_count?: number;
  cyclomatic_complexity?: number;
  external_calls?: string[];
  calls?: Array<{ line_number: number; program: string; dynamic: boolean }>;
  transfers?: string[];
  called_by?: string[];
  successors?: string[];
  sql_host_ids?: string[];
  source_field_ids?: string[];
  target_field_ids?: string[];
  is_cfg_eligible?: boolean;
  cfg_eligibility_reason?: string;
  cfg_elements?: Array<{ data?: Record<string, unknown>; classes?: string }>;
  cfg_linear_statements?: LinearStatement[];
  [key: string]: unknown;
}

function formatRoleTitle(role: string): string {
  return role
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase())
    .replace(/\bIo\b/g, "IO");
}

// Native graphs only send semantic facts. Build layout elements once in the browser.
function procedureElements(nodes: CyNodeData[], graph: NonNullable<CallGraphPayload["graph"]>) {
  const sites = new Map<string, string[]>();
  function describe(t: ProcedureTransfer, unresolved = false) {
    const entries = sites.get(t.source) ?? [];
    const verb = t.edge_type === "PERFORM_THRU" ? "PERFORM" : t.edge_type.replaceAll("_", " ");
    const range = t.thru ? " THRU " + t.thru : "";
    entries.push(`L${t.line_number} ${verb} ${t.operand}${range}${unresolved ? " (unresolved)" : ""}`);
    sites.set(t.source, entries);
  }
  const rawEdges = (graph.edges ?? []).map((raw, i) => {
    const transfer = raw as ProcedureTransfer & { target: string };
    describe(transfer);
    return { transfer, id: "e" + i };
  });
  for (const item of graph.unresolved ?? []) describe(item, true);
  for (const ret of graph.analysis?.returns ?? []) {
    const caller = nodes[ret.caller]?.id;
    if (!caller) continue;
    const entries = sites.get(caller) ?? [];
    const resume = ret.resume_line === null ? "routine end" : "L" + ret.resume_line;
    entries.push(`L${ret.call_line} returns from ${nodes[ret.end]?.label} to ${resume}`);
    sites.set(caller, entries);
  }
  const hasOutgoingTransfer = new Set(
    rawEdges.filter(({ transfer }) => transfer.edge_type !== "FALLTHROUGH").map(({ transfer }) => transfer.source),
  );
  const collapsedExits = new Set(
    nodes
      .filter(
        (n) =>
          !n.is_entry &&
          String(n.node_type || "").toUpperCase() === "ROUTINE_EXIT" &&
          !hasOutgoingTransfer.has(n.id ?? "") &&
          (!n.calls || n.calls.length === 0),
      )
      .map((n) => n.id ?? ""),
  );
  const dedupedEdges = new Map<string, { data: Record<string, unknown> }>();
  for (const { transfer, id } of rawEdges) {
    if (collapsedExits.has(transfer.source) || collapsedExits.has(transfer.target)) continue;
    const key = `${transfer.source}\0${transfer.target}\0${transfer.edge_type}`;
    const existing = dedupedEdges.get(key);
    if (!existing) {
      dedupedEdges.set(key, { data: { ...transfer, id, site_count: 1 } });
    } else {
      const nextCount = Number(existing.data.site_count ?? 1) + 1;
      existing.data.site_count = nextCount;
      existing.data.label = `×${nextCount}`;
    }
  }
  return [
    ...nodes
      .filter((node) => !collapsedExits.has(node.id ?? ""))
      .map((node) => {
        const transfers = sites.get(node.id ?? "") ?? [];
        for (const call of node.calls ?? []) {
          transfers.push(`L${call.line_number} CALL ${call.program}${call.dynamic ? " (dynamic)" : ""}`);
        }
        const io = Object.entries(node.io_summary ?? {}).map(([verb, count]) => `${verb}: ${count}`);
        const roleLower = node.node_type ? String(node.node_type).toLowerCase() : "";
        return {
          data: {
            ...node, transfers, is_dead: node.reachability === "unreachable",
            type_label: roleLower ? formatRoleTitle(roleLower) : undefined,
            io_badge: io.join(" | "),
          },
          classes: roleLower ? `type-${roleLower}` : undefined,
        };
      }),
    ...dedupedEdges.values(),
  ];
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
  onSelectField?: (id: string) => void;
  getProgramIds: () => Set<string>;
  onSelectProgram: (progId: string) => void;
}

export interface CallGraphView {
  isAvailable: () => boolean;
  mount: (
    container: HTMLElement,
    payload: CallGraphPayload,
    sourceText: string,
    copybookSources?: Record<string, string>,
    fields?: DictionaryRow[]
  ) => boolean;
  selectRoutine: (routineName: string) => boolean;
  toggleCodePane: () => void;
}

function formatRoutineLabel(ele: { data: () => CyNodeData }): string {
  const d = ele.data() || {};
  const lines: string[] = [];
  const base = String(d.label || d.name || d.id || "");
  if (d.is_clone) {
    const totalStr = d.clone_total && d.clone_total > 1 ? `/${d.clone_total}` : "";
    lines.push(`${base} [CLONE ${d.clone_index ?? 1}${totalStr}]`);
  } else {
    lines.push(base);
  }
  if (d.type_label) {
    lines.push(`[${d.type_label}]`);
  }
  if (d.lines || d.cyclomatic_complexity !== undefined) {
    lines.push(`${d.lines || ""} | CC:${d.cyclomatic_complexity ?? 1}`.replace(/^\s*\|\s*/, ""));
  }
  if (d.io_badge) {
    lines.push(d.io_badge);
  }
  return lines.join("\n");
}

export function createCallGraphView(options: CallGraphViewOptions): CallGraphView {
  let cy: CyInstance | null = null;
  let graphCodeHost: TabbedCodeHost | null = null;
  let currentEngine = "dagre";
  let showFallthrough = false;
  let allElements: Array<{ data?: Record<string, unknown>; classes?: string }> = [];
  let sourceLines: string[] = [];
  let copies: Record<string, string> = {};

  const fieldRows = new Map<string, DictionaryRow>();
  const repeatedNames = new Set<string>();

  function formatFieldChips(ids: string[] = []): string {
    if (!ids.length) return '<span class="ngraph-empty-tag">None recorded</span>';
    return ids.map(id => {
      const row = fieldRows.get(id);
      if (row && options.onSelectField) {
        const label = row.qualified_name || row.name || id;
        const duplicate = repeatedNames.has(row.name || "");
        const hint = duplicate ? "Repeated name. Verify the qualifier in source." : "Open dictionary field";
        return `<button type="button" class="ngraph-dfg-tag" data-field-id="${escapeHtml(id)}" title="${hint}">${escapeHtml(label)}${duplicate ? " ?" : ""}</button>`;
      }
      const name = id.replace(/^[^_]+_L\d+_/, "");
      return `<button type="button" class="ngraph-dfg-tag" data-field="${escapeHtml(name)}" title="Highlight in COBOL source">${escapeHtml(name)}</button>`;
    }).join(" ");
  }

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
          <label style="display:inline-flex;align-items:center;gap:4px;font-size:12px;color:var(--text-secondary);cursor:pointer;padding:0 4px;" title="Show validated sequential fallthrough edges">
            <input type="checkbox" id="ngraph-fallthrough" /> Fallthroughs
          </label>
          <button type="button" id="ngraph-zoom-out" class="btn-secondary" style="padding:4px 8px;font-size:12px;" title="Zoom Out">&minus;</button>
          <button type="button" id="ngraph-zoom-in" class="btn-secondary" style="padding:4px 8px;font-size:12px;" title="Zoom In">+</button>
          <button type="button" id="ngraph-fit" class="btn-secondary" style="padding:4px 10px;font-size:12px;">Fit</button>
          <button type="button" id="ngraph-zoom-reset" class="btn-secondary" style="padding:4px 8px;font-size:12px;" title="Reset 1:1">1:1</button>
          <button type="button" id="ngraph-toggle-code" class="btn-secondary" style="padding:4px 10px;font-size:12px;">Split Code (Alt+C)</button>
        </div>
      </div>
      <div class="ngraph-workspace">
        <div class="ngraph-canvas-wrap">
          <div id="ngraph-cy" class="ngraph-cy"></div>
          <div id="ngraph-inspector" class="ngraph-inspector" style="display:none;"></div>
          <div id="ngraph-legend" class="ngraph-legend" aria-label="Call graph legend">
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch" style="background:#FFFBEB;border-color:#D97706;"></span>Entry</span>
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch" style="background:#107C41;border-color:#107C41;"></span>File I/O</span>
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch" style="background:#008272;border-color:#008272;"></span>DB / Subsystem</span>
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch" style="background:#0056B3;border-color:#0056B3;"></span>Business Logic</span>
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch" style="background:#1A365D;border-color:#1A365D;"></span>Main Driver</span>
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch" style="background:#334155;border-color:#334155;"></span>Table Lookup</span>
            <span class="ngraph-legend-item"><span class="ngraph-legend-swatch" style="background:#DC2626;border-color:#DC2626;"></span>Termination / Error</span>
            <span class="ngraph-legend-item" title="PERFORM / GO TO">Solid &rarr; Call/Jump</span>
            <span class="ngraph-legend-item" title="Sequential fallthrough or dynamic CALL">Dashed &rarr; Fallthrough</span>
          </div>
        </div>
        <div class="ngraph-splitter" id="ngraph-code-splitter" style="display:none;" title="Drag to resize code pane"></div>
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

    document.getElementById("ngraph-fit")?.addEventListener("click", fitGraph);
    document.getElementById("ngraph-zoom-in")?.addEventListener("click", () => {
      if (cy && typeof cy.zoom === "function") cy.zoom(Math.min(3, cy.zoom() * 1.2));
    });
    document.getElementById("ngraph-zoom-out")?.addEventListener("click", () => {
      if (cy && typeof cy.zoom === "function") cy.zoom(Math.max(0.08, cy.zoom() / 1.2));
    });
    document.getElementById("ngraph-zoom-reset")?.addEventListener("click", () => {
      if (cy && typeof cy.zoom === "function") {
        cy.zoom(1);
        cy.center();
      }
    });
    document.getElementById("ngraph-engine")?.addEventListener("change", (e) => {
      currentEngine = (e.target as HTMLSelectElement).value || "dagre";
      runLayout();
    });
    document.getElementById("ngraph-fallthrough")?.addEventListener("change", (e) => {
      showFallthrough = (e.target as HTMLInputElement).checked;
      if (cy) {
        const visible = showFallthrough
          ? allElements
          : allElements.filter((el) => el.data?.edge_type !== "FALLTHROUGH");
        cy.batch(() => {
          cy?.elements().remove();
          cy?.add(visible);
        });
        cy.resize();
        runLayout();
      }
    });
    document.getElementById("ngraph-toggle-code")?.addEventListener("click", toggleCodePane);
    document.getElementById("ngraph-code-close")?.addEventListener("click", () => {
      setCodePaneVisible(false);
    });

    const codeSplitter = document.getElementById("ngraph-code-splitter");
    if (codeSplitter) {
      let draggingCode = false;
      codeSplitter.addEventListener("mousedown", (e) => {
        e.preventDefault();
        draggingCode = true;
        codeSplitter.classList.add("dragging");
        document.body.style.cursor = "col-resize";
        document.body.style.userSelect = "none";
      });
      document.addEventListener("mousemove", (e) => {
        if (!draggingCode) return;
        const ws = document.querySelector(".ngraph-workspace") as HTMLElement | null;
        const pane = document.getElementById("ngraph-code-pane");
        if (!ws || !pane) return;
        const rect = ws.getBoundingClientRect();
        const width = Math.max(260, Math.min(rect.width - 220, rect.right - e.clientX));
        pane.style.width = `${width}px`;
        cy?.resize();
      });
      document.addEventListener("mouseup", () => {
        if (!draggingCode) return;
        draggingCode = false;
        codeSplitter.classList.remove("dragging");
        document.body.style.cursor = "";
        document.body.style.userSelect = "";
      });
    }

    const inspEl = document.getElementById("ngraph-inspector");
    if (inspEl) {
      let draggingInsp = false;
      let offsetX = 0;
      let offsetY = 0;
      inspEl.addEventListener("mousedown", (e) => {
        const target = e.target as HTMLElement | null;
        if (!target?.closest?.(".ngraph-insp-head") || target.closest("button")) return;
        e.preventDefault();
        const wrap = inspEl.parentElement;
        if (!wrap) return;
        const wrapRect = wrap.getBoundingClientRect();
        const inspRect = inspEl.getBoundingClientRect();
        inspEl.style.bottom = "auto";
        inspEl.style.left = `${inspRect.left - wrapRect.left}px`;
        inspEl.style.top = `${inspRect.top - wrapRect.top}px`;
        inspEl.style.height = `${inspRect.height}px`;
        offsetX = e.clientX - inspRect.left;
        offsetY = e.clientY - inspRect.top;
        draggingInsp = true;
        inspEl.classList.add("is-dragging");
      });
      document.addEventListener("mousemove", (e) => {
        if (!draggingInsp) return;
        const wrap = inspEl.parentElement;
        if (!wrap) return;
        const wrapRect = wrap.getBoundingClientRect();
        const maxLeft = Math.max(0, wrapRect.width - inspEl.offsetWidth);
        const maxTop = Math.max(0, wrapRect.height - inspEl.offsetHeight);
        const nextLeft = Math.max(0, Math.min(maxLeft, e.clientX - wrapRect.left - offsetX));
        const nextTop = Math.max(0, Math.min(maxTop, e.clientY - wrapRect.top - offsetY));
        inspEl.style.left = `${nextLeft}px`;
        inspEl.style.top = `${nextTop}px`;
      });
      document.addEventListener("mouseup", () => {
        if (!draggingInsp) return;
        draggingInsp = false;
        inspEl.classList.remove("is-dragging");
      });
    }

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

  function setCodePaneVisible(visible: boolean): void {
    const pane = document.getElementById("ngraph-code-pane");
    const splitter = document.getElementById("ngraph-code-splitter");
    if (pane) pane.style.display = visible ? "flex" : "none";
    if (splitter) splitter.style.display = visible ? "block" : "none";
    cy?.resize();
  }

  function toggleCodePane(): void {
    const pane = document.getElementById("ngraph-code-pane");
    if (!pane) return;
    setCodePaneVisible(pane.style.display === "none");
  }

  function getCytoStyle(): Record<string, unknown>[] {
    return [
      {
        selector: "node",
        style: {
          "background-color": "#ffffff",
          "border-color": "#94a3b8",
          "border-width": 2,
          color: "#0f172a",
          label: formatRoutineLabel,
          "font-size": 11,
          "font-weight": "600",
          "font-family": "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif",
          "text-valign": "center",
          "text-halign": "center",
          shape: "round-rectangle",
          width: "label",
          height: "label",
          padding: "14px",
          "text-wrap": "wrap",
          "text-max-width": 200,
          "z-index": 10,
        },
      },
      {
        selector: "node.cluster-node, node[?is_cluster]",
        style: {
          label: "data(label)",
          "background-color": "#f8fafc",
          "background-opacity": 0.45,
          "border-color": "#cbd5e1",
          "border-style": "dashed",
          "text-valign": "top",
          "text-margin-y": 8,
          "font-weight": "700",
          "font-size": 12,
          padding: "18px",
          "z-index": 1,
        },
      },
      { selector: "node[color]", style: { "border-color": "data(color)" } },
      { selector: "node[fill_color]", style: { "background-color": "data(fill_color)" } },
      { selector: "node[text_color]", style: { color: "data(text_color)" } },
      { selector: "node.type-file_io", style: { "border-color": "#107C41", "background-color": "#F2F9F4", color: "#0F172A" } },
      { selector: "node.type-database_io", style: { "border-color": "#008272", "background-color": "#F0FDFB", color: "#0F172A" } },
      { selector: "node.type-business_logic", style: { "border-color": "#0056B3", "background-color": "#EBF3FC", color: "#0F172A" } },
      { selector: "node.type-main_driver", style: { "border-color": "#1A365D", "background-color": "#EBF4FF", color: "#1A365D" } },
      { selector: "node.type-table_lookup", style: { "border-color": "#334155", "background-color": "#F1F5F9", color: "#0F172A" } },
      { selector: "node.type-initialization", style: { "border-color": "#2C5282", "background-color": "#EBF8FF", color: "#0F172A" } },
      { selector: "node.type-termination, node.terminal-node", style: { "border-color": "#DC2626", "border-width": 2.5, "background-color": "#FEF2F2", color: "#991B1B" } },
      { selector: "node.type-error_handling, node[?is_dead]", style: { "border-color": "#DC2626", "border-width": 2.5, "background-color": "#FEF2F2", color: "#991B1B" } },
      {
        selector: "node.entry-point, node[?is_entry], node[?is_entry_point]",
        style: { "border-width": 3.5, "border-color": "#D97706", "background-color": "#FFFBEB", color: "#92400E" },
      },
      {
        selector: "node:selected",
        style: { "border-color": "#0056B3", "border-width": 4, "z-index": 50 },
      },
      {
        selector: "edge",
        style: {
          width: 1.8,
          "line-color": "#94a3b8",
          "target-arrow-color": "#94a3b8",
          "target-arrow-shape": "triangle",
          "curve-style": "bezier",
          "arrow-scale": 0.9,
        },
      },
      {
        selector: "edge[edge_type = 'FALLTHROUGH']",
        style: { "line-style": "dashed", "line-color": "#cbd5e1", "target-arrow-color": "#cbd5e1" },
      },
      {
        selector: "edge[edge_type = 'DYNAMIC']",
        style: { "line-style": "dashed", "line-color": "#6366f1", "target-arrow-color": "#6366f1" },
      },
      {
        selector: "edge.highlighted",
        style: { width: 2.8, "line-color": "#0056b3", "target-arrow-color": "#0056b3", "z-index": 35 },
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

  function selectRoutine(routineName: string): boolean {
    if (!cy || !routineName) return false;
    const target = String(routineName).toUpperCase().trim();
    const match = cy
      .nodes()
      .filter((n) => {
        const lbl = String(n.data("label") || n.data("name") || n.id() || "").toUpperCase().trim();
        return lbl === target || String(n.id()).toUpperCase().endsWith(`:${target}`);
      })
      .first();
    if (match && (match.length === undefined || match.length > 0)) {
      focusNode(match);
      cy.center(match);
      return true;
    }
    return false;
  }

  function focusNode(node: CyNode): void {
    if (!cy || !node) return;
    cy.elements().addClass("dimmed").removeClass("highlighted");
    node.closedNeighborhood().removeClass("dimmed").addClass("highlighted");
    node.select();

    const d = (node.data() || {}) as CyNodeData;
    const tab = d.source_file || "__MAIN__";
    const available = !d.source_file || Object.hasOwn(copies, tab);
    const insp = document.getElementById("ngraph-inspector");
    if (insp) {
      const progIds = options.getProgramIds();
      const calls = Array.isArray(d.external_calls) ? d.external_calls : [];
      const callButtons = calls
        .filter((c) => progIds.has(c))
        .map((c) => `<button type="button" class="conn-pill ngraph-ext-call" data-prog="${escapeHtml(c)}">Open ${escapeHtml(c)}</button>`)
        .join(" ");
      const callers = Array.isArray(d.called_by) ? d.called_by : [];
      const successors = Array.isArray(d.successors) ? d.successors : [];
      const siteDetails = d.transfers?.length
        ? `<div class="ngraph-insp-sec"><span class="ngraph-insp-lbl">Transfer sites</span>${d.transfers.map(site => `<div>${escapeHtml(site)}</div>`).join("")}</div>`
        : "";
      const callerTags = callers.length
        ? callers.map((c) => `<button type="button" class="conn-pill ngraph-jump-routine" data-routine="${escapeHtml(c)}">${escapeHtml(c)}</button>`).join(" ")
        : '<span class="ngraph-empty-tag">None</span>';
      const succTags = successors.length
        ? successors.map((s) => `<button type="button" class="conn-pill ngraph-jump-routine" data-routine="${escapeHtml(s)}">${escapeHtml(s)}</button>`).join(" ")
        : '<span class="ngraph-empty-tag">None</span>';
      const hasFlowData = Boolean(
        d.flow?.length || (d.is_cfg_eligible && Array.isArray(d.cfg_elements) && d.cfg_elements.length > 0) ||
          (Array.isArray(d.cfg_linear_statements) && d.cfg_linear_statements.length > 0),
      );

      insp.innerHTML = `
        <div class="ngraph-insp-head">
          <div>
            <strong style="font-family:monospace;font-size:13px;">${escapeHtml(d.label || d.id)}</strong>
            <div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:4px;">
              ${d.is_entry_point || d.is_entry ? '<span class="ngraph-badge-entry">Program Entry</span>' : ""}
              ${d.type_label ? `<span class="ngraph-badge-type">${escapeHtml(d.type_label)}</span>` : ""}
            </div>
          </div>
          <button type="button" id="ngraph-insp-close" class="btn-secondary" style="padding:2px 6px;font-size:11px;">&times;</button>
        </div>
        <div class="ngraph-insp-meta">
          ${d.reachability ? `<span>Control flow: <b>${escapeHtml(d.reachability)}</b></span>` : ""}
          ${d.source_file ? `<span>Copybook: <b>${escapeHtml(d.source_file)}</b>${available ? "" : " (unavailable)"}</span>` : ""}
          ${d.section ? `<span>Section: <b>${escapeHtml(d.section)}</b></span>` : ""}
          ${d.cluster_name ? `<span>Cluster: <b>${escapeHtml(String(d.cluster_name))}</b></span>` : ""}
          ${d.start_line ? `<span>Lines: <b>${d.start_line}-${d.end_line || d.start_line}</b></span>` : ""}
          ${d.statement_count !== undefined ? `<span>Stmts: <b>${d.statement_count}</b></span>` : ""}
          ${d.io_summary && d.io_badge ? `<span>Parsed operations <b>${escapeHtml(d.io_badge)}</b></span>` : ""}
          ${d.cyclomatic_complexity !== undefined ? `<span>CC: <b>${d.cyclomatic_complexity}</b></span>` : ""}
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
          ${available && d.start_line ? '<button type="button" class="btn-secondary" id="ngraph-insp-code" style="padding:3px 8px;font-size:11px;">Source Code</button>' : ""}
          ${hasFlowData ? '<button type="button" class="btn-primary" id="ngraph-insp-flow" style="padding:3px 8px;font-size:11px;">Logic Flowchart</button>' : ""}
          ${callButtons}
        </div>
        <div class="ngraph-insp-sec"><span class="ngraph-insp-lbl">Invoked By</span><div class="ngraph-insp-tags">${callerTags}</div></div>
        <div class="ngraph-insp-sec"><span class="ngraph-insp-lbl">Calls</span><div class="ngraph-insp-tags">${succTags}</div></div>
        ${siteDetails}
        ${d.source_field_ids || d.target_field_ids ? `<div class="ngraph-insp-sec"><span class="ngraph-insp-lbl">Reads</span><div class="ngraph-insp-tags">${formatFieldChips(d.source_field_ids)}</div></div>
        <div class="ngraph-insp-sec"><span class="ngraph-insp-lbl">Possible writes</span><div class="ngraph-insp-tags">${formatFieldChips(d.target_field_ids)}</div></div>` : ""}
        ${d.sql_host_ids?.length ? `<div class="ngraph-insp-sec"><span class="ngraph-insp-lbl">SQL hosts · direction unknown</span><div class="ngraph-insp-tags">${formatFieldChips(d.sql_host_ids)}</div></div>` : ""}
      `;
      insp.style.display = "block";
      insp.querySelectorAll<HTMLElement>("[data-field-id]").forEach(btn => {
        btn.onclick = () => options.onSelectField?.(btn.dataset.fieldId!);
      });
      document.getElementById("ngraph-insp-close")?.addEventListener("click", () => {
        insp.style.display = "none";
      });
      insp.querySelectorAll(".ngraph-ext-call").forEach((btn) => {
        btn.addEventListener("click", () => {
          const target = (btn as HTMLElement).dataset.prog;
          if (target) options.onSelectProgram(target);
        });
      });
      insp.querySelectorAll(".ngraph-jump-routine").forEach((btn) => {
        btn.addEventListener("click", () => {
          const routine = (btn as HTMLElement).dataset.routine;
          if (routine) selectRoutine(routine);
        });
      });
      insp.querySelectorAll(".ngraph-dfg-tag[data-field]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const fieldName = (btn as HTMLElement).dataset.field;
          if (!fieldName || !available) return;
          setCodePaneVisible(true);
          if (graphCodeHost) {
            graphCodeHost.switchTab(tab, {
              startLine: d.start_line,
              endLine: d.end_line || d.start_line,
              badgeText: `[VAR] ${fieldName}`,
              highlightField: fieldName,
            });
          }
        });
      });
      document.getElementById("ngraph-insp-code")?.addEventListener("click", () => {
        setCodePaneVisible(true);
        if (available && graphCodeHost && d.start_line) {
          graphCodeHost.switchTab(tab, {
            startLine: d.start_line,
            endLine: d.end_line || d.start_line,
            badgeText: `[ROUTINE] ${d.label || d.id || ""}`,
          });
        }
      });
      document.getElementById("ngraph-insp-flow")?.addEventListener("click", () => {
        openLevel3FlowchartModal(d.flow?.length ? { ...d, ...routineChart(d.flow, sourceLines, copies) } : d);
      });
    }

    const pane = document.getElementById("ngraph-code-pane");
    if (available && pane && pane.style.display !== "none" && graphCodeHost && d.start_line) {
      graphCodeHost.switchTab(tab, {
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
    mount(container, payload, sourceText, copybookSources = {}, fields = []) {
      if (!container || !payload || typeof window.cytoscape !== "function") return false;
      buildShell(container);
      fieldRows.clear();
      repeatedNames.clear();
      const names = new Set<string>();
      for (const row of fields) {
        if (row.id) fieldRows.set(row.id, row);
        if (row.name) {
          if (names.has(row.name)) repeatedNames.add(row.name);
          names.add(row.name);
        }
      }
      copies = copybookSources;
      sourceLines = (sourceText || "").split(/\r?\n/);
      const g = payload.graph || {};
      const rawNodes = g.nodes as unknown;
      const normalizedNodes: CyNodeData[] = Array.isArray(rawNodes)
        ? (rawNodes as CyNodeData[])
        : rawNodes && typeof rawNodes === "object"
          ? Object.values(rawNodes as Record<string, CyNodeData>)
          : [];
      const paraLocs: Record<string, ParagraphLocation> = {};
      normalizedNodes.forEach((n) => {
        const name = String(n.label || n.id || "").toUpperCase();
        if (name && typeof n.start_line === "number" && n.start_line > 0) {
          paraLocs[name] = { source_file: n.source_file, start_line: n.start_line, end_line: n.end_line || n.start_line };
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
        const missing = g.unresolved?.length ?? 0;
        const uncertain = g.analysis?.uncertain_lines ?? [];
        statsEl.innerHTML = `<span><b>${nodeCount}</b> routines</span><span><b>${edgeCount}</b> edges</span>`
          + (missing ? `<span><b>${missing}</b> unresolved</span>` : "")
          + (uncertain.length ? `<span title="Check source lines ${escapeHtml(uncertain.join(", "))}">Partial flow analysis</span>` : "");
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
      allElements = payload.cytoElements ?? procedureElements(normalizedNodes, g);
      const visible = showFallthrough
        ? allElements
        : allElements.filter((el) => el.data?.edge_type !== "FALLTHROUGH");
      instance.batch(() => {
        instance.elements().remove();
        instance.add(visible);
      });
      instance.resize();
      runLayout();
      return true;
    },
    selectRoutine,
  };
}
