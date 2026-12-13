import { beforeEach, describe, expect, it } from "vitest";
import { bootstrapPortal } from "../main";

function setupPortalDom(manifestObj: unknown): void {
  document.body.innerHTML = `
    <div id="viewer-container">
      <aside class="portal-sidebar" id="portal-sidebar">
        <span id="sidebar-title">PROGRAMS</span>
        <button id="btn-scope-programs" class="segmented-btn active"></button>
        <button id="btn-scope-jobs" class="segmented-btn"></button>
        <input id="prog-search" type="search" />
        <button id="search-clear" style="display:none;"></button>
        <button id="filter-all" class="filter-chip active"></button>
        <button id="filter-success" class="filter-chip"></button>
        <button id="filter-failed" class="filter-chip"></button>
        <span id="prog-count-label"></span>
        <div id="program-list"></div>
      </aside>
      <div id="sidebar-splitter"></div>
      <section class="portal-content">
        <div class="content-toolbar">
          <button id="btn-toggle-sidebar"><span id="btn-toggle-sidebar-label">Programs</span></button>
          <button id="btn-nav-back" disabled></button>
          <button id="btn-nav-forward" disabled></button>
          <button id="tab-graph" class="tab-btn"></button>
          <button id="tab-source" class="tab-btn"></button>
          <button id="tab-dict" class="tab-btn"></button>
          <a id="open-tab-btn" href="#">Open</a>
        </div>
        <div id="program-connections-bar" style="display:none;"></div>
        <div id="single-pane-view">
          <div id="blank-state-container" style="display:flex;"></div>
          <iframe id="content-frame" src="about:blank" style="display:none;"></iframe>
          <div id="native-graph-view" style="display:none;"></div>
          <div id="native-dict-view" style="display:none;"></div>
          <div id="native-jcl-view" style="display:none;"></div>
          <div id="source-container" style="display:none;">
            <code id="sourceProgTitle"></code>
            <input id="portal-source-search" type="text" />
            <div class="source-table-wrap"><table><tbody id="portal-source-tbody"></tbody></table></div>
          </div>
          <div id="message-container" style="display:none;">
            <h3 id="message-title"></h3>
            <p id="message-text"></p>
            <div id="message-trace" style="display:none;"></div>
          </div>
        </div>
      </section>
    </div>
    <script id="cobolscope-manifest" type="application/json">${JSON.stringify(manifestObj)}</script>
  `;
}

describe("Portal bootstrap (main.ts)", () => {
  beforeEach(() => {
    window.location.hash = "";
  });

  it("auto-opens a single-program portal with sidebar collapsed and falls back to #content-frame without unit_data", () => {
    setupPortalDom({
      programs: [
        {
          program_id: "SOLO",
          status: "SUCCESS",
          artifacts: { call_graph: "SOLO_graph.html", source: "SOLO.txt" },
        },
      ],
      jobs: [],
    });

    bootstrapPortal();

    const sidebar = document.getElementById("portal-sidebar");
    const blankState = document.getElementById("blank-state-container") as HTMLElement;
    const frame = document.getElementById("content-frame") as HTMLIFrameElement;

    expect(sidebar?.classList.contains("collapsed")).toBe(true);
    expect(blankState.style.display).toBe("none");
    expect(frame.style.display).toBe("block");
    expect(frame.getAttribute("src")).toBe("SOLO_graph.html");
  });

  it("starts in blank state when multiple programs exist and no hash is set", () => {
    setupPortalDom({
      programs: [
        { program_id: "PGMA", status: "SUCCESS", artifacts: { call_graph: "PGMA_graph.html" } },
        { program_id: "PGMB", status: "SUCCESS", artifacts: { call_graph: "PGMB_graph.html" } },
      ],
      jobs: [],
    });

    bootstrapPortal();

    const blankState = document.getElementById("blank-state-container") as HTMLElement;
    expect(blankState.style.display).toBe("flex");
  });
});
