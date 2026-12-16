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
        </div>
        <div id="program-connections-bar" style="display:none;"></div>
        <div id="single-pane-view">
          <div id="blank-state-container" style="display:flex;"></div>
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

  it("auto-opens a single-program portal with sidebar collapsed and shows native error card when unit_data is absent", () => {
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
    const msgContainer = document.getElementById("message-container") as HTMLElement;

    expect(sidebar?.classList.contains("collapsed")).toBe(true);
    expect(blankState.style.display).toBe("none");
    expect(msgContainer.style.display).toBe("flex");
  });

  it("opens JCL-only portals cleanly without showing No Programs Found", () => {
    setupPortalDom({
      programs: [],
      jobs: [{ job_name: "NIGHTLY", artifacts: {} }],
    });
    bootstrapPortal();
    expect(document.getElementById("btn-scope-jobs")?.classList.contains("active")).toBe(true);
    expect(document.getElementById("message-title")?.textContent).not.toBe("No Programs Found");

    window.location.hash = "";
    setupPortalDom({
      programs: [],
      jobs: [
        { job_name: "JOB1", artifacts: {} },
        { job_name: "JOB2", artifacts: {} },
      ],
    });
    bootstrapPortal();
    expect(document.getElementById("btn-scope-jobs")?.classList.contains("active")).toBe(true);
    expect((document.getElementById("blank-state-container") as HTMLElement).style.display).toBe("flex");
    expect((document.getElementById("message-container") as HTMLElement).style.display).toBe("none");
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

it("opens an offline native dictionary without a batch manifest or browser parser", () => {
  document.body.innerHTML = '<main id="native-dict-view"></main><script type="application/json" id="cobolscope-dictionary"></script>';
  document.getElementById("cobolscope-dictionary")!.textContent = JSON.stringify({
    program_id: "REC",
    source: "       01 CODE PIC X.",
    ws_bytes: 1,
    fields: [
      { name: "CODE", section: "WORKING-STORAGE", logical_type: "Alphanumeric", byte_length: 1 },
      { name: "ALIAS", section: "WORKING-STORAGE", logical_type: "Alphanumeric", is_redefines_root: true, byte_length: 1 },
    ],
  });
  bootstrapPortal();
  expect(document.title).toContain("REC");
  expect(document.getElementById("ndict-stats")?.textContent).toContain("1 WS bytes");
  expect(document.querySelectorAll("#ndict-tbody tr")).toHaveLength(2);
  expect(document.querySelectorAll("#ndict-section option")).toHaveLength(2);
  expect(document.querySelectorAll("#ndict-type option")).toHaveLength(2);
});
