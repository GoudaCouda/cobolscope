import { defaultKeymap } from "@codemirror/commands";
import { foldGutter } from "@codemirror/language";
import { openSearchPanel, search, searchKeymap } from "@codemirror/search";
import { Compartment, EditorState, RangeSetBuilder, StateEffect, StateField } from "@codemirror/state";
import { Decoration, type DecorationSet, EditorView, ViewPlugin, type ViewUpdate, keymap, lineNumbers } from "@codemirror/view";
import { createCobolLanguageExtension } from "../editor/cobolLanguage";
import { type CobolLink } from "../editor/cobolLinks";
import { escapeHtml } from "../utils/html";

export { escapeHtml };

/**
 * Legacy helper kept for backward compatibility on window.CobolScopeCodeViewer
 * and standalone non-portal artifacts.
 */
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
  container?: HTMLElement | null;
  tbody?: HTMLElement | null;
  table?: HTMLElement | null;
  emptyState?: HTMLElement | null;
  lineCountEl?: HTMLElement | null;
  badgeEl?: HTMLElement | null;
  lineIdPrefix?: string;
  enableLineClick?: boolean;
  scrollContainer?: HTMLElement | null;
  document?: Document;
  editable?: boolean;
  onLineClick?: (lineNum: number, el: HTMLElement, ev: MouseEvent) => void;
  onWordClick?: (word: string, el: HTMLElement, ev: MouseEvent) => void;
  onChange?: (sourceText: string) => void;
  resolveLink?: (lineText: string, colOffset: number, lineNum: number) => CobolLink | null;
  onFollowLink?: (link: CobolLink, ev: MouseEvent) => void;
}

export interface CodeViewer {
  setSource: (sourceText: string) => void;
  getSource: () => string;
  setEditable: (editable: boolean) => void;
  openSearch: () => void;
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
  destroy: () => void;
}

interface HighlightLineRange {
  start: number;
  end: number;
  lineIdPrefix: string;
}

const setHighlightLinesEffect = StateEffect.define<HighlightLineRange | null>();
const setActiveWordEffect = StateEffect.define<string | null>();
const setHoverLinkEffect = StateEffect.define<{ from: number; to: number; title: string } | null>();

const highlightLinesField = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(decos, tr) {
    if (tr.docChanged) {
      decos = Decoration.none;
    }
    for (const eff of tr.effects) {
      if (eff.is(setHighlightLinesEffect)) {
        if (!eff.value || eff.value.start <= 0) {
          return Decoration.none;
        }
        const { start, end, lineIdPrefix } = eff.value;
        const maxLine = tr.state.doc.lines;
        const clampedStart = Math.max(1, Math.min(maxLine, start));
        const clampedEnd = Math.max(clampedStart, Math.min(maxLine, end));
        const builder = new RangeSetBuilder<Decoration>();
        for (let ln = clampedStart; ln <= clampedEnd; ln++) {
          const line = tr.state.doc.line(ln);
          const attrs: Record<string, string> = {
            class: ln === clampedStart ? "line-highlighted line-highlight-start" : "line-highlighted",
            "data-line-num": String(ln),
          };
          if (lineIdPrefix) {
            attrs.id = `${lineIdPrefix}${ln}`;
          }
          builder.add(line.from, line.from, Decoration.line({ attributes: attrs }));
        }
        return builder.finish();
      }
    }
    return decos;
  },
  provide: (f) => EditorView.decorations.from(f),
});

const activeWordField = StateField.define<string | null>({
  create: () => null,
  update(val, tr) {
    if (tr.docChanged) val = null;
    for (const eff of tr.effects) {
      if (eff.is(setActiveWordEffect)) {
        return eff.value;
      }
    }
    return val;
  },
});

const wordHighlightPlugin = ViewPlugin.fromClass(
  class {
    decorations: DecorationSet;
    constructor(view: EditorView) {
      this.decorations = this.buildDecorations(view);
    }
    update(update: ViewUpdate) {
      if (
        update.docChanged ||
        update.viewportChanged ||
        update.startState.field(activeWordField) !== update.state.field(activeWordField)
      ) {
        this.decorations = this.buildDecorations(update.view);
      }
    }
    buildDecorations(view: EditorView): DecorationSet {
      const word = view.state.field(activeWordField);
      if (!word) return Decoration.none;
      const escaped = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const re = new RegExp(`(?<![A-Za-z0-9_-])${escaped}(?![A-Za-z0-9_-])`, "gi");
      const builder = new RangeSetBuilder<Decoration>();
      const mark = Decoration.mark({ class: "var-highlight" });

      for (const { from, to } of view.visibleRanges) {
        const slice = view.state.doc.sliceString(from, to);
        re.lastIndex = 0;
        let m: RegExpExecArray | null;
        while ((m = re.exec(slice)) !== null) {
          builder.add(from + m.index, from + m.index + m[0].length, mark);
          if (m[0].length === 0) break;
        }
      }
      return builder.finish();
    }
  },
  {
    decorations: (v) => v.decorations,
  }
);

