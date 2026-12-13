import { beforeEach, describe, expect, it, vi } from "vitest";
import { createConnectionsBar } from "../views/ConnectionsBar";
import { createDataDictionaryView } from "../views/DataDictionaryView";
import type { DataDictionaryPayload, JobEntry, ProgramEntry } from "../types/portal";

describe("DataDictionaryView", () => {
  beforeEach(() => {
    document.body.innerHTML = `<div id="native-dict-view"></div>`;
  });

  it("mounts summary, windows >250 rows, filters, opens inline CodeViewer, and jumps on Ctrl+Click", () => {
    const onJumpToRoutine = vi.fn();
    const view = createDataDictionaryView({ onJumpToRoutine });
    const container = document.getElementById("native-dict-view") as HTMLElement;

    const rows = Array.from({ length: 300 }, (_, i) => ({
      level: i === 0 ? 1 : 5,
      name: i === 0 ? "WS-ROOT" : `WS-FIELD-${i}`,
      qualified_name: i === 0 ? "WS-ROOT" : `WS-ROOT.WS-FIELD-${i}`,
      section: i % 2 === 0 ? "WORKING-STORAGE" : "LINKAGE",
      logical_type: "Alphanumeric",
      pic: "X(10)",
      usage: "DISPLAY",
      start_pos: 1,
      end_pos: 10,
      byte_length: 10,
      depth: i === 0 ? 0 : 1,
      has_children: i === 0,
      start_line: i + 1,
      end_line: i + 1,
      references: i === 1 ? ["MAIN-SEC > 1000-INIT"] : [],
      tree_guides: i === 0 ? [] : ["elbow"],
      conditions_88: i === 1 ? [{ name: "VALID-FIELD", values: ["'Y'"] }] : [],
    }));

    const payload: DataDictionaryPayload = {
      program_id: "PGMA",
      summary: { total_fields: 300, ws_bytes: 1500, total_redefines: 1, total_88s: 2 },
      dictionary_rows: rows,
      available_sections: ["WORKING-STORAGE", "LINKAGE"],
      available_types: ["Alphanumeric"],
      paragraph_locations: { "1000-INIT": { start_line: 20, end_line: 25 } },
      xlsx_base64: "UEsDBAo=",
      root_copybooks: { "WS-ROOT": "       01 WS-ROOT.\n          05 WS-FIELD-1 PIC X(10)." },
    };

    const source = Array.from({ length: 30 }, (_, i) => `000${i + 1}0     MOVE A TO B.`).join("\n");
    view.mount(container, payload, source);

    expect(document.getElementById("ndict-stats")?.textContent).toContain("300 fields");
    expect(document.querySelectorAll(".tree-guide-col.elbow").length).toBeGreaterThan(0);
    expect(document.querySelector(".ndict-cond88-block")?.textContent).toContain("88 VALID-FIELD");
    expect(document.querySelectorAll(".ndict-zone-gap").length).toBeGreaterThan(0);
    expect((document.getElementById("ndict-export-xlsx") as HTMLButtonElement).hidden).toBe(false);
    expect((document.getElementById("ndict-export-cpy") as HTMLButtonElement).hidden).toBe(false);
    expect((document.getElementById("ndict-export-csv") as HTMLButtonElement).hidden).toBe(false);
    // 250 rows + 1 "Show more" row
    expect(document.querySelectorAll("#ndict-tbody tr").length).toBe(251);

    // Filter by section
    const secSelect = document.getElementById("ndict-section") as HTMLSelectElement;
    secSelect.value = "LINKAGE";
    secSelect.dispatchEvent(new Event("change"));
    expect(document.querySelectorAll("#ndict-tbody tr").length).toBe(150);

    // Reset filter and click a Where-Used breadcrumb with Ctrl+Click
    secSelect.value = "ALL";
    secSelect.dispatchEvent(new Event("change"));

    const refBtn = document.querySelector(".ndict-ref-btn") as HTMLButtonElement;
    expect(refBtn).not.toBeNull();
    refBtn.dispatchEvent(new MouseEvent("click", { bubbles: true, ctrlKey: true }));
    expect(onJumpToRoutine).toHaveBeenCalledWith("1000-INIT", "MAIN-SEC");

    // Normal click on a row opens the inline CodeViewer
    const firstRow = document.querySelector("#ndict-tbody tr") as HTMLTableRowElement;
    firstRow.click();
    expect((document.getElementById("ndict-code-pane") as HTMLElement).style.display).toBe("flex");
  });
});

describe("ConnectionsBar", () => {
  it("renders clickable JCL, Calls, Called by, and Executes pills", () => {
    document.body.innerHTML = `<div id="program-connections-bar" style="display:none;"></div>`;
    const onSelectProgram = vi.fn();
    const onSelectJob = vi.fn();
    const barEl = document.getElementById("program-connections-bar") as HTMLElement;
    const bar = createConnectionsBar(barEl, { onSelectProgram, onSelectJob });

    const programs: ProgramEntry[] = [
      {
        program_id: "PGMA",
        status: "SUCCESS",
        jcl_invocations: [{ job_name: "JOB1", step_name: "STEP01" }],
      },
      { program_id: "PGMB", status: "SUCCESS" },
    ];
    const portfolio = {
      call_bindings: [{ caller_program: "PGMA", callee_program: "PGMB" }],
    };

    bar.renderProgram(programs[0], programs, portfolio);
    expect(barEl.style.display).toBe("flex");
    const pills = Array.from(barEl.querySelectorAll(".conn-pill")) as HTMLButtonElement[];
    expect(pills.map((p) => p.textContent)).toEqual(["JOB1.STEP01", "PGMB"]);

    pills[0].click();
    expect(onSelectJob).toHaveBeenCalledWith("JOB1");
    pills[1].click();
    expect(onSelectProgram).toHaveBeenCalledWith("PGMB");

    const job: JobEntry = { job_name: "JOB1", programs_executed: ["PGMA", "UNKNOWN"] };
    bar.renderJob(job, programs);
    const jobPills = Array.from(barEl.querySelectorAll(".conn-pill")) as HTMLButtonElement[];
    expect(jobPills.map((p) => p.textContent)).toEqual(["PGMA"]);
  });
});
