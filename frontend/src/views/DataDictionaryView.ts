import type { DataDictionaryPayload, DictionaryRow } from "../types/portal";
import { escapeHtml } from "../utils/html";
import { createCodeViewer, type CodeViewer } from "./CodeViewer";

export interface DataDictionaryViewOptions {
  onJumpToRoutine?: (routine: string, section: string) => void;
}

export interface DataDictionaryView {
  mount: (
    container: HTMLElement,
    payload: DataDictionaryPayload,
    sourceText: string,
    copybookSources?: Record<string, string>
  ) => void;
}

const INITIAL_ROW_LIMIT = 250;

function typePillClass(logicalType?: string): string {
  const t = (logicalType || "").toLowerCase();
  if (t.includes("packed") || t.includes("comp-3")) return "ndict-type-pill pill-packed";
  if (t.includes("binary") || t.includes("comp-4") || t.includes("comp-5") || t.includes("smallint") || t.includes("integer")) {
    return "ndict-type-pill pill-binary";
  }
  if (t.includes("numeric") || t.includes("decimal") || t.includes("float")) return "ndict-type-pill pill-numeric";
  if (t.includes("88") || t.includes("condition")) return "ndict-type-pill pill-cond88";
  return "ndict-type-pill";
}

function formatTypeLabel(logicalType?: string): string {
  const raw = (logicalType || "").trim();
  if (!raw) return "—";
  return raw.replace(/\s*\([^)]*\)/g, "").trim() || raw;
}

function triggerDownload(filename: string, content: BlobPart, mimeType: string): void {
  if (typeof Blob === "undefined") return;
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  window.setTimeout(() => URL.revokeObjectURL(url), 100);
}