const hoverLinkField = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(decos, tr) {
    if (tr.docChanged) decos = Decoration.none;
    for (const eff of tr.effects) {
      if (eff.is(setHoverLinkEffect)) {
        if (!eff.value) return Decoration.none;
        const { from, to, title } = eff.value;
        if (from < 0 || to <= from || to > tr.state.doc.length) return Decoration.none;
        const builder = new RangeSetBuilder<Decoration>();
        builder.add(
          from,
          to,
          Decoration.mark({
            class: "cm-cobol-link",
            attributes: { title },
          })
        );
        return builder.finish();
      }
    }
    return decos;
  },
  provide: (f) => EditorView.decorations.from(f),
});

const cobolViewerTheme = EditorView.theme({
  "&": {
    height: "100%",
    fontSize: "12.5px",
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
    backgroundColor: "#ffffff",
    color: "#1e293b",
  },
  ".cm-scroller": {
    overflow: "auto",
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
    lineHeight: "20px",
  },
  ".cm-content": {
    padding: "6px 0",
    caretColor: "#0056b3",
  },
  ".cm-gutters": {
    backgroundColor: "#f8fafc",
    color: "#94a3b8",
    borderRight: "1px solid #e2e8f0",
    userSelect: "none",
  },
  ".cm-lineNumbers .cm-gutterElement": {
    padding: "0 8px 0 10px",
    minWidth: "46px",
    fontSize: "11px",
  },
  ".cm-foldGutter .cm-gutterElement": {
    padding: "0 4px",
    cursor: "pointer",
    color: "#64748b",
  },
  ".cm-line": {
    padding: "0 12px 0 8px",
  },
  ".cm-line.line-highlighted": {
    backgroundColor: "#e8f2ff",
  },
  ".cm-line.line-highlight-start": {
    boxShadow: "inset 3px 0 0 #0056b3",
  },
  ".var-highlight": {
    backgroundColor: "#fde68a",
    borderRadius: "2px",
    outline: "1px solid #f59e0b",
  },
  ".cm-cobol-link": {
    color: "#0056b3",
    textDecoration: "underline",
    cursor: "pointer",
  },
  ".cm-panels": {
    backgroundColor: "#f8fafc",
    color: "#1e293b",
    borderBottom: "1px solid #cbd5e1",
  },
  ".cm-searchMatch": {
    backgroundColor: "#fef08a",
  },
  ".cm-searchMatch.cm-searchMatch-selected": {
    backgroundColor: "#fb923c",
    color: "#ffffff",
  },
});

function extractWordAtOffset(lineText: string, col: number): string {
  if (!lineText) return "";
  if (
    (lineText.length >= 7 && (lineText[6] === "*" || lineText[6] === "/") && /^[\dA-Za-z ]{6}$/.test(lineText.slice(0, 6))) ||
    /^\s*\*>/i.test(lineText)
  ) {
    return "";
  }
  const isWordChar = (c: string) => /[A-Za-z0-9_-]/.test(c);
  let start = Math.max(0, Math.min(col, lineText.length - 1));
  if (!isWordChar(lineText[start])) {
    if (start > 0 && isWordChar(lineText[start - 1])) {
      start -= 1;
    } else {
      return "";
    }
  }
  let end = start + 1;
  while (start > 0 && isWordChar(lineText[start - 1])) start--;
  while (end < lineText.length && isWordChar(lineText[end])) end++;
  const token = lineText.slice(start, end).toUpperCase();
  return token.length >= 2 || /^[A-Z0-9]/.test(token) ? token : "";
}

