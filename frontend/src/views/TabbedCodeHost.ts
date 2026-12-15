import { resolveCobolLinkAt, type CobolLink } from "../editor/cobolLinks";
import type { ParagraphLocation } from "../types/portal";
import { createCodeViewer, type CodeViewer, type CodeViewerConfig } from "./CodeViewer";

export interface TabbedCodeHostOptions
  extends Omit<CodeViewerConfig, "resolveLink" | "onFollowLink"> {
  tabsEl: HTMLElement | null;
  hideTabsWhenSingle?: boolean;
  getProgramIds?: () => Set<string>;
  onSelectProgram?: (progId: string) => void;
}

export interface TabbedCodeHost {
  viewer: CodeViewer;
  setSources: (opts: {
    mainLabel: string;
    mainSource: string;
    copybooks?: Record<string, string>;
    paragraphLocations?: Record<string, ParagraphLocation>;
  }) => void;
  switchTab: (
    tabKey: string,
    opts?: {
      startLine?: number;
      endLine?: number;
      badgeText?: string;
      highlightField?: string;
    }
  ) => void;
  getActiveTab: () => string;
  hasTabSource: (tabKey: string) => boolean;
}

export function createTabbedCodeHost(options: TabbedCodeHostOptions): TabbedCodeHost {
  let mainLabel = "PROGRAM.cbl";
  let mainSource = "";
  let mainLines: string[] = [];
  let copybooks: Record<string, string> = {};
  let paragraphLocations: Record<string, ParagraphLocation> = {};
  let openTabs: string[] = [];
  let activeTab = "__MAIN__";

  function getActiveSource(): string {
    return activeTab === "__MAIN__" ? mainSource : copybooks[activeTab] || "";
  }

  function renderTabs(): void {
    const tabsEl = options.tabsEl;
    if (!tabsEl) return;
    if (options.hideTabsWhenSingle) {
      tabsEl.hidden = openTabs.length === 0;
    } else {
      tabsEl.hidden = false;
    }

    const frag = document.createDocumentFragment();
    const mainBtn = document.createElement("button");
    mainBtn.type = "button";
    mainBtn.className = `ndict-code-tab${activeTab === "__MAIN__" ? " active" : ""}`;
    mainBtn.textContent = mainLabel;
    mainBtn.onclick = () => switchTab("__MAIN__");
    frag.appendChild(mainBtn);

    openTabs.forEach((cpyName) => {
      const tabWrap = document.createElement("div");
      tabWrap.className = `ndict-code-tab${activeTab === cpyName ? " active" : ""}`;

      const lbl = document.createElement("button");
      lbl.type = "button";
      lbl.className = "ndict-code-tab-lbl";
      lbl.textContent = cpyName;
      lbl.onclick = () => switchTab(cpyName);
      tabWrap.appendChild(lbl);

      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "ndict-code-tab-close";
      closeBtn.title = `Close ${cpyName}`;
      closeBtn.textContent = "×";
      closeBtn.onclick = (e) => {
        e.stopPropagation();
        openTabs = openTabs.filter((n) => n !== cpyName);
        if (activeTab === cpyName) {
          switchTab("__MAIN__");
        } else {
          renderTabs();
        }
      };
      tabWrap.appendChild(closeBtn);
      frag.appendChild(tabWrap);
    });

    tabsEl.replaceChildren(frag);
  }

  function followLink(link: CobolLink): void {
    if (link.kind === "copybook") {
      switchTab(link.targetKey, {
        startLine: 1,
        badgeText: `[COPYBOOK] ${link.targetKey}`,
      });
      return;
    }
    if (link.kind === "program") {
      options.onSelectProgram?.(link.targetId);
      return;
    }
    if (link.kind === "paragraph") {
      const loc = paragraphLocations[link.targetName];
      if (loc) {
        const tab = loc.source_file || "__MAIN__";
        if (tab !== "__MAIN__" && !Object.hasOwn(copybooks, tab)) return;
        switchTab(tab);
      }
      viewer.focusLine(link.line, `[PARA] ${link.targetName}`);
      viewer.highlightWord(link.targetName, true);
    }
  }

  const viewer = createCodeViewer({
    ...options,
    resolveLink: (lineText, colOffset) =>
      resolveCobolLinkAt(lineText, colOffset, {
        copybooks,
        programIds: options.getProgramIds?.(),
        paragraphLocations,
        sourceLines: activeTab === "__MAIN__" ? mainLines : getActiveSource().split(/\r?\n/),
      }),
    onFollowLink: (link) => followLink(link),
  });

  function switchTab(
    tabKey: string,
    opts?: {
      startLine?: number;
      endLine?: number;
      badgeText?: string;
      highlightField?: string;
    }
  ): void {
    const nextSource = tabKey === "__MAIN__" ? mainSource : copybooks[tabKey] || "";
    const tabChanged = activeTab !== tabKey;
    activeTab = tabKey;

    if (tabKey !== "__MAIN__" && !openTabs.includes(tabKey)) {
      openTabs.push(tabKey);
    }
    renderTabs();

    if (tabChanged || viewer.getLineCount() === 0) {
      viewer.setSource(nextSource);
    }

    if (opts?.startLine && opts.startLine > 0) {
      viewer.highlightLines(opts.startLine, opts.endLine || opts.startLine, {
        badgeText:
          opts.badgeText || (tabKey === "__MAIN__" ? `L${opts.startLine}` : `${tabKey}:${opts.startLine}`),
      });
    } else if (options.badgeEl && opts?.badgeText) {
      options.badgeEl.textContent = opts.badgeText;
    } else if (options.badgeEl && tabChanged) {
      options.badgeEl.textContent = tabKey === "__MAIN__" ? mainLabel : tabKey;
    }

    if (opts?.highlightField) {
      viewer.highlightWord(opts.highlightField, true);
    }
  }

  function setSources(opts: {
    mainLabel: string;
    mainSource: string;
    copybooks?: Record<string, string>;
    paragraphLocations?: Record<string, ParagraphLocation>;
  }): void {
    mainLabel = opts.mainLabel || "PROGRAM.cbl";
    mainSource = opts.mainSource || "";
    mainLines = mainSource ? mainSource.split(/\r?\n/) : [];
    copybooks = opts.copybooks || {};
    paragraphLocations = opts.paragraphLocations || {};
    openTabs = [];
    activeTab = "__MAIN__";
    renderTabs();
    viewer.setSource(mainSource);
  }

  return {
    viewer,
    setSources,
    switchTab,
    getActiveTab: () => activeTab,
    hasTabSource: (tabKey) => (tabKey === "__MAIN__" ? Boolean(mainSource) : Object.hasOwn(copybooks, tabKey)),
  };
}
