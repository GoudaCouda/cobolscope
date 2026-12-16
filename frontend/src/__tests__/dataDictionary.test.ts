import { beforeEach, describe, expect, it, vi } from "vitest";
import { createConnectionsBar } from "../views/ConnectionsBar";
import { createDataDictionaryView, dictionaryCsv } from "../views/DataDictionaryView";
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
      id: "field-" + i,
      level: i === 0 ? 1 : 5,
      name: i === 0 ? "WS-ROOT" : `WS-FIELD-${i}`,
      qualified_name: i === 0 ? "WS-ROOT" : `WS-ROOT.WS-FIELD-${i}`,
      section: i % 2 === 0 ? "WORKING-STORAGE" : "LINKAGE",
      logical_type: i === 0 ? "Group" : i === 2 ? "Signed Integer (32-bit Binary)" : "Alphanumeric (50 chars)",
      pic: i === 2 ? "S9(9)" : "X(50)",
      usage: i === 2 ? "COMP" : "DISPLAY",
      start_pos: 1,
      end_pos: 50,
      byte_length: i === 2 ? 4 : 50,
      depth: i === 0 ? 0 : 1,
      has_children: i === 0,
      start_line: i === 2 ? 3 : i + 1,
      end_line: i === 2 ? 3 : i + 1,
      is_from_copybook: i === 2,
      source_file: i === 2 ? "CUSTCPY.cpy" : "PGMA.cbl",
      copy_line: i === 2 ? 5 : 0,
      references: i === 1 ? ["MAIN-SEC > 1000-INIT"] : [],
      conditions_88: i === 1 ? [{ name: "VALID-FIELD", values: ["'Y'"] }] : [],
    }));

    const payload: DataDictionaryPayload = {
      program_id: "PGMA",
      summary: { total_fields: 300, ws_bytes: 1500, total_redefines: 1, total_88s: 2 },
      dictionary_rows: rows,
      available_sections: ["WORKING-STORAGE", "LINKAGE"],
      available_types: ["Alphanumeric (50 chars)", "Signed Integer (32-bit Binary)"],
      paragraph_locations: { "1000-INIT": { start_line: 20, end_line: 25 } },
      xlsx_base64: "UEsDBAo=",
      root_copybooks: { "WS-ROOT": "       01 WS-ROOT.\n          05 WS-FIELD-1 PIC X(50)." },
    };

    const srcLines = Array.from({ length: 30 }, (_, i) => `000${i + 1}0     MOVE A TO B.`);
    srcLines[4] = "000050     COPY CUSTCPY.";
    srcLines[22] = "000230     MOVE WS-FIELD-1 TO OUT-REC.";
    const copybookSources = {
      "CUSTCPY.cpy": [
        "000100 01  CUST-REC.",
        "000200     05  CUST-NAME PIC X(20).",
        "000300     05  WS-FIELD-2 PIC S9(9) COMP.",
      ].join("\n"),
    };
    view.mount(container, payload, srcLines.join("\n"), copybookSources);

    expect(document.getElementById("ndict-stats")?.textContent).toContain("300 fields");
    expect(document.querySelectorAll(".tree-guide-col.tee")).toHaveLength(249);
    expect(document.querySelectorAll(".ndict-row-sec-break")).toHaveLength(248);
    (document.querySelector("#ndict-tbody tr:last-child button") as HTMLButtonElement).click();
    expect(document.querySelectorAll(".tree-guide-col.elbow")).toHaveLength(1);
    expect(document.querySelector(".ndict-cond88-block")?.textContent).toContain("88 VALID-FIELD");
    expect(document.querySelectorAll(".ndict-zone-gap").length).toBeGreaterThan(0);
    // Group row shows dash instead of GROUP, and parentheticals are stripped from Type pills
    expect(document.querySelector(".ndict-grp-lbl")).toBeNull();
    const pills = Array.from(document.querySelectorAll(".ndict-type-pill"));
    expect(pills[0]?.textContent).toBe("Alphanumeric");
    expect(pills[1]?.textContent).toBe("Signed Integer");
    expect(pills[1]?.getAttribute("title")).toBe("Signed Integer (32-bit Binary)");
    expect((document.getElementById("ndict-export-xlsx") as HTMLButtonElement).hidden).toBe(false);
    expect((document.getElementById("ndict-export-cpy") as HTMLButtonElement).hidden).toBe(false);
    expect((document.getElementById("ndict-export-csv") as HTMLButtonElement).hidden).toBe(false);
    expect(document.querySelectorAll("#ndict-tbody tr")).toHaveLength(300);

    // Filter by section
    const secSelect = document.getElementById("ndict-section") as HTMLSelectElement;
    secSelect.value = "LINKAGE";
    secSelect.dispatchEvent(new Event("change"));
    expect(document.querySelectorAll("#ndict-tbody tr").length).toBe(150);

    // Reset filter and click a Where-Used breadcrumb:
    // 1) Normal click jumps to exact usage line (line 23) inside 1000-INIT
    secSelect.value = "ALL";
    secSelect.dispatchEvent(new Event("change"));

    const refBtn = document.querySelector(".ndict-ref-btn") as HTMLButtonElement;
    expect(refBtn).not.toBeNull();
    refBtn.click();
    expect(document.getElementById("ndict-code-badge")?.textContent).toBe("[USED IN 1000-INIT] L23");
    expect(document.getElementById("ndict-line-23")?.classList.contains("line-highlighted")).toBe(true);

    // 2) Ctrl+Click jumps to Call Graph routine
    refBtn.dispatchEvent(new MouseEvent("click", { bubbles: true, ctrlKey: true }));
    expect(onJumpToRoutine).toHaveBeenCalledWith("1000-INIT", "MAIN-SEC");

    // Clicking a copybook row opens the CUSTCPY.cpy tab inside the code pane at line 3
    const cpyRow = document.querySelectorAll("#ndict-tbody tr")[2] as HTMLTableRowElement;
    cpyRow.click();
    expect((document.getElementById("ndict-code-pane") as HTMLElement).style.display).toBe("flex");
    expect(document.getElementById("ndict-code-badge")?.textContent).toBe("[COPYBOOK] CUSTCPY.cpy:3");
    expect(document.getElementById("ndict-code-tabs")?.textContent).toContain("CUSTCPY.cpy");
    expect(document.getElementById("ndict-line-3")?.classList.contains("line-highlighted")).toBe(true);
    expect(document.getElementById("ndict-peek-pane")).toBeNull();
    expect(document.getElementById("ndict-jump-copy")).toBeNull();

    // Both declarations share a leaf name, and the selected declaration is
    // beyond the initial window. Its ID must survive a later filter change.
    rows[299].name = rows[1].name;
    rows[299].qualified_name = "OTHER-ROOT.WS-FIELD-1";
    view.mount(container, payload, srcLines.join("\n"), copybookSources, "field-299");
    expect(document.querySelector("#ndict-tbody tr.active .ndict-fname")?.textContent).toBe("WS-FIELD-1");
    expect((document.getElementById("ndict-search") as HTMLInputElement).value).toBe("OTHER-ROOT.WS-FIELD-1");
    secSelect.value = "WORKING-STORAGE";
    secSelect.dispatchEvent(new Event("change"));
    expect(document.querySelector("#ndict-tbody tr.active")).toBeNull();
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

it("exports the full field schema and quotes multiline values and condition lists", () => {
  const csv = dictionaryCsv([{
    name: "CODE", relative_offset: 2, initial_value: 'a,"b"\nc', fm_type: "CH",
    conditions_88: [{ name: "VALID", values: ["1", "2"] }], references: ["A", "B"],
  }]);
  expect(csv.split("\n")[0].split(",")).toHaveLength(20);
  expect(csv).toContain('"a,""b""\nc","VALID = 1,2","A; B","False"');
  expect(csv.endsWith('"CH"\n')).toBe(true);
});
