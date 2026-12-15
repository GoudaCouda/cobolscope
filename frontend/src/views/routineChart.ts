import type { RoutineFlowData } from "./Level3FlowchartModal";

export interface Instruction {
  source_file?: string;
  line: number;
  column: number;
  verb: string;
  uncertain?: boolean;
  branches: Array<{ to: number | null; via?: string }>;
}

// The native compiler supplies the destinations. Only build Cytoscape elements
// for the currently open routine, using the program's existing source text.
export function routineChart(
  flow: Instruction[], lines: string[], copies: Record<string, string> = {},
): RoutineFlowData {
  const members = new Map<string, string[]>();
  const statements = flow.map(({ line, verb, source_file }) => {
    let source = lines;
    if (source_file) {
      if (!members.has(source_file)) {
        const text = Object.hasOwn(copies, source_file) ? copies[source_file] : "";
        members.set(source_file, text.split(/\r?\n/));
      }
      source = members.get(source_file)!;
    }
    const prefix = source_file ? source_file + " · " : "";
    return { line, verb: verb.replaceAll("_", " "), text: prefix + (source[line - 1]?.trim() ?? "") };
  });
  const linear = flow.every((step, i) => !step.uncertain && (
    (step.branches.length === 1 && step.branches[0].to === i + 1 && !step.branches[0].via)
    || (step.branches.length === 0 && i === flow.length - 1)
  ));
  const result: RoutineFlowData = {
    cfg_linear_statements: statements,
    is_cfg_eligible: !linear,
    flow_note: flow.some(s => s.uncertain)
      ? "Partial local flow. Check statements marked ? against the source."
      : "Local flow. PERFORM continuations assume the range returns.",
  };
  if (linear) return result;

  const elements: NonNullable<RoutineFlowData["cfg_elements"]> = [];
  const node = (id: string, label: string, kind: string) =>
    elements.push({ data: { id, label }, classes: "cfg-" + kind });
  const edge = (source: string, target: string, label = "") => {
    const kind = label === "true" || label === "false" ? label + "-branch"
      : label.startsWith("when") ? "when-branch" : label === "repeat" ? "loop-body" : "next";
    elements.push({ data: { source, target, label }, classes: "cfg-edge-" + kind });
  };

  node("entry", "Entry", "entry");
  edge("entry", "s0");
  let hasEnd = false;
  flow.forEach((step, i) => {
    const { line, verb, text } = statements[i];
    const id = "s" + i;
    const synthetic = verb === "REPEAT" || verb === "INVOKE RANGE";
    const kind = step.verb === "REPEAT" ? "loop_header"
      : step.branches.length > 1 ? "decision"
      : step.verb === "GO_TO" ? "exit"
      : step.branches.length === 0 ? "terminal"
      : ["CALL", "PERFORM", "INVOKE RANGE"].includes(step.verb) ? "call_site" : "basic_block";
    const excerpt = text.length > 56 ? text.slice(0, 55) + "…" : text;
    node(id, `L${line} ${verb}${step.uncertain ? " ?" : ""}${synthetic || !excerpt ? "" : "\n" + excerpt}`, kind);
    step.branches.forEach(({ to, via }, index) => {
      if (to === null) {
        const jump = `jump${i}-${index}`;
        node(jump, "GO TO " + via, "exit");
        edge(id, jump);
      } else {
        hasEnd ||= to === flow.length;
        edge(id, "s" + to, via);
      }
    });
  });
  if (hasEnd) node("s" + flow.length, "Routine end", "exit");
  return { ...result, cfg_elements: elements };
}
