import { cssEscapeToken, escapeHtml } from "../utils/html";

export { escapeHtml };

export function formatCodeLineHtml(lineStr: string): string {
  const s = lineStr || "";
  const isComment =
    (s.length >= 7 && (s[6] === "*" || s[6] === "/")) || /^\s*\*>/i.test(s);
  if (isComment) {
    return `<span class="code-comment">${escapeHtml(s)}</span>`;
  }
  return s.replace(/([A-Za-z0-9_-]+)|([^A-Za-z0-9_-]+)/g, (_, word: string, sep: string) => {
    if (word) {
      const upper = word.toUpperCase();
      return `<span class="code-word" data-word="${escapeHtml(upper)}">${escapeHtml(word)}</span>`;
    }
    return escapeHtml(sep);
  });
}

export interface CodeViewerConfig {
  tbody: HTMLElement | null;
  table?: HTMLElement | null;
  emptyState?: HTMLElement | null;
  lineCountEl?: HTMLElement | null;
  badgeEl?: HTMLElement | null;
  lineIdPrefix?: string;
  deferredThreshold?: number;
  virtualThreshold?: number;
  rowHeight?: number;
  overscan?: number;
  enableLineClick?: boolean;
  scrollContainer?: HTMLElement | null;
  document?: Document;
  onLineClick?: (lineNum: number, td: HTMLElement, ev: MouseEvent) => void;
  onWordClick?: (word: string, el: HTMLElement, ev: MouseEvent) => void;
}

export interface CodeViewer {
  setSource: (sourceText: string) => void;
  highlightLines: (
    startLine: number,
    endLine?: number,
    options?: { badgeText?: string; scroll?: boolean }
  ) => void;
  focusLine: (lineNum: number, badgeText?: string) => void;
  clearLineHighlights: () => void;
  highlightWord: (word: string, forceState?: boolean) => void;
  clearWordHighlight: () => void;
  jumpOrSearch: (rawQuery: string, options?: { highlightMatch?: boolean }) => number;
  getLineCount: () => number;
}

