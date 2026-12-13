import { describe, expect, it } from "vitest";
import { adaptIrToUnitPayload } from "../wasm/irAdapter";
import type { CobolRsIr } from "../types/portal";

const SAMPLE_SOURCE = [
  "       IDENTIFICATION DIVISION.",
  "       PROGRAM-ID. PAYCALC.",
  "       DATA DIVISION.",
  "       WORKING-STORAGE SECTION.",
  "       01  WS-PAY-REC.",
  "           05  WS-AMT        PIC S9(7) COMP-3 VALUE 0.",
  "               88  WS-AMT-ZERO VALUE 0.",
  "           05  WS-RATES      OCCURS 3 TIMES PIC X(4).",
  "           05  WS-RATES-ALT  REDEFINES WS-RATES PIC 9(12).",
  "       COPY CUSTCPY.",
  "       PROCEDURE DIVISION.",
  "       MAIN-PARA.",
  "           PERFORM INIT-PARA.",
  "           CALL 'TAXCALC' USING WS-PAY-REC.",
  "           EXEC CICS LINK PROGRAM('AUDITLOG') END-EXEC.",
  "           STOP RUN.",
  "       INIT-PARA.",
  "           MOVE 0 TO WS-AMT.",
].join("\n");

const SAMPLE_IR: CobolRsIr = {
  irSchemaVersion: 3,
  format: "FIXED",
  programId: "PAYCALC",
  dataDictionary: {
    workingStorageBytes: 26,
    workingStorageSection: [
      {
        id: "WS-PAY-REC",
        qualifiedName: "WS-PAY-REC",
        level: 1,
        name: "WS-PAY-REC",
        usage: "DISPLAY",
        logicalType: "Group",
        byteOffset: 0,
        relativeOffset: 0,
        byteLength: 16,
        elementByteLength: 16,
        location: { startLine: 5, endLine: 9, sourceFile: "PAYCALC.cbl" },
        children: [
          {
            id: "WS-PAY-REC.WS-AMT",
            qualifiedName: "WS-PAY-REC.WS-AMT",
            level: 5,
            name: "WS-AMT",
            pic: "S9(7)",
            usage: "COMP-3",
            value: "0",
            logicalType: "Signed Integer(7) Packed",
            byteOffset: 0,
            relativeOffset: 0,
            byteLength: 4,
            elementByteLength: 4,
            conditions88: [
              {
                id: "WS-PAY-REC.WS-AMT.WS-AMT-ZERO",
                parentFieldId: "WS-PAY-REC.WS-AMT",
                name: "WS-AMT-ZERO",
                values: ["0"],
              },
            ],
            location: { startLine: 6, endLine: 7, sourceFile: "PAYCALC.cbl" },
          },
          {
            id: "WS-PAY-REC.WS-RATES",
            qualifiedName: "WS-PAY-REC.WS-RATES",
            level: 5,
            name: "WS-RATES",
            pic: "X(4)",
            usage: "DISPLAY",
            logicalType: "Alphanumeric (4 chars)",
            byteOffset: 4,
            relativeOffset: 4,
            byteLength: 12,
            elementByteLength: 4,
            occursMin: 3,
            occursMax: 3,
            location: { startLine: 8, endLine: 8, sourceFile: "PAYCALC.cbl" },
          },
          {
            id: "WS-PAY-REC.WS-RATES-ALT",
            qualifiedName: "WS-PAY-REC.WS-RATES-ALT",
            level: 5,
            name: "WS-RATES-ALT",
            pic: "9(12)",
            usage: "DISPLAY",
            redefines: "WS-RATES",
            logicalType: "Numeric Display (12 digits)",
            byteOffset: 4,
            relativeOffset: 4,
            byteLength: 12,
            elementByteLength: 12,
            location: { startLine: 9, endLine: 9, sourceFile: "PAYCALC.cbl" },
          },
        ],
      },
      {
        id: "CPY-CUST-ID",
        qualifiedName: "CPY-CUST-ID",
        level: 1,
        name: "CPY-CUST-ID",
        pic: "X(10)",
        usage: "DISPLAY",
        logicalType: "Alphanumeric (10 chars)",
        byteOffset: 16,
        relativeOffset: 16,
        byteLength: 10,
        elementByteLength: 10,
        location: { startLine: 1, endLine: 1, sourceFile: "copy/CUSTCPY.cpy" },
      },
    ],
  },
  sections: [
    {
      name: "MAIN-SECTION",
      location: { startLine: 11, endLine: 18, sourceFile: "PAYCALC.cbl" },
      paragraphNames: ["MAIN-PARA", "INIT-PARA"],
    },
  ],
  paragraphs: [
    {
      name: "MAIN-PARA",
      sectionParent: "MAIN-SECTION",
      location: { startLine: 12, endLine: 16, sourceFile: "PAYCALC.cbl" },
      successors: ["INIT-PARA"],
      isTerminal: true,
      statements: [
        {
          type: "PERFORM",
          target: "INIT-PARA",
          location: { startLine: 13, endLine: 13, sourceFile: "PAYCALC.cbl" },
        },
        {
          type: "CALL",
          program: "'TAXCALC'",
          sourceFieldIds: ["WS-PAY-REC"],
          location: { startLine: 14, endLine: 14, sourceFile: "PAYCALC.cbl" },
        },
        {
          type: "EXEC_CICS",
          subsystem: "CICS",
          rawPayload: "LINK PROGRAM('AUDITLOG')",
          location: { startLine: 15, endLine: 15, sourceFile: "PAYCALC.cbl" },
        },
        {
          type: "STOP_RUN",
          location: { startLine: 16, endLine: 16, sourceFile: "PAYCALC.cbl" },
        },
      ],
    },
    {
      name: "INIT-PARA",
      sectionParent: "MAIN-SECTION",
      location: { startLine: 17, endLine: 18, sourceFile: "PAYCALC.cbl" },
      calledBy: ["MAIN-PARA"],
      statements: [
        {
          type: "MOVE",
          targetFieldIds: ["WS-PAY-REC.WS-AMT"],
          location: { startLine: 18, endLine: 18, sourceFile: "PAYCALC.cbl" },
        },
      ],
    },
  ],
};

