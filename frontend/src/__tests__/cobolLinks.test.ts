import { describe, expect, it } from "vitest";
import { resolveCobolLinkAt } from "../editor/cobolLinks";

describe("cobolLinks (Ctrl+Click resolution)", () => {
  const ctx = {
    copybooks: {
      "CUSTCPY.cpy": "01 CUST-REC.",
      "copy/ERRMSG": "01 ERR-MSG.",
    },
    programIds: new Set(["PGMB", "SUBMOD1"]),
    paragraphLocations: {
      "1000-INIT": { start_line: 42, end_line: 55 },
    },
    sourceLines: [
      "000100 PROCEDURE DIVISION.",
      "000200 MAIN-LOGIC.",
      "000300     PERFORM 1000-INIT.",
      "000400 9000-CLEANUP.",
      "000500     GOBACK.",
    ],
  };

  it("resolves COPY statements by exact name or stem/basename", () => {
    const line1 = "000050     COPY CUSTCPY.";
    const link1 = resolveCobolLinkAt(line1, line1.indexOf("CUSTCPY") + 2, ctx);
    expect(link1).toEqual({
      kind: "copybook",
      targetKey: "CUSTCPY.cpy",
      label: "Open copybook CUSTCPY.cpy",
      fromCol: line1.indexOf("CUSTCPY"),
      toCol: line1.indexOf("CUSTCPY") + "CUSTCPY".length,
    });

    const line2 = "000060     COPY 'ERRMSG'.";
    const link2 = resolveCobolLinkAt(line2, line2.indexOf("ERRMSG") + 1, ctx);
    expect(link2?.kind).toBe("copybook");
    if (link2?.kind === "copybook") {
      expect(link2.targetKey).toBe("copy/ERRMSG");
    }
  });

  it("resolves SQL includes and custom extensions without guessing a duplicate stem", () => {
    const copybooks = { "LEDGER.inc": "01 ENTRY-REC." };
    for (const line of ["       COPY 'LEDGER.inc'.", "       EXEC SQL INCLUDE LEDGER END-EXEC."]) {
      const link = resolveCobolLinkAt(line, line.indexOf("LEDGER"), { copybooks });
      expect(link).toMatchObject({ kind: "copybook", targetKey: "LEDGER.inc" });
    }
    expect(resolveCobolLinkAt("       COPY LEDGER.", 13, {
      copybooks: { ...copybooks, "LEDGER.cpy": "01 ANOTHER." },
    })).toBeNull();
  });

  it("resolves CALL targets against known portal programs", () => {
    const line = "000120     CALL 'PGMB' USING CUST-REC.";
    const link = resolveCobolLinkAt(line, line.indexOf("PGMB") + 1, ctx);
    expect(link).toEqual({
      kind: "program",
      targetId: "PGMB",
      label: "Open program PGMB",
      fromCol: line.indexOf("PGMB"),
      toCol: line.indexOf("PGMB") + 4,
    });

    const unknown = "000130     CALL 'UNKNOWN' USING CUST-REC.";
    expect(resolveCobolLinkAt(unknown, unknown.indexOf("UNKNOWN") + 1, ctx)).toBeNull();
  });

  it("resolves PERFORM and GO TO paragraph targets from locations or source scan", () => {
    const line1 = "000300     PERFORM 1000-INIT.";
    const link1 = resolveCobolLinkAt(line1, line1.indexOf("1000-INIT") + 2, ctx);
    expect(link1).toEqual({
      kind: "paragraph",
      targetName: "1000-INIT",
      line: 42,
      label: "Jump to 1000-INIT (L42)",
      fromCol: line1.indexOf("1000-INIT"),
      toCol: line1.indexOf("1000-INIT") + "1000-INIT".length,
    });

    const line2 = "000310     GO TO 9000-CLEANUP.";
    const link2 = resolveCobolLinkAt(line2, line2.indexOf("9000-CLEANUP") + 2, ctx);
    expect(link2?.kind).toBe("paragraph");
    if (link2?.kind === "paragraph") {
      expect(link2.line).toBe(4);
    }
  });

  it("ignores fixed and free-format comment lines", () => {
    const fixedComment = "000100*    COPY CUSTCPY.";
    expect(resolveCobolLinkAt(fixedComment, fixedComment.indexOf("CUSTCPY") + 1, ctx)).toBeNull();

    const freeComment = "   *> CALL 'PGMB'";
    expect(resolveCobolLinkAt(freeComment, freeComment.indexOf("PGMB") + 1, ctx)).toBeNull();
  });
});
