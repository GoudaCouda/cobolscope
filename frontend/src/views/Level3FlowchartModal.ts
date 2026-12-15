import { escapeHtml } from "../utils/html";

export interface LinearStatement {
  line?: number;
  verb?: string;
  category?: string;
  text?: string;
  target?: string;
}

export interface RoutineFlowData {
  flow_note?: string;
  label?: string;
  name?: string;
  section?: string;
  start_line?: number;
  end_line?: number;
  statement_count?: number;
  cyclomatic_complexity?: number;
  is_cfg_eligible?: boolean;
  cfg_eligibility_reason?: string;
  cfg_elements?: Array<{ data?: Record<string, unknown>; classes?: string }>;
  cfg_linear_statements?: LinearStatement[];
}

interface CfgCyInstance {
  fit: (eles?: unknown, padding?: number) => void;
  reset: () => void;
  zoom: (level?: number) => number;
  center: () => void;
  destroy: () => void;
}

type CfgCyFactory = (opts: Record<string, unknown>) => CfgCyInstance;

function getCfgCytoStyle(): Record<string, unknown>[] {
  return [
    {
      selector: "node",
      style: {
        label: "data(label)",
        "text-wrap": "wrap",
        "text-valign": "center",
        "text-halign": "center",
        "font-family": "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif",
        "font-size": 11,
        "font-weight": "600",
        color: "#0F172A",
        "background-color": "#FFFFFF",
        "border-width": 2,
        "border-color": "#64748B",
        shape: "round-rectangle",
        padding: 12,
        width: "label",
        height: "label",
      },
    },
    {
      selector: "node.cfg-entry",
      style: { "background-color": "#F2F9F4", "border-color": "#107C41", "border-width": 2.5, color: "#107C41" },
    },
    {
      selector: "node.cfg-exit",
      style: { "background-color": "#F8FAFC", "border-color": "#475569", color: "#334155" },
    },
    {
      selector: "node.cfg-terminal",
      style: { "background-color": "#FEF2F2", "border-color": "#DC2626", "border-width": 2.5, color: "#DC2626" },
    },
    {
      selector: "node.cfg-decision",
      style: {
        shape: "diamond",
        "background-color": "#FFFBEB",
        "border-color": "#D97706",
        "border-width": 2.5,
        color: "#92400E",
        padding: 20,
      },
    },
    {
      selector: "node.cfg-loop_header",
      style: {
        shape: "hexagon",
        "background-color": "#FFF8E1",
        "border-color": "#B76E00",
        "border-width": 2.5,
        color: "#7D4B00",
        padding: 16,
      },
    },
    {
      selector: "node.cfg-basic_block",
      style: {
        "background-color": "#F4F6F8",
        "border-color": "#0056B3",
        "border-width": 2,
        color: "#1A202C",
        "font-family": "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
        "font-size": 10.5,
        padding: 14,
      },
    },
    {
      selector: "node.cfg-unreachable",
      style: {
        "background-color": "#FEF2F2",
        "border-color": "#DC2626",
        "border-style": "dashed",
        "border-width": 2,
        color: "#991B1B",
      },
    },
    {
      selector: "node.cfg-call_site",
      style: { "background-color": "#EBF3FC", "border-color": "#0056B3", "border-width": 2, color: "#004494" },
    },
    {
      selector: "edge",
      style: {
        "curve-style": "bezier",
        "target-arrow-shape": "triangle",
        "arrow-scale": 1.1,
        "line-color": "#A0AEC0",
        "target-arrow-color": "#A0AEC0",
        width: 2,
        label: "data(label)",
        "font-size": 9,
        "font-weight": "700",
        "text-background-color": "#FFFFFF",
        "text-background-opacity": 0.85,
        "text-background-padding": 2,
        "text-rotation": "autorotate",
      },
    },
    {
      selector: "edge.cfg-edge-true-branch",
      style: { "line-color": "#16A34A", "target-arrow-color": "#16A34A", color: "#15803D", width: 2.5 },
    },
    {
      selector: "edge.cfg-edge-false-branch, edge.cfg-edge-exception",
      style: { "line-color": "#DC2626", "target-arrow-color": "#DC2626", color: "#B91C1C", width: 2.5 },
    },
    {
      selector: "edge.cfg-edge-when-branch",
      style: { "line-color": "#0284C7", "target-arrow-color": "#0284C7", color: "#0369A1" },
    },
    {
      selector: "edge.cfg-edge-loop-body",
      style: { "line-color": "#B76E00", "target-arrow-color": "#B76E00", color: "#7D4B00" },
    },
    {
      selector: "edge.cfg-edge-fallthrough-default",
      style: { "line-color": "#64748B", "target-arrow-color": "#64748B", color: "#475569", "line-style": "dashed" },
    },
  ];
}