export function createCodeViewer(cfg: CodeViewerConfig): CodeViewer {
  const tbody = cfg.tbody || null;
  const table = cfg.table || (tbody?.closest?.("table") as HTMLElement | null) || null;
  const emptyState = cfg.emptyState || null;
  const lineCountEl = cfg.lineCountEl || null;
  const badgeEl = cfg.badgeEl || null;
  const lineIdPrefix = cfg.lineIdPrefix || "code-line-";
  const enableLineClick = cfg.enableLineClick !== false;
  const doc = cfg.document || (cfg.container?.ownerDocument || tbody?.ownerDocument) || document;
  const hostEl =
    cfg.container ||
    cfg.scrollContainer ||
    (tbody && typeof tbody.closest === "function"
      ? (tbody.closest(".source-table-wrap, .code-body-wrap, .dict-code-body") as HTMLElement | null)
      : null) ||
    tbody?.parentElement ||
    null;

  if (table) {
    table.style.display = "none";
  }

  let cmMount: HTMLDivElement | null = null;
  if (hostEl) {
    cmMount = doc.createElement("div");
    cmMount.className = "cm-viewer-mount";
    cmMount.style.height = "100%";
    cmMount.style.width = "100%";
    hostEl.appendChild(cmMount);
  }

  const readOnlyCompartment = new Compartment();
  let isEditable = Boolean(cfg.editable);
  let activeWord: string | null = null;
  let lastHoverRange: { from: number; to: number } | null = null;

  function clearHoverLink(): void {
    if (lastHoverRange && view) {
      lastHoverRange = null;
      view.dispatch({ effects: setHoverLinkEffect.of(null) });
    }
  }

  function resolvePosAtEvent(ev: MouseEvent): number | null {
    if (!view || (ev.clientX === 0 && ev.clientY === 0)) return null;
    try {
      return view.posAtCoords({ x: ev.clientX, y: ev.clientY });
    } catch {
      return null;
    }
  }

  const domHandlers = EditorView.domEventHandlers({
    mousemove(ev, viewInstance) {
      if (!cfg.resolveLink || !(ev.ctrlKey || ev.metaKey)) {
        if (lastHoverRange) clearHoverLink();
        return false;
      }
      const pos = resolvePosAtEvent(ev);
      if (pos === null) {
        clearHoverLink();
        return false;
      }
      const line = viewInstance.state.doc.lineAt(pos);
      const link = cfg.resolveLink(line.text, pos - line.from, line.number);
      if (!link) {
        clearHoverLink();
        return false;
      }
      const from = line.from + link.fromCol;
      const to = line.from + link.toCol;
      if (!lastHoverRange || lastHoverRange.from !== from || lastHoverRange.to !== to) {
        lastHoverRange = { from, to };
        viewInstance.dispatch({
          effects: setHoverLinkEffect.of({ from, to, title: `Ctrl+Click: ${link.label}` }),
        });
      }
      return false;
    },
    mouseleave() {
      clearHoverLink();
      return false;
    },
    click(ev, viewInstance) {
      const pos = resolvePosAtEvent(ev);
      if (pos === null) return false;
      const line = viewInstance.state.doc.lineAt(pos);
      const col = pos - line.from;

      if ((ev.ctrlKey || ev.metaKey) && cfg.resolveLink) {
        const link = cfg.resolveLink(line.text, col, line.number);
        if (link) {
          ev.preventDefault();
          cfg.onFollowLink?.(link, ev);
          return true;
        }
      }

      if (!ev.ctrlKey && !ev.metaKey && viewInstance.state.selection.main.empty) {
        const word = extractWordAtOffset(line.text, col);
        if (word) {
          const targetEl = (ev.target as HTMLElement | null) || viewInstance.contentDOM;
          if (cfg.onWordClick) cfg.onWordClick(word, targetEl, ev);
          else highlightWord(word);
        }
      }
      return false;
    },
  });

  const view: EditorView | null = cmMount
    ? new EditorView({
        parent: cmMount,
        state: EditorState.create({
          doc: "",
          extensions: [
            lineNumbers({
              domEventHandlers: {
                click(viewInstance, lineBlock, ev) {
                  if (!enableLineClick) return false;
                  const ln = viewInstance.state.doc.lineAt(lineBlock.from).number;
                  const targetEl = (ev.target as HTMLElement | null) || cmMount!;
                  const mouseEv = ev as MouseEvent;
                  if (cfg.onLineClick) cfg.onLineClick(ln, targetEl, mouseEv);
                  else focusLine(ln);
                  return true;
                },
              },
            }),
            foldGutter(),
            createCobolLanguageExtension(),
            readOnlyCompartment.of([
              EditorState.readOnly.of(!isEditable),
              EditorView.editable.of(isEditable),
            ]),
            search({ top: true }),
            keymap.of([...searchKeymap, ...defaultKeymap]),
            highlightLinesField,
            activeWordField,
            wordHighlightPlugin,
            hoverLinkField,
            domHandlers,
            cobolViewerTheme,
            EditorView.updateListener.of((update) => {
              if (update.docChanged && cfg.onChange) {
                cfg.onChange(update.state.doc.toString());
              }
            }),
          ],
        }),
      })
    : null;

  const onWindowKeyUp = (e: KeyboardEvent) => {
    if (e.key === "Control" || e.key === "Meta") {
      clearHoverLink();
    }
  };
  if (typeof window !== "undefined") {
    window.addEventListener("keyup", onWindowKeyUp);
  }

  function clearWordHighlight(): void {
    activeWord = null;
    view?.dispatch({ effects: setActiveWordEffect.of(null) });
  }

  function highlightWord(wordToHighlight: string, forceState?: boolean): void {
    const norm = String(wordToHighlight || "").toUpperCase().trim();
    if (!view) return;
    if (!norm) {
      clearWordHighlight();
      return;
    }
    if (forceState === undefined && norm === activeWord) {
      clearWordHighlight();
      return;
    }
    activeWord = norm;
    view.dispatch({ effects: setActiveWordEffect.of(norm) });
  }

  function clearLineHighlights(): void {
    view?.dispatch({ effects: setHighlightLinesEffect.of(null) });
  }

  function highlightLines(
    startLine: number,
    endLine?: number,
    options?: { badgeText?: string; scroll?: boolean }
  ): void {
    if (!view) return;
    const opts = options || {};
    if (badgeEl && opts.badgeText !== undefined) {
      badgeEl.textContent = opts.badgeText;
    }
    const maxLines = view.state.doc.lines;
    const parsedStart = parseInt(String(startLine), 10) || 0;
    if (parsedStart <= 0 || maxLines === 0) {
      clearLineHighlights();
      return;
    }
    const start = Math.max(1, Math.min(maxLines, parsedStart));
    const parsedEnd = endLine ? parseInt(String(endLine), 10) : start;
    const end = Math.max(start, Math.min(maxLines, parsedEnd >= start ? parsedEnd : start));

    const effects: StateEffect<unknown>[] = [
      setHighlightLinesEffect.of({ start, end, lineIdPrefix }),
    ];
    if (opts.scroll !== false) {
      const targetPos = view.state.doc.line(start).from;
      effects.push(EditorView.scrollIntoView(targetPos, { y: "center" }));
    }
    view.dispatch({ effects });
  }

  function focusLine(lineNum: number, badgeText?: string): void {
    const ln = parseInt(String(lineNum), 10) || 0;
    if (ln <= 0) return;
    const resolvedBadge = badgeText !== undefined ? badgeText : `[LINE] ${ln}`;
    highlightLines(ln, ln, { badgeText: badgeEl ? resolvedBadge : undefined });
  }

  function findText(query: string): number {
    if (!view) return 0;
    const q = String(query || "").toUpperCase();
    if (!q) return 0;
    const docObj = view.state.doc;
    for (let i = 1; i <= docObj.lines; i++) {
      if (docObj.line(i).text.toUpperCase().includes(q)) return i;
    }
    return 0;
  }

  function jumpOrSearch(rawQuery: string, options?: { highlightMatch?: boolean }): number {
    if (!view) return 0;
    const val = String(rawQuery || "").trim();
    if (!val) return 0;
    const opts = options || {};
    if (/^\d+$/.test(val)) {
      const lineNum = parseInt(val, 10);
      if (lineNum >= 1 && lineNum <= view.state.doc.lines) {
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
    const text = sourceText ? String(sourceText) : "";
    activeWord = null;
    lastHoverRange = null;
    const lineCount = text ? text.split(/\r?\n/).length : 0;

    if (emptyState) {
      emptyState.style.display = text.length === 0 ? "block" : "none";
    }
    if (cmMount) {
      cmMount.style.display = text.length === 0 && emptyState ? "none" : "block";
    }
    if (lineCountEl) {
      lineCountEl.textContent = `${lineCount} lines`;
    }

    if (!view) return;
    view.dispatch({
      changes: { from: 0, to: view.state.doc.length, insert: text },
      effects: [
        setHighlightLinesEffect.of(null),
        setActiveWordEffect.of(null),
        setHoverLinkEffect.of(null),
      ],
    });
  }

  function setEditable(editable: boolean): void {
    isEditable = Boolean(editable);
    view?.dispatch({
      effects: readOnlyCompartment.reconfigure([
        EditorState.readOnly.of(!isEditable),
        EditorView.editable.of(isEditable),
      ]),
    });
  }

  return {
    setSource,
    getSource: () => (view ? view.state.doc.toString() : ""),
    setEditable,
    openSearch: () => {
      if (view) openSearchPanel(view);
    },
    highlightLines,
    focusLine,
    clearLineHighlights,
    highlightWord,
    clearWordHighlight,
    jumpOrSearch,
    getLineCount: () => {
      if (!view) return 0;
      const text = view.state.doc.toString();
      return text.length === 0 ? 0 : view.state.doc.lines;
    },
    destroy: () => {
      if (typeof window !== "undefined") {
        window.removeEventListener("keyup", onWindowKeyUp);
      }
      view?.destroy();
      cmMount?.remove();
    },
  };
}
