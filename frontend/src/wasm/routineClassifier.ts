import type { CobolRsStatement } from "../types/portal";
import type { LinearStatement } from "../views/Level3FlowchartModal";

export interface RoutineClassification {
  nodeType: string;
  typeLabel: string;
  cssClass: string;
  ioBadge: string;
  linearStatements: LinearStatement[];
  cfgElements: Array<{ data: Record<string, unknown>; classes?: string }>;
  isCfgEligible: boolean;
}

const FILE_VERBS = new Set(["OPEN", "CLOSE", "READ", "WRITE", "REWRITE", "DELETE", "START", "SORT", "MERGE"]);
const DB_VERBS = new Set(["EXEC_SQL", "EXEC_CICS", "EXEC_SQLIMS"]);
const BRANCH_VERBS = new Set(["IF", "EVALUATE", "PERFORM_UNTIL", "PERFORM_VARYING", "SEARCH", "SEARCH_ALL"]);

function classifyStmtCategory(verb: string): string {
  if (FILE_VERBS.has(verb) || DB_VERBS.has(verb)) return "io";
  if (verb === "MOVE" || verb === "INITIALIZE" || verb === "SET") return "data";
  if (verb === "COMPUTE" || verb === "ADD" || verb === "SUBTRACT" || verb === "MULTIPLY" || verb === "DIVIDE") return "math";
  if (verb === "PERFORM" || verb === "CALL") return "call";
  if (verb === "STOP_RUN" || verb === "GOBACK" || verb === "EXIT") return "terminal";
  return "other";
}

function formatStmtText(stmt: CobolRsStatement, verb: string): string {
  const raw = stmt.rawText || stmt.rawPayload || "";
  if (raw.trim()) return raw.trim();
  if (stmt.target) return `${verb} ${stmt.target}`;
  if (stmt.program) return `${verb} ${stmt.program}`;
  return verb;
}

function buildLightweightCfg(
  paraName: string,
  topStmts: CobolRsStatement[],
): Array<{ data: Record<string, unknown>; classes?: string }> {
  const elements: Array<{ data: Record<string, unknown>; classes?: string }> = [];
  const entryId = "cfg_entry";
  const exitId = "cfg_exit";
  elements.push({ data: { id: entryId, label: `ENTRY: ${paraName}` }, classes: "cfg-entry" });

  let prevId = entryId;
  topStmts.slice(0, 24).forEach((stmt, idx) => {
    const verb = (stmt.type || "STMT").toUpperCase();
    const id = `cfg_n_${idx}`;
    const linePrefix = stmt.location?.startLine ? `L${stmt.location.startLine}: ` : "";
    const text = formatStmtText(stmt, verb).slice(0, 48);
    const isBranch = BRANCH_VERBS.has(verb);
    const isCall = verb === "PERFORM" || verb === "CALL";
    const cls = isBranch
      ? "cfg-decision"
      : isCall
        ? "cfg-call_site"
        : "cfg-basic_block";
    elements.push({ data: { id, label: `${linePrefix}${text}` }, classes: cls });
    elements.push({
      data: { id: `cfg_e_${prevId}_${id}`, source: prevId, target: id, label: "" },
    });
    prevId = id;
  });

  elements.push({ data: { id: exitId, label: "EXIT" }, classes: "cfg-exit" });
  elements.push({ data: { id: `cfg_e_${prevId}_${exitId}`, source: prevId, target: exitId, label: "" } });
  return elements;
}

export function classifyRoutine(
  paraName: string,
  topStmts: CobolRsStatement[],
  allStmts: CobolRsStatement[],
  options: { isEntry: boolean; hasTerminal: boolean; cc: number },
): RoutineClassification {
  let fileOps = 0;
  let dbOps = 0;
  let tableOps = 0;
  let isError = /(ABEND|ERROR|ERR-|EXCP|TRAP)/i.test(paraName);

  for (const s of allStmts) {
    const verb = (s.type || "").toUpperCase();
    if (FILE_VERBS.has(verb)) fileOps += 1;
    if (DB_VERBS.has(verb)) dbOps += 1;
    if (verb === "SEARCH" || verb === "SEARCH_ALL") tableOps += 1;
    if (s.rawPayload && /\bABEND\b/i.test(s.rawPayload)) isError = true;
  }

  let nodeType = "BUSINESS_LOGIC";
  let typeLabel = "LOGIC";
  let cssClass = "type-business_logic";

  if (isError) {
    nodeType = "ERROR_HANDLING";
    typeLabel = "ERROR";
    cssClass = "type-error_handling";
  } else if (options.isEntry) {
    nodeType = "MAIN_DRIVER";
    typeLabel = "MAIN";
    cssClass = "type-main_driver";
  } else if (dbOps > 0) {
    nodeType = "DATABASE_IO";
    typeLabel = "DB / IO";
    cssClass = "type-database_io";
  } else if (fileOps > 0) {
    nodeType = "FILE_IO";
    typeLabel = "FILE I/O";
    cssClass = "type-file_io";
  } else if (tableOps > 0) {
    nodeType = "TABLE_LOOKUP";
    typeLabel = "LOOKUP";
    cssClass = "type-table_lookup";
  } else if (/(^INIT|HOUSEKEEP|SETUP|START)/i.test(paraName)) {
    nodeType = "INITIALIZATION";
    typeLabel = "INIT";
    cssClass = "type-initialization";
  } else if (options.hasTerminal || /(EXIT|WRAP|TERM|EOJ|RETURN)/i.test(paraName)) {
    nodeType = "TERMINATION";
    typeLabel = "EXIT";
    cssClass = "type-termination";
  }

  const badges: string[] = [];
  if (fileOps > 0) badges.push(`FILE:${fileOps}`);
  if (dbOps > 0) badges.push(`DB:${dbOps}`);
  if (options.hasTerminal) badges.push("TERMINAL");

  const linearStatements: LinearStatement[] = allStmts.map((s) => {
    const verb = (s.type || "STMT").toUpperCase();
    return {
      line: s.location?.startLine,
      verb,
      category: classifyStmtCategory(verb),
      text: formatStmtText(s, verb),
      target: s.target || "",
    };
  });

  const isCfgEligible = options.cc >= 2 && topStmts.length > 0;
  const cfgElements = isCfgEligible ? buildLightweightCfg(paraName, topStmts) : [];

  return {
    nodeType,
    typeLabel,
    cssClass,
    ioBadge: badges.join(" | "),
    linearStatements,
    cfgElements,
    isCfgEligible,
  };
}