export function createDataDictionaryView(
  options: DataDictionaryViewOptions = {}
): DataDictionaryView {
  let currentPayload: DataDictionaryPayload | null = null;
  let currentSource = "";
  let currentCopybooks: Record<string, string> = {};
  let openCopybookTabs: string[] = [];
  let activeCodeTab = "__MAIN__";
  let lastCopyLine = 0;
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
          <div class="ndict-export-wrap" id="ndict-export-wrap">
            <button type="button" id="ndict-export-btn" class="btn-secondary ndict-export-btn" aria-haspopup="true" aria-expanded="false">Export &#9662;</button>
            <div class="ndict-export-menu" id="ndict-export-menu" hidden>
              <button type="button" id="ndict-export-xlsx" class="ndict-export-item">Excel (.xlsx)</button>
              <button type="button" id="ndict-export-cpy" class="ndict-export-item">Copybook (.cpy)</button>
              <button type="button" id="ndict-export-csv" class="ndict-export-item">CSV (.csv)</button>
            </div>
          </div>
        </div>
      </div>
      <div class="ndict-workspace">
        <div class="ndict-table-wrap" id="ndict-table-wrap">
          <table class="ndict-table">
            <thead>
              <tr>
                <th style="width:52px;text-align:center;">Lvl</th>
                <th>Field Structure</th>
                <th class="ndict-zone-gap" style="width:110px;text-align:right;">Range</th>
                <th style="width:60px;text-align:right;">Len</th>
                <th class="ndict-zone-gap" style="width:136px;text-align:center;">Type</th>
                <th style="width:120px;">Picture</th>
                <th style="width:90px;">Usage</th>
                <th class="ndict-zone-gap">Where-Used</th>
              </tr>
            </thead>
            <tbody id="ndict-tbody"></tbody>
          </table>
        </div>
        <div class="ndict-code-pane" id="ndict-code-pane" style="display:none;">
          <div class="ndict-code-tabs" id="ndict-code-tabs"></div>
          <div class="ndict-code-header">
            <span class="ndict-code-badge" id="ndict-code-badge">SOURCE</span>
            <div style="display:flex;align-items:center;gap:6px;">
              <button type="button" id="ndict-jump-copy" class="btn-secondary ndict-jump-copy-btn" hidden>Jump to COPY</button>
              <button type="button" id="ndict-code-close" class="btn-secondary" style="padding:2px 8px;font-size:11px;">Close</button>
            </div>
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
    document.getElementById("ndict-jump-copy")?.addEventListener("click", () => {
      if (lastCopyLine > 0) {
        switchCodeTab("__MAIN__", lastCopyLine, `[COPY] L${lastCopyLine}`);
      }
    });

    const exportBtn = document.getElementById("ndict-export-btn");
    const exportMenu = document.getElementById("ndict-export-menu");
    exportBtn?.addEventListener("click", (e) => {
      e.stopPropagation();
      if (!exportMenu) return;
      const nextHidden = !exportMenu.hidden;
      exportMenu.hidden = nextHidden;
      exportBtn.setAttribute("aria-expanded", String(!nextHidden));
    });
    document.addEventListener("click", () => {
      if (exportMenu && !exportMenu.hidden) {
        exportMenu.hidden = true;
        exportBtn?.setAttribute("aria-expanded", "false");
      }
    });

    document.getElementById("ndict-export-xlsx")?.addEventListener("click", exportXlsx);
    document.getElementById("ndict-export-cpy")?.addEventListener("click", exportCopybook);
    document.getElementById("ndict-export-csv")?.addEventListener("click", exportCsv);

    dictCodeViewer = createCodeViewer({
      tbody: document.getElementById("ndict-code-tbody"),
      badgeEl: document.getElementById("ndict-code-badge"),
      lineIdPrefix: "ndict-line-",
    });
  }

  function exportXlsx(): void {
    const b64 = currentPayload?.xlsx_base64;
    if (!b64) return;
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) {
      bytes[i] = bin.charCodeAt(i);
    }
    triggerDownload(
      `${currentPayload?.program_id || "dictionary"}_dict.xlsx`,
      bytes,
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    );
  }

  function exportCopybook(): void {
    const cpyMap = currentPayload?.root_copybooks;
    if (!cpyMap) return;
    const text = Object.values(cpyMap).filter(Boolean).join("\n\n");
    if (!text) return;
    triggerDownload(
      `${currentPayload?.program_id || "dictionary"}_records.cpy`,
      text,
      "text/plain;charset=utf-8"
    );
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
    triggerDownload(
      `${currentPayload.program_id || "dictionary"}_dict.csv`,
      lines.join("\n"),
      "text/csv;charset=utf-8"
    );
  }

  function findLineInSource(fieldName: string, startLine = 1, endLine?: number): number {
    if (!currentSource || !fieldName) return 0;
    const target = fieldName.toUpperCase();
    const lines = currentSource.split(/\r?\n/);
    const lo = Math.max(1, startLine);
    const hi = endLine ? Math.min(lines.length, endLine) : lines.length;
    for (let ln = lo; ln <= hi; ln++) {
      if (lines[ln - 1].toUpperCase().includes(target)) {
        return ln;
      }
    }
    return 0;
  }

  function renderCodeTabs(): void {
    const tabsEl = document.getElementById("ndict-code-tabs");
    if (!tabsEl) return;
    const mainName = `${currentPayload?.program_id || "PROGRAM"}.cbl`;
    const frag = document.createDocumentFragment();

    const mainBtn = document.createElement("button");
    mainBtn.type = "button";
    mainBtn.className = `ndict-code-tab${activeCodeTab === "__MAIN__" ? " active" : ""}`;
    mainBtn.textContent = mainName;
    mainBtn.onclick = () => switchCodeTab("__MAIN__");
    frag.appendChild(mainBtn);

    openCopybookTabs.forEach((cpyName) => {
      const tabWrap = document.createElement("div");
      tabWrap.className = `ndict-code-tab${activeCodeTab === cpyName ? " active" : ""}`;

      const lbl = document.createElement("button");
      lbl.type = "button";
      lbl.className = "ndict-code-tab-lbl";
      lbl.textContent = cpyName;
      lbl.onclick = () => switchCodeTab(cpyName);
      tabWrap.appendChild(lbl);

      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "ndict-code-tab-close";
      closeBtn.title = `Close ${cpyName}`;
      closeBtn.textContent = "×";
      closeBtn.onclick = (e) => {
        e.stopPropagation();
        openCopybookTabs = openCopybookTabs.filter((n) => n !== cpyName);
        if (activeCodeTab === cpyName) {
          switchCodeTab("__MAIN__");
        } else {
          renderCodeTabs();
        }
      };
      tabWrap.appendChild(closeBtn);
      frag.appendChild(tabWrap);
    });

    tabsEl.replaceChildren(frag);
  }

  function switchCodeTab(
    tabKey: string,
    targetLine?: number,
    badgeText?: string,
    targetEndLine?: number,
    highlightField?: string
  ): void {
    const nextSource = tabKey === "__MAIN__" ? currentSource : currentCopybooks[tabKey] || "";
    const tabChanged = activeCodeTab !== tabKey;
    activeCodeTab = tabKey;

    if (tabKey !== "__MAIN__" && !openCopybookTabs.includes(tabKey)) {
      openCopybookTabs.push(tabKey);
    }
    renderCodeTabs();

    const jumpCopyBtn = document.getElementById("ndict-jump-copy") as HTMLButtonElement | null;
    if (jumpCopyBtn) {
      jumpCopyBtn.hidden = tabKey === "__MAIN__" || lastCopyLine <= 0;
    }

    if (dictCodeViewer && (tabChanged || dictCodeViewer.getLineCount() === 0)) {
      dictCodeViewer.setSource(nextSource);
    }

    if (dictCodeViewer && targetLine && targetLine > 0) {
      dictCodeViewer.highlightLines(targetLine, targetEndLine || targetLine, {
        badgeText: badgeText || (tabKey === "__MAIN__" ? `L${targetLine}` : `${tabKey}:${targetLine}`),
      });
    }
    if (dictCodeViewer && highlightField) {
      dictCodeViewer.highlightWord(highlightField, true);
    }
  }

  function openCodeForRow(
    r: DictionaryRow,
    targetLine?: number,
    badgeText?: string,
    targetEndLine?: number,
    tabKey = "__MAIN__"
  ): void {
    const pane = document.getElementById("ndict-code-pane");
    const srcForTab = tabKey === "__MAIN__" ? currentSource : currentCopybooks[tabKey];
    if (!pane || !dictCodeViewer || !srcForTab) return;
    pane.style.display = "flex";
    const line = targetLine || r.start_line || 1;
    const end = targetEndLine || line;
    switchCodeTab(
      tabKey,
      line,
      badgeText || r.name || "FIELD",
      end,
      r.name && !r.is_filler ? r.name : undefined
    );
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

  function buildTreeCellHtml(r: DictionaryRow, badges: string[]): string {
    const guides = Array.isArray(r.tree_guides) && r.tree_guides.length > 0 ? r.tree_guides : null;
    const guidesHtml = guides
      ? `<div class="tree-guides" aria-hidden="true">${guides
          .map((g) => `<span class="tree-guide-col${g ? ` ${escapeHtml(g)}` : ""}"></span>`)
          .join("")}</div>`
      : "";
    const indentStyle = guides ? "" : `padding-left:${Math.max(0, (r.depth || 0) * 16)}px;`;

    const conds = Array.isArray(r.conditions_88) ? r.conditions_88 : [];
    const condsHtml = conds.length
      ? `<div class="ndict-cond88-block">${conds
          .map(
            (c) =>
              `<div class="ndict-cond88-item"><b>88 ${escapeHtml(c.name)}:</b> ${escapeHtml((c.values || []).join(", "))}</div>`
          )
          .join("")}</div>`
      : "";

    return `
      <div class="tree-cell-wrap" style="${indentStyle}">
        ${guidesHtml}
        <div class="tree-content">
          <div class="tree-label-wrap">
            <span class="ndict-fname">${escapeHtml(r.name)}</span>
            ${badges.join("")}
          </div>
          ${condsHtml}
        </div>
      </div>
    `;
  }

  function buildRowEl(r: DictionaryRow, idx: number): HTMLTableRowElement {
    const tr = document.createElement("tr");
    const isGrp = Boolean(r.has_children);
    const classes = [r.level === 1 ? "ndict-row-root" : isGrp ? "ndict-row-group" : "ndict-row-leaf"];
    if (r.is_05_break) classes.push("ndict-row-sec-break");
    if (r.is_filler) classes.push("ndict-filler-row");
    if (r.in_redefines) classes.push("ndict-redef-member");
    if (r.is_redefines_root) classes.push("ndict-redef-root");
    if (idx === activeRowIdx) classes.push("active");
    tr.className = classes.join(" ");

    const startPos = r.start_pos ?? 0;
    const endPos = r.end_pos ?? 0;
    const rangeStr = endPos > startPos ? `${startPos}-${endPos}` : `${r.start_pos ?? ""}`;
    const typeHtml = isGrp
      ? '<span style="color:var(--text-muted)">—</span>'
      : `<span class="${typePillClass(r.logical_type)}" title="${escapeHtml(r.logical_type)}">${escapeHtml(formatTypeLabel(r.logical_type))}</span>`;

    const occursText = r.occurs_str || r.occurs;
    const valueText = r.value ?? r.initial_value;
    const badges: string[] = [];
    if (r.redefines) badges.push(`<span class="ndict-badge badge-redef">REDEFINES ${escapeHtml(r.redefines)}</span>`);
    if (occursText) badges.push(`<span class="ndict-badge badge-occurs">OCCURS ${escapeHtml(occursText)}</span>`);
    if (valueText) badges.push(`<span class="ndict-badge badge-value">VALUE ${escapeHtml(valueText)}</span>`);

    const refs = r.references || [];
    const refsHtml = refs.length
      ? refs
          .slice(0, 6)
          .map((ref) => `<button type="button" class="ndict-ref-btn" data-ref="${escapeHtml(ref)}">${escapeHtml(ref)}</button>`)
          .join("") + (refs.length > 6 ? `<span class="ndict-more">+${refs.length - 6}</span>` : "")
      : '<span style="color:var(--text-muted)">—</span>';

    tr.innerHTML = `
      <td style="text-align:center;"><span class="ndict-lvl">${String(r.level || 0).padStart(2, "0")}</span></td>
      <td class="tree-cell-td">${buildTreeCellHtml(r, badges)}</td>
      <td class="ndict-zone-gap range-text" style="text-align:right;font-family:monospace;">${escapeHtml(rangeStr)}</td>
      <td class="len-val" style="text-align:right;font-family:monospace;">${escapeHtml(r.byte_length)}</td>
      <td class="ndict-zone-gap" style="text-align:center;">${typeHtml}</td>
      <td style="font-family:monospace;font-size:11px;">${escapeHtml(r.pic || "—")}</td>
      <td style="font-family:monospace;font-size:11px;color:var(--text-muted);">${escapeHtml(r.usage || "")}</td>
      <td class="ndict-zone-gap"><div class="ndict-refs">${refsHtml}</div></td>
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
        const usageLine =
          loc && r.name
            ? findLineInSource(r.name, loc.start_line, loc.end_line) || loc.start_line
            : loc?.start_line || r.copy_line || 1;
        lastCopyLine = 0;
        openCodeForRow(r, usageLine, `[USED IN ${para}] L${usageLine}`, usageLine, "__MAIN__");
        return;
      }
      activeRowIdx = idx;
      if (r.is_from_copybook) {
        lastCopyLine =
          (r.copy_line && r.copy_line > 0 ? r.copy_line : 0) ||
          (r.name ? findLineInSource(r.name) : 0);
        const cpyKey = r.source_file || "";
        if (cpyKey && currentCopybooks[cpyKey]) {
          const lineInCpy = r.start_line && r.start_line > 0 ? r.start_line : 1;
          openCodeForRow(
            r,
            lineInCpy,
            `[COPYBOOK] ${cpyKey}:${lineInCpy}`,
            r.end_line || lineInCpy,
            cpyKey
          );
          return;
        }
        const fallbackLine = lastCopyLine || 1;
        const cpyLabel = r.source_file
          ? `[COPYBOOK] ${r.source_file}${r.start_line ? `:${r.start_line}` : ""}`
          : `[COPYBOOK] ${r.name || ""}`;
        openCodeForRow(r, fallbackLine, cpyLabel, fallbackLine, "__MAIN__");
        return;
      }
      lastCopyLine = 0;
      openCodeForRow(r, r.start_line, `[FIELD] ${r.name || ""}`, r.end_line, "__MAIN__");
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

  function populateSectionDropdown(payload: DataDictionaryPayload): void {
    const secEl = document.getElementById("ndict-section");
    if (!secEl) return;
    const groups = payload.record_filter_groups;
    const memSecs = payload.memory_sections;
    if (groups || memSecs) {
      const parts: string[] = ['<option value="ALL">All Sections</option>'];
      const addGroup = (label: string, items?: Array<{ value: string; label: string }>) => {
        if (!items || !items.length) return;
        parts.push(`<optgroup label="${escapeHtml(label)}">`);
        items.forEach((it) => {
          parts.push(`<option value="${escapeHtml(it.value)}">${escapeHtml(it.label)}</option>`);
        });
        parts.push("</optgroup>");
      };
      addGroup("Input Records", groups?.input_records);
      addGroup("Output Records", groups?.output_records);
      addGroup("Report Records", groups?.report_records);
      addGroup("Other File Records", groups?.other_records);
      addGroup("Memory Sections", memSecs);
      secEl.innerHTML = parts.join("");
      return;
    }
    secEl.innerHTML =
      '<option value="ALL">All Sections</option>' +
      (payload.available_sections || [])
        .map((sec) => `<option value="${escapeHtml(sec)}">${escapeHtml(sec)}</option>`)
        .join("");
  }

  return {
    mount(container, payload, sourceText, copybookSources = {}) {
      if (!container || !payload) return;
      buildShell(container);
      currentPayload = payload;
      currentSource = sourceText || "";
      currentCopybooks = copybookSources || {};
      openCopybookTabs = [];
      activeCodeTab = "__MAIN__";
      lastCopyLine = 0;
      currentRows = payload.dictionary_rows || [];
      activeRowIdx = -1;
      renderLimit = INITIAL_ROW_LIMIT;

      dictCodeViewer?.setSource(currentSource);
      renderCodeTabs();
      const codePane = document.getElementById("ndict-code-pane");
      if (codePane) codePane.style.display = "none";

      const xlsxBtn = document.getElementById("ndict-export-xlsx") as HTMLButtonElement | null;
      if (xlsxBtn) xlsxBtn.hidden = !payload.xlsx_base64;
      const cpyBtn = document.getElementById("ndict-export-cpy") as HTMLButtonElement | null;
      const hasCpy = Boolean(payload.root_copybooks && Object.keys(payload.root_copybooks).length > 0);
      if (cpyBtn) cpyBtn.hidden = !hasCpy;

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

      populateSectionDropdown(payload);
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