export function openLevel3FlowchartModal(node: RoutineFlowData): void {
  const existing = document.getElementById("ncfg-modal-backdrop");
  if (existing) existing.remove();

  let cyLevel3: CfgCyInstance | null = null;
  const name = node.name || node.label || "ROUTINE";
  const stmts = Array.isArray(node.cfg_linear_statements) ? node.cfg_linear_statements : [];
  const rawElements = Array.isArray(node.cfg_elements) ? node.cfg_elements : [];
  const isCfg = Boolean(node.is_cfg_eligible && rawElements.length > 0);

  const backdrop = document.createElement("div");
  backdrop.id = "ncfg-modal-backdrop";
  backdrop.className = "ncfg-modal-backdrop";

  const close = () => {
    if (cyLevel3) {
      cyLevel3.destroy();
      cyLevel3 = null;
    }
    backdrop.remove();
  };

  backdrop.addEventListener("click", (e) => {
    if (e.target === backdrop) close();
  });

  const modal = document.createElement("div");
  modal.className = "ncfg-modal";

  const header = document.createElement("div");
  header.className = "ncfg-modal-header";
  header.innerHTML = `
    <div>
      <h3 style="margin:0;font-size:15px;font-weight:700;color:var(--text-primary);">
        ${isCfg ? `Logic Flowchart: ${escapeHtml(name)}` : `Linear Procedure: ${escapeHtml(name)}`}
      </h3>
      <div style="font-size:12px;color:var(--text-secondary);margin-top:2px;">
        Section: ${escapeHtml(node.section || "DEFAULT")}${node.cyclomatic_complexity == null ? "" : ` | Complexity (CC): ${node.cyclomatic_complexity}`} | Statements: ${node.statement_count ?? stmts.length}
        ${node.flow_note ? `<div>${escapeHtml(node.flow_note)}</div>` : ""}
      </div>
    </div>
    <div style="display:flex;align-items:center;gap:6px;">
      ${isCfg ? '<button type="button" class="btn-secondary" id="ncfg-fit" style="padding:3px 10px;font-size:11px;">Fit</button><button type="button" class="btn-secondary" id="ncfg-reset" style="padding:3px 10px;font-size:11px;">1:1</button>' : ""}
      <button type="button" class="btn-secondary" id="ncfg-close" style="padding:3px 10px;font-size:11px;">Close</button>
    </div>
  `;
  modal.appendChild(header);

  const body = document.createElement("div");
  body.className = "ncfg-modal-body";

  if (isCfg && typeof window.cytoscape === "function") {
    const canvas = document.createElement("div");
    canvas.className = "ncfg-modal-canvas";
    body.appendChild(canvas);
    modal.appendChild(body);
    backdrop.appendChild(modal);
    document.body.appendChild(backdrop);

    const nodeIds = new Set(
      rawElements.filter((e) => !e.data?.source && e.data?.id).map((e) => String(e.data?.id)),
    );
    const elements = rawElements.filter((e) => {
      if (!e.data?.source) return true;
      return nodeIds.has(String(e.data.source)) && nodeIds.has(String(e.data.target));
    });

    const factory = window.cytoscape as unknown as CfgCyFactory;
    const layoutName = typeof window.dagre !== "undefined" ? "dagre" : "breadthfirst";
    cyLevel3 = factory({
      container: canvas,
      elements,
      style: getCfgCytoStyle(),
      layout: { name: layoutName, rankDir: "TB", nodeSep: 30, rankSep: 42, padding: 28, animate: false },
      wheelSensitivity: 0.25,
      minZoom: 0.1,
      maxZoom: 2.5,
    });
    cyLevel3.fit(undefined, 32);
    if (cyLevel3.zoom() > 1.05) {
      cyLevel3.zoom(1.05);
      cyLevel3.center();
    }
    document.getElementById("ncfg-fit")?.addEventListener("click", () => cyLevel3?.fit(undefined, 32));
    document.getElementById("ncfg-reset")?.addEventListener("click", () => {
      cyLevel3?.reset();
      cyLevel3?.fit(undefined, 32);
    });
  } else {
    const wrap = document.createElement("div");
    wrap.className = "ncfg-linear-wrap";
    if (stmts.length === 0) {
      wrap.innerHTML = `<div style="padding:24px;text-align:center;color:var(--text-secondary);font-size:13px;">${escapeHtml(node.cfg_eligibility_reason || "No intraprocedure flowchart statements recorded for this routine.")}</div>`;
    } else {
      const rowsHtml = stmts
        .map(
          (s) => `
          <tr>
            <td style="width:68px;color:#64748b;font-weight:600;">${s.line ? `L${s.line}` : "--"}</td>
            <td style="width:130px;font-weight:700;color:#0056b3;">${escapeHtml(s.verb || "STMT")}</td>
            <td style="font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:pre-wrap;">${escapeHtml(s.text || "")}</td>
          </tr>`,
        )
        .join("");
      wrap.innerHTML = `
        <table class="ndict-table" style="font-size:12px;">
          <thead><tr><th>Line</th><th>Operation</th><th>Statement Source</th></tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>`;
    }
    body.appendChild(wrap);
    modal.appendChild(body);
    backdrop.appendChild(modal);
    document.body.appendChild(backdrop);
  }

  document.getElementById("ncfg-close")?.addEventListener("click", close);
}