describe("adaptIrToUnitPayload", () => {
  it("converts IR v3 procedures into CallGraphPayload with cytoElements and canonicalElements", () => {
    const result = adaptIrToUnitPayload(SAMPLE_IR, SAMPLE_SOURCE, "PAYCALC.cbl");

    expect(result.programEntry.program_id).toBe("PAYCALC");
    expect(result.programEntry.status).toBe("SUCCESS");
    expect(result.programEntry.total_paragraphs).toBe(2);
    expect(result.programEntry.total_statements).toBe(5);
    expect(result.unitPayload.unit_type).toBe("program");
    expect(result.unitPayload.program_id).toBe("PAYCALC");
    expect(result.unitPayload.source).toBe(SAMPLE_SOURCE);

    const cg = result.unitPayload.call_graph;
    expect(cg).toBeDefined();
    expect(cg?.graph?.program_id).toBe("PAYCALC");
    expect(cg?.cytoElements).toEqual(cg?.canonicalElements);

    const elements = cg?.cytoElements || [];
    const clusterNode = elements.find(
      (el) => (el.data as Record<string, unknown>)?.is_cluster === true
    );
    expect(clusterNode).toBeDefined();
    expect((clusterNode?.data as Record<string, unknown>)?.label).toBe("MAIN-SECTION");

    const mainNode = elements.find(
      (el) => (el.data as Record<string, unknown>)?.label === "MAIN-PARA"
    );
    expect(mainNode).toBeDefined();
    const mainData = mainNode?.data as Record<string, unknown>;
    expect(mainData.section).toBe("MAIN-SECTION");
    expect(mainData.start_line).toBe(12);
    expect(mainData.end_line).toBe(16);
    expect(mainData.statement_count).toBe(4);
    expect(mainData.is_entry).toBe(true);
    expect(mainData.is_exit).toBe(true);
    expect(mainData.external_calls).toEqual(["TAXCALC", "AUDITLOG"]);

    const performEdge = elements.find(
      (el) =>
        (el.data as Record<string, unknown>)?.source !== undefined &&
        (el.data as Record<string, unknown>)?.target !== undefined
    );
    expect(performEdge).toBeDefined();
    const edgeData = performEdge?.data as Record<string, unknown>;
    expect(edgeData.source).toBe("PAYCALC:MAIN-PARA");
    expect(edgeData.target).toBe("PAYCALC:INIT-PARA");
  });

  it("maps dataItems byteOffset, byteLength, redefines, occurs_str, conditions_88, and copybook flags", () => {
    const result = adaptIrToUnitPayload(JSON.stringify(SAMPLE_IR), SAMPLE_SOURCE, "PAYCALC.cbl");
    const dd = result.unitPayload.data_dictionary;
    expect(dd).toBeDefined();
    expect(dd?.program_id).toBe("PAYCALC");
    expect(dd?.summary?.ws_bytes).toBe(26);
    expect(dd?.summary?.total_fields).toBe(5);
    expect(dd?.summary?.total_redefines).toBe(1);
    expect(dd?.summary?.total_88s).toBe(1);

    const rows = dd?.dictionary_rows || [];
    expect(rows).toHaveLength(5);

    const amtRow = rows.find((r) => r.name === "WS-AMT");
    expect(amtRow).toBeDefined();
    expect(amtRow?.level).toBe(5);
    expect(amtRow?.depth).toBe(1);
    expect(amtRow?.byte_offset).toBe(0);
    expect(amtRow?.start_pos).toBe(1);
    expect(amtRow?.end_pos).toBe(4);
    expect(amtRow?.byte_length).toBe(4);
    expect(amtRow?.logical_type).toBe("Signed Integer(7) Packed");
    expect(amtRow?.usage).toBe("COMP-3");
    expect(amtRow?.conditions_88).toEqual([{ name: "WS-AMT-ZERO", values: ["0"] }]);
    expect(amtRow?.is_from_copybook).toBe(false);
    expect(amtRow?.references).toContain("MAIN-SECTION > INIT-PARA");

    const ratesRow = rows.find((r) => r.name === "WS-RATES");
    expect(ratesRow?.occurs_str).toBe("3");
    expect(ratesRow?.byte_offset).toBe(4);
    expect(ratesRow?.byte_length).toBe(12);

    const altRow = rows.find((r) => r.name === "WS-RATES-ALT");
    expect(altRow?.redefines).toBe("WS-RATES");
    expect(altRow?.is_redefines_root).toBe(true);
    expect(altRow?.in_redefines).toBe(true);

    const cpyRow = rows.find((r) => r.name === "CPY-CUST-ID");
    expect(cpyRow?.source_file).toBe("copy/CUSTCPY.cpy");
    expect(cpyRow?.is_from_copybook).toBe(true);
  });

  it("extracts static CALL and EXEC CICS LINK targets into callBindings", () => {
    const result = adaptIrToUnitPayload(SAMPLE_IR, SAMPLE_SOURCE, "PAYCALC.cbl");
    expect(result.callBindings).toEqual([
      { caller_program: "PAYCALC", callee_program: "TAXCALC" },
      { caller_program: "PAYCALC", callee_program: "AUDITLOG" },
    ]);
  });

  it("computes depth >= 2 start_pos/end_pos relative to 01 root, populates root_copybooks, and detects STOP/EXIT terminals", () => {
    const nestedIr: CobolRsIr = {
      irSchemaVersion: 3,
      format: "fixed",
      programId: "NESTED",
      dataDictionary: {
        workingStorageBytes: 40,
        workingStorageSection: [
          {
            id: "WS-HDR",
            qualifiedName: "WS-HDR",
            level: 1,
            name: "WS-HDR",
            pic: "X(10)",
            byteOffset: 0,
            relativeOffset: 0,
            byteLength: 10,
            location: { startLine: 1, endLine: 1, sourceFile: "NESTED.cbl" },
          },
          {
            id: "WS-OUTER",
            qualifiedName: "WS-OUTER",
            level: 1,
            name: "WS-OUTER",
            logicalType: "Group",
            byteOffset: 10,
            relativeOffset: 10,
            byteLength: 30,
            location: { startLine: 1, endLine: 4, sourceFile: "copy/OUTER.cpy" },
            children: [
              {
                id: "WS-OUTER.WS-MID",
                qualifiedName: "WS-OUTER.WS-MID",
                level: 5,
                name: "WS-MID",
                logicalType: "Group",
                byteOffset: 15,
                relativeOffset: 5,
                byteLength: 20,
                location: { startLine: 2, endLine: 4, sourceFile: "copy/OUTER.cpy" },
                children: [
                  {
                    id: "WS-OUTER.WS-MID.WS-LEAF",
                    qualifiedName: "WS-OUTER.WS-MID.WS-LEAF",
                    level: 10,
                    name: "WS-LEAF",
                    pic: "X(8)",
                    logicalType: "Alphanumeric (8 chars)",
                    byteOffset: 19,
                    relativeOffset: 4,
                    byteLength: 8,
                    location: { startLine: 3, endLine: 3, sourceFile: "copy/OUTER.cpy" },
                  },
                ],
              },
            ],
          },
        ],
      },
      sections: [],
      paragraphs: [
        {
          name: "STOP-PARA",
          location: { startLine: 10, endLine: 11, sourceFile: "NESTED.cbl" },
          statements: [{ type: "STOP", location: { startLine: 11, endLine: 11, sourceFile: "NESTED.cbl" } }],
        },
        {
          name: "EXIT-PARA",
          location: { startLine: 12, endLine: 13, sourceFile: "NESTED.cbl" },
          statements: [{ type: "EXIT", location: { startLine: 13, endLine: 13, sourceFile: "NESTED.cbl" } }],
        },
      ],
    };

    const result = adaptIrToUnitPayload(nestedIr, "", "NESTED.cbl");
    const dd = result.unitPayload.data_dictionary!;
    const rows = dd.dictionary_rows!;

    const outer = rows.find((r) => r.name === "WS-OUTER")!;
    const mid = rows.find((r) => r.name === "WS-MID")!;
    const leaf = rows.find((r) => r.name === "WS-LEAF")!;

    expect(outer.depth).toBe(0);
    expect(outer.start_pos).toBe(1);
    expect(outer.end_pos).toBe(30);

    expect(mid.depth).toBe(1);
    expect(mid.start_pos).toBe(6);
    expect(mid.end_pos).toBe(25);

    expect(leaf.depth).toBe(2);
    expect(leaf.start_pos).toBe(10); // 19 - 10 + 1 = 10 (NOT relativeOffset + 1 = 5)
    expect(leaf.end_pos).toBe(17);

    expect(dd.root_copybooks).toBeDefined();
    expect(Object.keys(dd.root_copybooks!)).toEqual(["WS-OUTER"]);
    expect(dd.root_copybooks!["WS-OUTER"]).toContain("01  WS-OUTER.");
    expect(dd.root_copybooks!["WS-OUTER"]).toContain("10  WS-LEAF PIC X(8).");

    const elements = result.unitPayload.call_graph?.cytoElements || [];
    const stopNode = elements.find((el) => (el.data as Record<string, unknown>)?.label === "STOP-PARA")?.data as Record<string, unknown>;
    const exitNode = elements.find((el) => (el.data as Record<string, unknown>)?.label === "EXIT-PARA")?.data as Record<string, unknown>;
    expect(stopNode.is_terminal).toBe(true);
    expect(stopNode.is_exit).toBe(true);
    expect(exitNode.is_terminal).toBe(true);
    expect(exitNode.is_exit).toBe(true);
  });
});
