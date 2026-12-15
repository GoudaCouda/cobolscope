import { expect, it } from "vitest";
import { routineChart } from "../views/routineChart";

it("preserves same-line instructions, distinct jumps and the normal exit", () => {
  const chart = routineChart([
    { line: 1, column: 8, verb: "IF", branches: [{ via: "true", to: 1 }, { via: "false", to: 2 }] },
    { line: 1, column: 20, verb: "GO_TO", branches: [{ via: "OTHER", to: null }] },
  ], ["IF OK GO TO OTHER END-IF"]);
  const data = chart.cfg_elements!.map(e => e.data!);
  expect(data.filter(d => d.source).map(d => [d.source, d.target, d.label])).toEqual([
    ["entry", "s0", ""], ["s0", "s1", "true"], ["s0", "s2", "false"], ["s1", "jump1-0", ""],
  ]);
  expect(data.find(d => d.id === "jump1-0")?.label).toBe("GO TO OTHER");
  expect(data.find(d => d.id === "s2")?.label).toBe("Routine end");
});

it("uses source rows only for straight-line code without a stranded tail", () => {
  const stop = { line: 2, column: 8, verb: "GOBACK", branches: [] };
  const lines = ["   DISPLAY '<A>'", "   GOBACK"];
  const chart = routineChart([
    { line: 1, column: 8, verb: "DISPLAY", branches: [{ to: 1 }] }, stop,
  ], lines);
  expect(chart.is_cfg_eligible).toBe(false);
  expect(chart.cfg_linear_statements?.[0].text).toBe("DISPLAY '<A>'");
  expect(routineChart([stop, stop], lines).is_cfg_eligible).toBe(true);
});

it("uses the original member for a copied statement instead of an unrelated main line", () => {
  const flow = [{ line: 1, column: 8, source_file: "PART.cpy", verb: "DISPLAY", branches: [{ to: 1 }] }];
  const main = ["IDENTIFICATION DIVISION."];
  const chart = routineChart(flow, main, { "PART.cpy": "       DISPLAY TOTAL." });
  expect(chart.cfg_linear_statements?.[0].text).toBe("PART.cpy · DISPLAY TOTAL.");
  expect(routineChart(flow, main).cfg_linear_statements?.[0].text).not.toContain("IDENTIFICATION");
});
