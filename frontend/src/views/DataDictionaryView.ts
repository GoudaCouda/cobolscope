import type { DataDictionaryPayload, DictionaryRow } from "../types/portal";
import { escapeHtml } from "../utils/html";
import { createTabbedCodeHost, type TabbedCodeHost } from "./TabbedCodeHost";
import { decodeSampleFieldValue } from "./SampleRecordDecoder";

export interface DataDictionaryViewOptions {
  onJumpToRoutine?: (routine: string, section: string) => void;
  getProgramIds?: () => Set<string>;
  onSelectProgram?: (progId: string) => void;
}

export interface DataDictionaryView {
  mount: (
    container: HTMLElement,
    payload: DataDictionaryPayload,
    sourceText: string,
    copybookSources?: Record<string, string>,
    fieldId?: string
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

// Same field order as the CLI. Export all filtered rows, including those
// beyond the current render window.
export function dictionaryCsv(rows: DictionaryRow[]): string {
  const lines = [
    "Section,Level,Field Name,Field ID,Qualified Path,Logical Type,PIC,USAGE,Byte Offset,Relative Offset,Byte Length,Occurs,Redefines,Initial Value,Level 88 Conditions,Referencing Paragraphs,Is Filler,Start Pos,End Pos,FM Type",
  ];
  for (const r of rows) {
    const conditions = (r.conditions_88 ?? []).map(c => `${c.name} = ${(c.values ?? []).join(",")}`);
    const cells = [
      r.section, r.level, r.name, r.id, r.qualified_name, r.logical_type, r.pic, r.usage,
      r.byte_offset, r.relative_offset, r.byte_length, r.occurs_str ?? r.occurs, r.redefines,
      r.value ?? r.initial_value, conditions.join("; "), r.references?.join("; "),
      r.is_filler ? "True" : "False", r.start_pos, r.end_pos, r.fm_type,
    ];
    lines.push(cells.map(value => `"${String(value ?? "").replaceAll('"', '""')}"`).join(","));
  }
  return lines.join("\n") + "\n";
}

// Derive tree furniture once from the complete preorder, before filtering or pagination.
function dictionaryTree(rows: DictionaryRow[]) {
  const layout = new Map<DictionaryRow, { guides: string[]; sectionBreak: boolean }>();
  const ancestors: string[] = [];
  let seen05 = false;
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const depth = row.depth ?? 0;
    if (!depth) {
      seen05 = false;
      ancestors.length = 0;
      continue;
    }
    let next = i + 1;
    while (next < rows.length && (rows[next].depth ?? 0) > depth) next++;
    const sibling = rows[next]?.depth === depth;
    ancestors.length = depth - 1;
    layout.set(row, {
      guides: [...ancestors, sibling ? "tee" : "elbow"],
      sectionBreak: row.level === 5 && seen05,
    });
    ancestors.push(sibling ? "line" : "");
    if (row.level === 5) seen05 = true;
  }
  return layout;
}

export function createDataDictionaryView(
  options: DataDictionaryViewOptions = {}
): DataDictionaryView {
  let currentPayload: DataDictionaryPayload | null = null;
  let currentSource = "";
  let copies: Record<string, string> = {};
  let currentRows: DictionaryRow[] = [];
  let tree = dictionaryTree(currentRows);
  let filteredRows: DictionaryRow[] = [];
  let codeHost: TabbedCodeHost | null = null;
  let activeRow: DictionaryRow | undefined;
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
          <button type="button" id="ndict-sample-toggle" class="btn-secondary" title="Paste a raw record line (e.g. from SDSF) to decode fields live">Sample Decoder</button>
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
      <div class="ndict-record-bar" id="ndict-record-bar" hidden>
        <span class="ndict-record-title" id="ndict-record-title"></span>
        <span class="ndict-record-meta" id="ndict-record-meta"></span>
      </div>
      <div class="ndict-sample-bar" id="ndict-sample-bar" hidden>
        <input type="text" id="ndict-sample-input" class="ndict-sample-input" placeholder="Paste raw record line (e.g. from SDSF) to decode fields live..." autocomplete="off" spellcheck="false" />
        <span class="ndict-sample-len" id="ndict-sample-len">0 B</span>
        <button type="button" id="ndict-sample-clear" class="btn-secondary" style="padding:3px 8px;font-size:11px;">Clear</button>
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
                <th class="ndict-zone-gap" id="ndict-th-sample" hidden>Sample Value</th>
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
            <button type="button" id="ndict-code-close" class="btn-secondary" style="padding:2px 8px;font-size:11px;">Close</button>
          </div>
          <div class="source-table-wrap" style="flex:1;min-height:0;overflow:auto;">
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

    document.getElementById("ndict-sample-toggle")?.addEventListener("click", () => {
      const bar = document.getElementById("ndict-sample-bar");
      if (!bar) return;
      bar.hidden = !bar.hidden;
      if (!bar.hidden) {
        (document.getElementById("ndict-sample-input") as HTMLInputElement | null)?.focus();
      }
    });
    document.getElementById("ndict-sample-input")?.addEventListener("input", () => {
      const inp = document.getElementById("ndict-sample-input") as HTMLInputElement | null;
      const badge = document.getElementById("ndict-sample-len");
      if (badge) badge.textContent = `${inp?.value.length || 0} B`;
      renderRows();
    });
    document.getElementById("ndict-sample-clear")?.addEventListener("click", () => {
      const inp = document.getElementById("ndict-sample-input") as HTMLInputElement | null;
      const badge = document.getElementById("ndict-sample-len");
      if (inp) inp.value = "";
      if (badge) badge.textContent = "0 B";
      renderRows();
    });
    document.getElementById("ndict-export-xlsx")?.addEventListener("click", exportXlsx);
    document.getElementById("ndict-export-cpy")?.addEventListener("click", exportCopybook);
    document.getElementById("ndict-export-csv")?.addEventListener("click", exportCsv);

    codeHost = createTabbedCodeHost({
      tbody: document.getElementById("ndict-code-tbody"),
      tabsEl: document.getElementById("ndict-code-tabs"),
      badgeEl: document.getElementById("ndict-code-badge"),
      lineIdPrefix: "ndict-line-",
      getProgramIds: options.getProgramIds,
      onSelectProgram: options.onSelectProgram,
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
    triggerDownload(
      `${currentPayload.program_id || "dictionary"}_dict.csv`,
      dictionaryCsv(filteredRows),
      "text/csv;charset=utf-8"
    );
  }

  function findLineInSource(fieldName: string, startLine = 1, endLine?: number, source = currentSource): number {
    if (!source || !fieldName) return 0;
    const target = fieldName.toUpperCase();
    const lines = source.split(/\r?\n/);
    const lo = Math.max(1, startLine);
    const hi = endLine ? Math.min(lines.length, endLine) : lines.length;
    for (let ln = lo; ln <= hi; ln++) {
      if (lines[ln - 1].toUpperCase().includes(target)) {
        return ln;
      }
    }
    return 0;
  }

  function openCodeForRow(
    r: DictionaryRow,
    targetLine?: number,
    badgeText?: string,
    targetEndLine?: number,
    tabKey = "__MAIN__"
  ): void {
    const pane = document.getElementById("ndict-code-pane");
    if (!pane || !codeHost || !codeHost.hasTabSource(tabKey)) return;
    pane.style.display = "flex";
    const line = targetLine || r.start_line || 1;
    const end = targetEndLine || line;
    codeHost.switchTab(tabKey, {
      startLine: line,
      endLine: end,
      badgeText: badgeText || r.name || "FIELD",
      highlightField: r.name && !r.is_filler ? r.name : undefined,
    });
  }

  function applyFilter(selected?: DictionaryRow): void {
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

    if (selected) {
      activeRow = selected;
      renderLimit = Math.max(renderLimit, filteredRows.indexOf(selected) + 1);
    }
    const recBar = document.getElementById("ndict-record-bar");
    const recTitle = document.getElementById("ndict-record-title");
    const recMeta = document.getElementById("ndict-record-meta");
    if (recBar) {
      if (sec !== "ALL" && filteredRows.length > 0) {
        const maxEnd = filteredRows.reduce((acc, r) => Math.max(acc, Number(r.end_pos) || 0), 0);
        recBar.hidden = false;
        if (recTitle) recTitle.textContent = sec;
        if (recMeta) recMeta.textContent = `${filteredRows.length} fields${maxEnd > 0 ? ` · ${maxEnd} bytes max span` : ""}`;
      } else {
        recBar.hidden = true;
      }
    }
    renderRows();
  }

  function buildTreeCellHtml(r: DictionaryRow, badges: string[]): string {
    const guides = tree.get(r)?.guides;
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

  function buildRowEl(r: DictionaryRow): HTMLTableRowElement {
    const tr = document.createElement("tr");
    const isGrp = Boolean(r.has_children);
    const classes = [r.level === 1 ? "ndict-row-root" : isGrp ? "ndict-row-group" : "ndict-row-leaf"];
    if (tree.get(r)?.sectionBreak) classes.push("ndict-row-sec-break");
    if (r.is_filler) classes.push("ndict-filler-row");
    if (r.in_redefines) classes.push("ndict-redef-member");
    if (r.is_redefines_root) classes.push("ndict-redef-root");
    if (r === activeRow) classes.push("active");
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

    const sampleRaw = (document.getElementById("ndict-sample-input") as HTMLInputElement | null)?.value || "";
    const thSample = document.getElementById("ndict-th-sample");
    if (thSample) thSample.hidden = sampleRaw.length === 0;
    let sampleCellHtml = "";
    if (sampleRaw.length > 0) {
      const dec = decodeSampleFieldValue(r, sampleRaw);
      const badge88 = dec.matched88 ? ` <span class="ndict-badge badge-value">${escapeHtml(dec.matched88)}</span>` : "";
      sampleCellHtml = `<td class="ndict-zone-gap ndict-sample-cell"><code>${escapeHtml(dec.display)}</code>${badge88}</td>`;
    }

    tr.innerHTML = `
      <td style="text-align:center;"><span class="ndict-lvl">${String(r.level || 0).padStart(2, "0")}</span></td>
      <td class="tree-cell-td">${buildTreeCellHtml(r, badges)}</td>
      <td class="ndict-zone-gap range-text" style="text-align:right;font-family:monospace;">${escapeHtml(rangeStr)}</td>
      <td class="len-val" style="text-align:right;font-family:monospace;">${escapeHtml(r.byte_length)}</td>
      <td class="ndict-zone-gap" style="text-align:center;">${typeHtml}</td>
      <td style="font-family:monospace;font-size:11px;">${escapeHtml(r.pic || "—")}</td>
      <td style="font-family:monospace;font-size:11px;color:var(--text-muted);">${escapeHtml(r.usage || "")}</td>
      ${sampleCellHtml}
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
        const locations = currentPayload?.paragraph_locations;
        const loc = locations?.[ref.toUpperCase()] ?? locations?.[para];
        const tab = loc?.source_file || "__MAIN__";
        const source = loc?.source_file ? copies[tab] : currentSource;
        if (!source) return;
        const usageLine =
          loc && r.name
            ? findLineInSource(r.name, loc.start_line, loc.end_line, source) || loc.start_line
            : loc?.start_line || r.copy_line || 1;
        openCodeForRow(r, usageLine, `[USED IN ${para}] L${usageLine}`, usageLine, tab);
        return;
      }
      activeRow = r;
      if (r.is_from_copybook) {
        const cpyKey = r.source_file || "";
        if (cpyKey && codeHost?.hasTabSource(cpyKey)) {
          const lineInCpy = r.start_line && r.start_line > 0 ? r.start_line : 1;
          const endInCpy = r.end_line && r.end_line >= lineInCpy ? r.end_line : lineInCpy;
          openCodeForRow(
            r,
            lineInCpy,
            `[COPYBOOK] ${cpyKey}:${lineInCpy}`,
            endInCpy,
            cpyKey
          );
          return;
        }
        const fallbackLine =
          (r.copy_line && r.copy_line > 0 ? r.copy_line : 0) ||
          (r.name ? findLineInSource(r.name) : 0) ||
          1;
        const cpyLabel = r.source_file
          ? `[COPYBOOK] ${r.source_file}${r.start_line ? `:${r.start_line}` : ""}`
          : `[COPYBOOK] ${r.name || ""}`;
        openCodeForRow(r, fallbackLine, cpyLabel, fallbackLine, "__MAIN__");
        return;
      }
      openCodeForRow(r, r.start_line, `[FIELD] ${r.name || ""}`, r.end_line, "__MAIN__");
    });

    return tr;
  }

  function renderRows(): void {
    const tbody = document.getElementById("ndict-tbody");
    if (!tbody) return;
    const visible = filteredRows.slice(0, renderLimit);
    const frag = document.createDocumentFragment();
    visible.forEach(r => frag.appendChild(buildRowEl(r)));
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
    mount(container, payload, sourceText, copybookSources = {}, fieldId) {
      if (!container || !payload) return;
      buildShell(container);
      currentPayload = payload;
      currentSource = sourceText || "";
      copies = copybookSources;
      currentRows = payload.dictionary_rows || [];
      tree = dictionaryTree(currentRows);
      activeRow = undefined;
      renderLimit = INITIAL_ROW_LIMIT;

      codeHost?.setSources({
        mainLabel: `${payload.program_id || "PROGRAM"}.cbl`,
        mainSource: currentSource,
        copybooks: copybookSources || {},
        paragraphLocations: payload.paragraph_locations,
      });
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
      const selected = fieldId ? currentRows.find(r => r.id === fieldId) : undefined;
      if (searchEl) searchEl.value = selected?.qualified_name || selected?.name || "";
      applyFilter(selected);
      if (selected) {
        document.querySelector("#ndict-tbody tr.active")?.scrollIntoView?.({ block: "center" });
      }
    },
  };
}