export function createCodeViewer(cfg: CodeViewerConfig): CodeViewer {
  const tbody = cfg.tbody;
  const table = cfg.table || null;
  const emptyState = cfg.emptyState || null;
  const lineCountEl = cfg.lineCountEl || null;
  const badgeEl = cfg.badgeEl || null;
  const lineIdPrefix = cfg.lineIdPrefix || "code-line-";
  const deferredThreshold = typeof cfg.deferredThreshold === "number" ? cfg.deferredThreshold : 80;
  const virtualThreshold = typeof cfg.virtualThreshold === "number" ? cfg.virtualThreshold : 300;
  const rowHeight = typeof cfg.rowHeight === "number" ? cfg.rowHeight : 20;
  const overscan = typeof cfg.overscan === "number" ? cfg.overscan : 40;
  const enableLineClick = cfg.enableLineClick !== false;
  const doc = cfg.document || (tbody && tbody.ownerDocument) || document;
  const scrollContainer =
    cfg.scrollContainer ||
    (tbody && typeof tbody.closest === "function"
      ? (tbody.closest(".source-table-wrap, .code-body-wrap, .dict-code-body") as HTMLElement | null)
      : null);

  let lines: string[] = [];
  let formattedCache: Array<string | undefined> = [];
  let activeWord: string | null = null;
  let highlightStart = 0;
  let highlightEnd = 0;
  let isVirtualized = false;
  let lastStart = -1;
  let lastEnd = -1;
  let scrollRaf = 0;

  function clearWordHighlight(): void {
    tbody?.querySelectorAll(".code-word.var-highlight").forEach((el) => {
      el.classList.remove("var-highlight");
    });
    activeWord = null;
  }

  function highlightWord(wordToHighlight: string, forceState?: boolean): void {
    const norm = String(wordToHighlight || "").toUpperCase().trim();
    if (!tbody) return;
    tbody.querySelectorAll(".code-word.var-highlight").forEach((el) => {
      el.classList.remove("var-highlight");
    });
    if (!norm) {
      activeWord = null;
      return;
    }
    if (forceState === undefined && norm === activeWord) {
      activeWord = null;
      return;
    }
    activeWord = norm;
    tbody.querySelectorAll(`.code-word[data-word="${cssEscapeToken(norm)}"]`).forEach((el) => {
      el.classList.add("var-highlight");
    });
  }

  function clearLineHighlights(): void {
    highlightStart = 0;
    highlightEnd = 0;
    tbody?.querySelectorAll(".line-highlighted, .line-highlight-start").forEach((el) => {
      el.classList.remove("line-highlighted", "line-highlight-start");
    });
  }

  function buildLineRow(i: number): HTMLTableRowElement {
    const lineNum = i + 1;
    const tr = doc.createElement("tr");
    tr.id = `${lineIdPrefix}${lineNum}`;
    tr.className =
      !isVirtualized && lineNum > deferredThreshold
        ? "code-line-row code-line-row-deferred"
        : "code-line-row";

    if (highlightStart > 0 && lineNum >= highlightStart && lineNum <= highlightEnd) {
      tr.classList.add("line-highlighted");
      if (lineNum === highlightStart) {
        tr.classList.add("line-highlight-start");
      }
    }

    const tdNum = doc.createElement("td");
    tdNum.className = "code-line-num";
    tdNum.textContent = String(lineNum);
    tdNum.dataset.lineNum = String(lineNum);
    if (enableLineClick) {
      tdNum.title = `Line ${lineNum} (Click to select)`;
    }

    const tdText = doc.createElement("td");
    tdText.className = "code-line-text";

    const codeEl = doc.createElement("code");
    if (formattedCache[i] === undefined) {
      formattedCache[i] = formatCodeLineHtml(lines[i]);
    }
    codeEl.innerHTML = formattedCache[i] as string;
    if (activeWord) {
      codeEl.querySelectorAll(`.code-word[data-word="${cssEscapeToken(activeWord)}"]`).forEach((el) => {
        el.classList.add("var-highlight");
      });
    }
    tdText.appendChild(codeEl);
    tr.appendChild(tdNum);
    tr.appendChild(tdText);
    return tr;
  }

  function buildSpacerRow(heightPx: number): HTMLTableRowElement {
    const tr = doc.createElement("tr");
    tr.className = "code-virtual-spacer";
    tr.setAttribute("aria-hidden", "true");
    const td = doc.createElement("td");
    td.colSpan = 2;
    td.style.height = `${Math.max(0, heightPx)}px`;
    td.style.padding = "0";
    td.style.border = "0";
    tr.appendChild(td);
    return tr;
  }

  function renderVirtualWindow(force: boolean): void {
    if (!isVirtualized || !tbody || !scrollContainer) return;
    const scrollTop = scrollContainer.scrollTop || 0;
    const viewportH = scrollContainer.clientHeight || 600;
    const visibleStart = Math.max(0, Math.floor(scrollTop / rowHeight) - overscan);
    const visibleEnd = Math.min(
      lines.length - 1,
      Math.ceil((scrollTop + viewportH) / rowHeight) + overscan
    );
    if (!force && visibleStart === lastStart && visibleEnd === lastEnd) return;
    lastStart = visibleStart;
    lastEnd = visibleEnd;

    const fragment = doc.createDocumentFragment();
    if (visibleStart > 0) {
      fragment.appendChild(buildSpacerRow(visibleStart * rowHeight));
    }
    for (let i = visibleStart; i <= visibleEnd; i++) {
      fragment.appendChild(buildLineRow(i));
    }
    if (visibleEnd < lines.length - 1) {
      fragment.appendChild(buildSpacerRow((lines.length - 1 - visibleEnd) * rowHeight));
    }
    tbody.replaceChildren(fragment);
  }

  if (scrollContainer) {
    scrollContainer.addEventListener(
      "scroll",
      () => {
        if (!isVirtualized || scrollRaf) return;
        const raf =
          typeof requestAnimationFrame === "function"
            ? requestAnimationFrame
            : (fn: () => void) => window.setTimeout(fn, 16);
        scrollRaf = raf(() => {
          scrollRaf = 0;
          renderVirtualWindow(false);
        });
      },
      { passive: true }
    );
  }

  function highlightLines(
    startLine: number,
    endLine?: number,
    options?: { badgeText?: string; scroll?: boolean }
  ): void {
    if (!tbody) return;
    clearLineHighlights();

    const opts = options || {};
    if (badgeEl && opts.badgeText !== undefined) {
      badgeEl.textContent = opts.badgeText;
    }

    const start = parseInt(String(startLine), 10) || 0;
    const parsedEnd = endLine ? parseInt(String(endLine), 10) : start;
    const effectiveEnd = parsedEnd >= start ? parsedEnd : start;
    if (start <= 0) return;

    highlightStart = start;
    highlightEnd = effectiveEnd;

    if (isVirtualized && scrollContainer) {
      if (opts.scroll !== false) {
        const viewportH = scrollContainer.clientHeight || 600;
        scrollContainer.scrollTop = Math.max(
          0,
          (start - 1) * rowHeight - Math.floor(viewportH / 2)
        );
      }
      renderVirtualWindow(true);
      return;
    }

    for (let l = start; l <= effectiveEnd; l++) {
      const row = doc.getElementById(`${lineIdPrefix}${l}`);
      if (row) {
        row.classList.add("line-highlighted");
        if (l === start) row.classList.add("line-highlight-start");
      }
    }

    if (opts.scroll !== false) {
      const firstRow = doc.getElementById(`${lineIdPrefix}${start}`);
      if (firstRow && typeof firstRow.scrollIntoView === "function") {
        firstRow.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }
  }

  function focusLine(lineNum: number, badgeText?: string): void {
    const ln = parseInt(String(lineNum), 10) || 0;
    if (ln <= 0) return;
    const resolvedBadge = badgeText !== undefined ? badgeText : `[LINE] ${ln}`;
    highlightLines(ln, ln, { badgeText: badgeEl ? resolvedBadge : undefined });
  }

  function findText(query: string): number {
    const q = String(query || "").toUpperCase();
    if (!q || !lines.length) return 0;
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].toUpperCase().includes(q)) return i + 1;
    }
    return 0;
  }

  function jumpOrSearch(rawQuery: string, options?: { highlightMatch?: boolean }): number {
    const val = String(rawQuery || "").trim();
    if (!val) return 0;
    const opts = options || {};
    if (/^\d+$/.test(val)) {
      const lineNum = parseInt(val, 10);
      if (lineNum >= 1 && lineNum <= lines.length) {
        focusLine(lineNum);
        return lineNum;
      }
      return 0;
    }
    const foundLine = findText(val);
    if (foundLine > 0) {
      focusLine(foundLine);
      if (opts.highlightMatch) highlightWord(val, true);
    }
    return foundLine;
  }

  function setSource(sourceText: string): void {
    lines = sourceText ? String(sourceText).split(/\r?\n/) : [];
    formattedCache = new Array(lines.length);
    activeWord = null;
    highlightStart = 0;
    highlightEnd = 0;
    lastStart = -1;
    lastEnd = -1;
    isVirtualized = Boolean(scrollContainer && lines.length > virtualThreshold);
    if (!tbody) return;

    if (lines.length === 0) {
      if (emptyState) emptyState.style.display = "block";
      if (table) table.style.display = "none";
      if (lineCountEl) lineCountEl.textContent = "0 lines";
      tbody.replaceChildren();
      return;
    }

    if (emptyState) emptyState.style.display = "none";
    if (table) table.style.display = "table";
    if (lineCountEl) lineCountEl.textContent = `${lines.length} lines`;

    if (isVirtualized && scrollContainer) {
      scrollContainer.scrollTop = 0;
      renderVirtualWindow(true);
      return;
    }

    const fragment = doc.createDocumentFragment();
    for (let i = 0; i < lines.length; i++) {
      fragment.appendChild(buildLineRow(i));
    }
    tbody.replaceChildren(fragment);
  }

  if (tbody) {
    tbody.addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      const wordEl = target?.closest?.(".code-word") as HTMLElement | null;
      if (wordEl?.dataset.word) {
        const w = wordEl.dataset.word;
        if (w.length >= 2 || /^[A-Z0-9]/.test(w)) {
          if (cfg.onWordClick) cfg.onWordClick(w, wordEl, e);
          else highlightWord(w);
          return;
        }
      }
      const tdNum = target?.closest?.(".code-line-num") as HTMLElement | null;
      if (tdNum && enableLineClick) {
        const ln = parseInt(tdNum.dataset.lineNum || "0", 10);
        if (ln > 0) {
          if (cfg.onLineClick) cfg.onLineClick(ln, tdNum, e);
          else focusLine(ln);
        }
      }
    });
  }

  return {
    setSource,
    highlightLines,
    focusLine,
    clearLineHighlights,
    highlightWord,
    clearWordHighlight,
    jumpOrSearch,
    getLineCount: () => lines.length,
  };
}
