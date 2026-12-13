import type { DataDictionaryPayload, DictionaryRow } from "../types/portal";
import { escapeHtml } from "../utils/html";
import { createCodeViewer, type CodeViewer } from "./CodeViewer";

export interface DataDictionaryViewOptions {
  onJumpToRoutine?: (routine: string, section: string) => void;
}

export interface DataDictionaryView {
  mount: (container: HTMLElement, payload: DataDictionaryPayload, sourceText: string) => void;
}

const INITIAL_ROW_LIMIT = 250;

export function createDataDictionaryView(
  options: DataDictionaryViewOptions = {}
): DataDictionaryView {
  let currentPayload: DataDictionaryPayload | null = null;
  let currentSource = "";
  let currentRows: DictionaryRow[] = [];
  let filteredRows: DictionaryRow[] = [];
  let dictCodeViewer: CodeViewer | null = null;
  let activeRowIdx = -1;
  let renderLimit = INITIAL_ROW_LIMIT;

  function buildShell(container: HTMLElement): void {
    if (container.dataset.initialized === "1") return;
    container.dataset.initialized = "1";
    container.innerHTML = `
      <div class="ndict-toolbar">
        <div class="ndict-stats" id="ndict-stats"></div>
        <div class="ndict-controls">
          <input type="search" id="ndict-search" class="ndict-input" placeholder="Filter fields, paths, routines..." autocomplete="off" />
          <select id="ndict-section" class="ndict-select"><option value="ALL">All Sections</option></select>
          <select id="ndict-type" class="ndict-select"><option value="ALL">All Types</option></select>
          <button type="button" id="ndict-export-csv" class="btn-secondary" style="padding:4px 10px;font-size:12px;">CSV</button>
        </div>
      </div>
      <div class="ndict-workspace">
        <div class="ndict-table-wrap" id="ndict-table-wrap">
          <table class="ndict-table">
            <thead>
              <tr>
                <th style="width:52px;text-align:center;">Lvl</th>
                <th>Field Structure</th>
                <th style="width:105px;text-align:right;">Range</th>
                <th style="width:60px;text-align:right;">Len</th>
                <th style="width:130px;text-align:center;">Type</th>
                <th style="width:120px;">Picture</th>
                <th style="width:90px;">Usage</th>
                <th>Where-Used</th>
              </tr>
            </thead>
            <tbody id="ndict-tbody"></tbody>
          </table>
        </div>
        <div class="ndict-code-pane" id="ndict-code-pane" style="display:none;">
          <div class="ndict-code-header">
            <span class="ndict-code-badge" id="ndict-code-badge">SOURCE</span>
            <button type="button" id="ndict-code-close" class="btn-secondary" style="padding:2px 8px;font-size:11px;">Close</button>
          </div>
          <div class="source-table-wrap" style="flex:1;overflow:auto;">
            <table class="cobol-code-table"><tbody id="ndict-code-tbody"></tbody></table>
          </div>
        </div>
      </div>
    `;

    let searchTimer: number | null = null;
    document.getElementById("ndict-search")?.addEventListener("input", () => {
      if (searchTimer !== null) window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(() => {
        searchTimer = null;
        renderLimit = INITIAL_ROW_LIMIT;
        applyFilter();
      }, 120);
    });
    document.getElementById("ndict-section")?.addEventListener("change", () => {
      renderLimit = INITIAL_ROW_LIMIT;
      applyFilter();
    });
    document.getElementById("ndict-type")?.addEventListener("change", () => {
      renderLimit = INITIAL_ROW_LIMIT;
      applyFilter();
    });
    document.getElementById("ndict-code-close")?.addEventListener("click", () => {
      const pane = document.getElementById("ndict-code-pane");
      if (pane) pane.style.display = "none";
    });
    document.getElementById("ndict-export-csv")?.addEventListener("click", exportCsv);

    dictCodeViewer = createCodeViewer({
      tbody: document.getElementById("ndict-code-tbody"),
      badgeEl: document.getElementById("ndict-code-badge"),
      lineIdPrefix: "ndict-line-",
    });
  }

  function exportCsv(): void {
    if (!currentPayload || !filteredRows.length) return;
    const cols: Array<keyof DictionaryRow> = [
      "section",
      "level",
      "name",
      "qualified_name",
      "logical_type",
      "pic",
      "usage",
      "start_pos",
      "end_pos",
      "byte_length",
    ];
    const lines = [cols.join(",")];
    filteredRows.forEach((r) => {
      lines.push(cols.map((c) => `"${String(r[c] ?? "").replace(/"/g, '""')}"`).join(","));
    });
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${currentPayload.program_id || "dictionary"}_dict.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.setTimeout(() => URL.revokeObjectURL(url), 100);
  }

  function openCodeForRow(r: DictionaryRow, targetLine?: number, badgeText?: string): void {
    const pane = document.getElementById("ndict-code-pane");
    if (!pane || !dictCodeViewer || !currentSource) return;
    pane.style.display = "flex";
    const line = targetLine || r.start_line || 1;
    dictCodeViewer.highlightLines(line, r.end_line || line, {
      badgeText: badgeText || r.name || "FIELD",
    });
    if (r.name && !r.is_filler) {
      dictCodeViewer.highlightWord(r.name, true);
    }
  }

  function applyFilter(): void {
    const searchEl = document.getElementById("ndict-search") as HTMLInputElement | null;
    const secEl = document.getElementById("ndict-section") as HTMLSelectElement | null;
    const typeEl = document.getElementById("ndict-type") as HTMLSelectElement | null;
    const q = (searchEl?.value || "").toUpperCase().trim();
    const sec = secEl?.value || "ALL";
    const typ = typeEl?.value || "ALL";

    filteredRows = currentRows.filter((r) => {
      if (sec !== "ALL" && r.section !== sec) return false;
      if (typ !== "ALL" && r.logical_type !== typ) return false;
      if (!q) return true;
      const hay = `${r.name || ""} ${r.qualified_name || ""} ${(r.references || []).join(" ")}`.toUpperCase();
      return hay.includes(q);
    });
    renderRows();
  }

  function buildRowEl(r: DictionaryRow, idx: number): HTMLTableRowElement {
    const tr = document.createElement("tr");
    const isGrp = Boolean(r.has_children);
    tr.className =
      (r.level === 1 ? "ndict-row-root" : isGrp ? "ndict-row-group" : "ndict-row-leaf") +
      (idx === activeRowIdx ? " active" : "");

    const indentPx = Math.max(0, (r.depth || 0) * 14);
    const startPos = r.start_pos ?? 0;
    const endPos = r.end_pos ?? 0;
    const rangeStr = endPos > startPos ? `${startPos}-${endPos}` : `${r.start_pos ?? ""}`;
    const typeHtml = isGrp
      ? '<span class="ndict-grp-lbl">GROUP</span>'
      : `<span class="ndict-type-pill">${escapeHtml(r.logical_type)}</span>`;

    const badges: string[] = [];
    if (r.redefines) badges.push(`<span class="ndict-badge">REDEFINES ${escapeHtml(r.redefines)}</span>`);
    if (r.occurs_str) badges.push(`<span class="ndict-badge">OCCURS ${escapeHtml(r.occurs_str)}</span>`);
    if (r.value) badges.push(`<span class="ndict-badge">VALUE ${escapeHtml(r.value)}</span>`);

    const refs = r.references || [];
    const refsHtml = refs.length
      ? refs
          .slice(0, 6)
          .map((ref) => `<button type="button" class="ndict-ref-btn" data-ref="${escapeHtml(ref)}">${escapeHtml(ref)}</button>`)
          .join("") + (refs.length > 6 ? `<span class="ndict-more">+${refs.length - 6}</span>` : "")
      : '<span style="color:var(--text-muted)">—</span>';

    tr.innerHTML = `
      <td style="text-align:center;"><span class="ndict-lvl">${String(r.level || 0).padStart(2, "0")}</span></td>
      <td><div style="padding-left:${indentPx}px;display:flex;align-items:center;gap:6px;flex-wrap:wrap;"><span class="ndict-fname">${escapeHtml(r.name)}</span>${badges.join("")}</div></td>
      <td style="text-align:right;font-family:monospace;">${escapeHtml(rangeStr)}</td>
      <td style="text-align:right;font-family:monospace;">${escapeHtml(r.byte_length)}</td>
      <td style="text-align:center;">${typeHtml}</td>
      <td style="font-family:monospace;font-size:11px;">${escapeHtml(r.pic || "—")}</td>
      <td style="font-family:monospace;font-size:11px;color:var(--text-muted);">${escapeHtml(r.usage || "")}</td>
      <td><div class="ndict-refs">${refsHtml}</div></td>
    `;

    tr.addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      const refBtn = target?.closest?.(".ndict-ref-btn") as HTMLElement | null;
      if (refBtn) {
        e.stopPropagation();
        const ref = refBtn.dataset.ref || "";
        const parts = ref.split(" > ");
        const para = (parts.length > 1 ? parts[1] : parts[0]).trim().toUpperCase();
        const sec = parts.length > 1 ? parts[0].trim() : "";
        if (e.ctrlKey || e.metaKey) {
          options.onJumpToRoutine?.(para, sec);
          return;
        }
        const loc = currentPayload?.paragraph_locations?.[para];
        openCodeForRow(r, loc ? loc.start_line : r.start_line, `[ROUTINE] ${para}`);
        return;
      }
      activeRowIdx = idx;
      openCodeForRow(r, r.start_line, `[FIELD] ${r.name || ""}`);
    });

    return tr;
  }

  function renderRows(): void {
    const tbody = document.getElementById("ndict-tbody");
    if (!tbody) return;
    const visible = filteredRows.slice(0, renderLimit);
    const frag = document.createDocumentFragment();
    visible.forEach((r, idx) => frag.appendChild(buildRowEl(r, idx)));
    if (filteredRows.length > visible.length) {
      const moreTr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 8;
      td.style.cssText = "text-align:center;padding:10px;";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-secondary";
      btn.textContent = `Show more (${filteredRows.length - visible.length} remaining)...`;
      btn.onclick = () => {
        renderLimit += 500;
        renderRows();
      };
      td.appendChild(btn);
      moreTr.appendChild(td);
      frag.appendChild(moreTr);
    }
    tbody.replaceChildren(frag);
  }

  return {
    mount(container, payload, sourceText) {
      if (!container || !payload) return;
      buildShell(container);
      currentPayload = payload;
      currentSource = sourceText || "";
      currentRows = payload.dictionary_rows || [];
      activeRowIdx = -1;
      renderLimit = INITIAL_ROW_LIMIT;

      dictCodeViewer?.setSource(currentSource);
      const codePane = document.getElementById("ndict-code-pane");
      if (codePane) codePane.style.display = "none";

      const s = payload.summary || {};
      const statsEl = document.getElementById("ndict-stats");
      if (statsEl) {
        statsEl.innerHTML = `
          <span><b>${s.total_fields || 0}</b> fields</span>
          <span><b>${s.ws_bytes || 0}</b> WS bytes</span>
          <span><b>${s.total_redefines || 0}</b> redefines</span>
          <span><b>${s.total_88s || 0}</b> 88s</span>
        `;
      }

      const secEl = document.getElementById("ndict-section");
      if (secEl) {
        secEl.innerHTML =
          '<option value="ALL">All Sections</option>' +
          (payload.available_sections || [])
            .map((sec) => `<option value="${escapeHtml(sec)}">${escapeHtml(sec)}</option>`)
            .join("");
      }
      const typeEl = document.getElementById("ndict-type");
      if (typeEl) {
        typeEl.innerHTML =
          '<option value="ALL">All Types</option>' +
          (payload.available_types || [])
            .map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`)
            .join("");
      }

      const searchEl = document.getElementById("ndict-search") as HTMLInputElement | null;
      if (searchEl) searchEl.value = "";
      applyFilter();
    },
  };
}
