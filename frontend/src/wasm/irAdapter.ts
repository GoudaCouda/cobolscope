import type {
  CallBinding,
  CallGraphPayload,
  CobolRsDataItem,
  CobolRsIr,
  CobolRsParagraph,
  CobolRsStatement,
  DataDictionaryPayload,
  DictionaryRow,
  ParagraphLocation,
  ProgramEntry,
  UnitPayload,
} from "../types/portal";
import { classifyRoutine } from "./routineClassifier";

export interface AdaptedIrResult {
  programEntry: ProgramEntry;
  unitPayload: UnitPayload;
  callBindings: CallBinding[];
}

function basename(filePath: string): string {
  const parts = filePath.replace(/\\/g, "/").split("/");
  return parts[parts.length - 1] || filePath;
}

function isCopybookSource(sourceFile: string | undefined, mainSourceName: string): boolean {
  if (!sourceFile) return false;
  if (sourceFile === mainSourceName) return false;
  return basename(sourceFile).toLowerCase() !== basename(mainSourceName).toLowerCase();
}

function collectNestedStatements(stmt: CobolRsStatement, acc: CobolRsStatement[]): void {
  acc.push(stmt);
  const directLists = [
    stmt.thenStatements,
    stmt.elseStatements,
    stmt.nestedStatements,
    stmt.whenOtherStatements,
    stmt.invalidKeyStatements,
    stmt.notInvalidKeyStatements,
    stmt.onExceptionStatements,
    stmt.notOnExceptionStatements,
    stmt.atEndStatements,
    stmt.notAtEndStatements,
    stmt.onSizeErrorStatements,
    stmt.notOnSizeErrorStatements,
    stmt.onOverflowStatements,
    stmt.notOnOverflowStatements,
    stmt.auxNestedStatements,
  ];
  for (const list of directLists) {
    if (!list) continue;
    for (const child of list) {
      collectNestedStatements(child, acc);
    }
  }
  if (stmt.whenBranches) {
    for (const branch of stmt.whenBranches) {
      for (const child of branch.statements || []) {
        collectNestedStatements(child, acc);
      }
    }
  }
  if (stmt.searchWhenBranches) {
    for (const branch of stmt.searchWhenBranches) {
      for (const child of branch.statements || []) {
        collectNestedStatements(child, acc);
      }
    }
  }
}

function extractStaticCallTarget(stmt: CobolRsStatement): string | null {
  if (stmt.type === "CALL" && stmt.program) {
    const raw = stmt.program.trim();
    if (
      (raw.startsWith("'") && raw.endsWith("'") && raw.length >= 2) ||
      (raw.startsWith('"') && raw.endsWith('"') && raw.length >= 2)
    ) {
      const inner = raw.slice(1, -1).trim().toUpperCase();
      return inner || null;
    }
    return null;
  }
  if (stmt.type === "EXEC_CICS" && stmt.rawPayload) {
    const match = stmt.rawPayload.match(/\bLINK\s+PROGRAM\s*\(\s*['"]([A-Za-z0-9_$-]+)['"]\s*\)/i);
    if (match && match[1]) {
      return match[1].toUpperCase();
    }
  }
  return null;
}

function formatOccurs(item: CobolRsDataItem): string | undefined {
  if (item.occursMin === undefined && item.occursMax === undefined) {
    return undefined;
  }
  if (
    item.occursMin !== undefined &&
    item.occursMax !== undefined &&
    item.occursMin !== item.occursMax
  ) {
    return `${item.occursMin} TO ${item.occursMax}`;
  }
  return String(item.occursMax ?? item.occursMin);
}

function isBranchingStatement(stmt: CobolRsStatement): boolean {
  const t = (stmt.type || "").toUpperCase();
  if (t === "IF" || t === "EVALUATE" || t === "SEARCH") return true;
  if (t === "PERFORM" && (stmt.untilCondition || stmt.varyingExpr)) return true;
  return Boolean(
    stmt.atEndStatements?.length ||
      stmt.invalidKeyStatements?.length ||
      stmt.onExceptionStatements?.length ||
      stmt.onSizeErrorStatements?.length ||
      stmt.onOverflowStatements?.length
  );
}

function isTerminalStatement(stmt: CobolRsStatement): boolean {
  const t = (stmt.type || "").toUpperCase();
  return (
    t === "STOP_RUN" ||
    t === "STOP" ||
    t === "GOBACK" ||
    t === "EXIT_PROGRAM" ||
    t === "EXIT"
  );
}

function buildCallGraphAndBindings(
  ir: CobolRsIr,
  programId: string
): {
  callGraph: CallGraphPayload;
  paragraphLocations: Record<string, ParagraphLocation>;
  fieldReferences: Map<string, string[]>;
  callBindings: CallBinding[];
  totalStatements: number;
} {
  const paragraphs = ir.paragraphs || [];
  const paragraphLocations: Record<string, ParagraphLocation> = {};
  const fieldReferences = new Map<string, string[]>();
  const callTargetsSet = new Set<string>();
  const callBindings: CallBinding[] = [];

  const addFieldRef = (fieldId: string, refLabel: string) => {
    if (!fieldId) return;
    const existing = fieldReferences.get(fieldId) || [];
    if (!existing.includes(refLabel)) {
      existing.push(refLabel);
      fieldReferences.set(fieldId, existing);
    }
  };

  const addBinding = (callee: string) => {
    if (!callee || callTargetsSet.has(callee)) return;
    callTargetsSet.add(callee);
    callBindings.push({ caller_program: programId, callee_program: callee });
  };

  const paraNameSet = new Set<string>();
  for (const p of paragraphs) {
    const name = (p.name || "").toUpperCase();
    if (name) paraNameSet.add(name);
  }

  // Collect section clusters that actually contain paragraphs
  const activeSections = new Set<string>();
  for (const p of paragraphs) {
    if (p.sectionParent) {
      activeSections.add(p.sectionParent.toUpperCase());
    }
  }

  const cytoElements: Record<string, unknown>[] = [];
  const nodeDataList: Record<string, unknown>[] = [];
  const edgeDataList: Record<string, unknown>[] = [];

  for (const secName of activeSections) {
    cytoElements.push({
      data: {
        id: `${programId}:SEC:${secName}`,
        label: secName,
        name: secName,
        is_cluster: true,
      },
      classes: "cluster-node",
    });
  }

  let totalStatements = 0;
  const seenEdges = new Set<string>();

  paragraphs.forEach((para: CobolRsParagraph, idx: number) => {
    const paraName = (para.name || `PARA_${idx + 1}`).toUpperCase();
    const secName = para.sectionParent ? para.sectionParent.toUpperCase() : "";
    const nodeId = `${programId}:${paraName}`;
    const startLine = para.location?.startLine ?? 0;
    const endLine = para.location?.endLine ?? startLine;

    if (startLine > 0) {
      paragraphLocations[paraName] = { start_line: startLine, end_line: endLine };
    }

    const topStmts = para.statements || [];
    totalStatements += topStmts.length;

    const allStmts: CobolRsStatement[] = [];
    for (const s of topStmts) {
      collectNestedStatements(s, allStmts);
    }

    let cc = 1;
    let hasTerminal = Boolean(para.isTerminal);
    const externalCalls: string[] = [];
    const sourceFields = new Set<string>();
    const targetFields = new Set<string>();
    const successorsList: string[] = [];
    const refLabel = secName ? `${secName} > ${paraName}` : paraName;

    for (const stmt of allStmts) {
      if (isBranchingStatement(stmt)) cc += 1;
      if (isTerminalStatement(stmt)) hasTerminal = true;

      for (const fid of stmt.sourceFieldIds || []) {
        addFieldRef(fid, refLabel);
        sourceFields.add(fid);
      }
      for (const fid of stmt.targetFieldIds || []) {
        addFieldRef(fid, refLabel);
        targetFields.add(fid);
      }

      const callee = extractStaticCallTarget(stmt);
      if (callee) {
        if (!externalCalls.includes(callee)) externalCalls.push(callee);
        addBinding(callee);
      }

      const stmtType = (stmt.type || "").toUpperCase();
      if ((stmtType === "PERFORM" || stmtType === "GO_TO") && stmt.target) {
        const targetUpper = stmt.target.toUpperCase();
        if (paraNameSet.has(targetUpper)) {
          if (!successorsList.includes(targetUpper)) successorsList.push(targetUpper);
          const targetId = `${programId}:${targetUpper}`;
          const edgeType = stmtType === "GO_TO" ? "GOTO" : "PERFORM";
          const edgeKey = `${nodeId}->${targetId}:${edgeType}`;
          if (!seenEdges.has(edgeKey)) {
            seenEdges.add(edgeKey);
            const edgeData = {
              id: `e:${edgeKey}`,
              source: nodeId,
              target: targetId,
              edge_type: edgeType,
              label: stmt.thru ? "PERFORM THRU" : edgeType,
            };
            edgeDataList.push(edgeData);
            cytoElements.push({ data: edgeData });
          }
        }
      }
    }

    // Fallback: include any IR-level successors not already emitted from statements
    for (const succ of para.successors || []) {
      const targetUpper = succ.toUpperCase();
      if (!paraNameSet.has(targetUpper)) continue;
      const targetId = `${programId}:${targetUpper}`;
      const prefix = `${nodeId}->${targetId}:`;
      const alreadyHasEdge =
        seenEdges.has(`${prefix}PERFORM`) || seenEdges.has(`${prefix}GOTO`);
      if (!alreadyHasEdge) {
        const edgeKey = `${prefix}PERFORM`;
        seenEdges.add(edgeKey);
        const edgeData = {
          id: `e:${edgeKey}`,
          source: nodeId,
          target: targetId,
          edge_type: "PERFORM",
          label: "PERFORM",
        };
        edgeDataList.push(edgeData);
        cytoElements.push({ data: edgeData });
      }
    }

    const isEntry = idx === 0;
    const classified = classifyRoutine(paraName, topStmts, allStmts, {
      isEntry,
      hasTerminal,
      cc,
    });
    const linesStr = startLine > 0 ? `L${startLine}-${endLine}` : "";
    const nodeData: Record<string, unknown> = {
      id: nodeId,
      label: paraName,
      name: paraName,
      section: secName,
      node_type: classified.nodeType,
      type_label: classified.typeLabel,
      lines: linesStr,
      io_badge: classified.ioBadge,
      start_line: startLine,
      end_line: endLine,
      statement_count: topStmts.length,
      cyclomatic_complexity: cc,
      is_entry: isEntry,
      is_entry_point: isEntry,
      is_exit: hasTerminal,
      is_terminal: hasTerminal,
      external_calls: externalCalls,
      successors: successorsList,
      called_by: [],
      source_field_ids: Array.from(sourceFields),
      target_field_ids: Array.from(targetFields),
      is_cfg_eligible: classified.isCfgEligible,
      cfg_elements: classified.cfgElements,
      cfg_linear_statements: classified.linearStatements,
    };
    if (secName && activeSections.has(secName)) {
      nodeData.parent = `${programId}:SEC:${secName}`;
    }

    nodeDataList.push(nodeData);
    const clsList = ["routine-node", classified.cssClass];
    if (isEntry) clsList.push("entry-point");
    if (hasTerminal) clsList.push("terminal-node");
    cytoElements.push({
      data: nodeData,
      classes: clsList.join(" "),
    });
  });

  // Populate called_by reverse links across all nodes
  const callersMap = new Map<string, string[]>();
  for (const n of nodeDataList) {
    const fromName = String(n.name || "");
    for (const succ of (n.successors as string[]) || []) {
      const arr = callersMap.get(succ) || [];
      if (!arr.includes(fromName)) arr.push(fromName);
      callersMap.set(succ, arr);
    }
  }
  for (const n of nodeDataList) {
    n.called_by = callersMap.get(String(n.name || "")) || [];
  }

  // Also scan section-level statements (if any) for field references and external calls
  for (const sec of ir.sections || []) {
    const secName = (sec.name || "").toUpperCase();
    const topStmts = sec.statements || [];
    totalStatements += topStmts.length;
    const allStmts: CobolRsStatement[] = [];
    for (const s of topStmts) {
      collectNestedStatements(s, allStmts);
    }
    for (const stmt of allStmts) {
      if (secName) {
        for (const fid of stmt.sourceFieldIds || []) addFieldRef(fid, secName);
        for (const fid of stmt.targetFieldIds || []) addFieldRef(fid, secName);
      }
      const callee = extractStaticCallTarget(stmt);
      if (callee) addBinding(callee);
    }
  }

  return {
    callGraph: {
      graph: {
        program_id: programId,
        nodes: nodeDataList,
        edges: edgeDataList,
      },
      cytoElements,
      canonicalElements: cytoElements,
      clonedElements: [],
      initialEnableCloning: false,
      layoutHeuristics: {},
      initialEnginePreference: "dagre",
    },
    paragraphLocations,
    fieldReferences,
    callBindings,
    totalStatements,
  };
}

function renderDataItemLines(item: CobolRsDataItem, indent: number): string[] {
  const pad = "       " + "  ".repeat(indent);
  const lvl = String(item.level ?? 1).padStart(2, "0");
  const name = item.name || (item.isFiller ? "FILLER" : "UNNAMED");
  const parts = [`${pad}${lvl}  ${name}`];
  if (item.redefines) parts.push(`REDEFINES ${item.redefines}`);
  if (item.pic) parts.push(`PIC ${item.pic}`);
  if (item.usage && item.usage.toUpperCase() !== "DISPLAY") parts.push(item.usage);
  if (item.occursMax !== undefined) {
    const occ =
      item.occursMin !== undefined && item.occursMin !== item.occursMax
        ? `${item.occursMin} TO ${item.occursMax}`
        : String(item.occursMax);
    parts.push(`OCCURS ${occ} TIMES`);
  }
  if (item.value !== undefined && item.value !== "") parts.push(`VALUE ${item.value}`);
  const lines = [`${parts.join(" ")}.`];
  for (const cond of item.conditions88 || []) {
    const vals = (cond.values || []).join(" ");
    lines.push(`${pad}    88  ${cond.name || "COND"} VALUE ${vals}.`);
  }
  for (const child of item.children || []) {
    lines.push(...renderDataItemLines(child, indent + 1));
  }
  return lines;
}

function buildDataDictionary(
  ir: CobolRsIr,
  programId: string,
  sourceName: string,
  paragraphLocations: Record<string, ParagraphLocation>,
  fieldReferences: Map<string, string[]>
): DataDictionaryPayload {
  const rows: DictionaryRow[] = [];
  const sectionsSeen: string[] = [];
  const typesSeen = new Set<string>();
  const rootCopybooks: Record<string, string> = {};
  let totalRedefines = 0;
  let total88s = 0;

  const trackSection = (sec: string) => {
    if (sec && !sectionsSeen.includes(sec)) sectionsSeen.push(sec);
  };

  const walkItems = (
    items: CobolRsDataItem[],
    sectionName: string,
    depth: number,
    inRedefines: boolean,
    rootByteOffset: number | null
  ) => {
    trackSection(sectionName);
    for (const item of items) {
      const children = item.children || [];
      const hasChildren = children.length > 0;
      const isRedefinesRoot = Boolean(item.redefines);
      const memberInRedefines = inRedefines || isRedefinesRoot;
      if (isRedefinesRoot) totalRedefines += 1;

      const conds = (item.conditions88 || []).map((c) => ({
        name: c.name || "",
        values: c.values || [],
      }));
      total88s += conds.length;

      const byteOffset = item.byteOffset ?? 0;
      const byteLength = item.byteLength ?? 0;
      const effectiveRootOffset =
        depth === 0 || rootByteOffset === null ? byteOffset : rootByteOffset;
      const startPos = byteOffset - effectiveRootOffset + 1;
      const endPos = byteLength > 0 ? startPos + byteLength - 1 : startPos;

      const locFile = item.location?.sourceFile;
      const fromCopybook = isCopybookSource(locFile, sourceName);
      const refKey = item.id || item.qualifiedName || item.name || "";
      const refs = fieldReferences.get(refKey) || [];

      if (depth === 0 && (item.level ?? 1) === 1 && fromCopybook && refKey) {
        rootCopybooks[refKey] = renderDataItemLines(item, 0).join("\n");
      }

      if (!hasChildren && item.logicalType) {
        typesSeen.add(item.logicalType);
      }

      rows.push({
        id: item.id,
        level: item.level ?? 1,
        name: item.name || "",
        qualified_name: item.qualifiedName || item.name || "",
        section: sectionName,
        logical_type: item.logicalType || (hasChildren ? "Group" : ""),
        pic: item.pic,
        usage: item.usage,
        byte_offset: byteOffset,
        start_pos: startPos,
        end_pos: endPos,
        byte_length: byteLength,
        depth,
        has_children: hasChildren,
        is_filler: Boolean(item.isFiller),
        occurs_str: formatOccurs(item),
        redefines: item.redefines,
        value: item.value,
        conditions_88: conds.length > 0 ? conds : undefined,
        start_line: item.location?.startLine,
        end_line: item.location?.endLine,
        references: refs,
        is_05_break: item.level === 5,
        child_count: children.length,
        in_redefines: memberInRedefines,
        is_redefines_root: isRedefinesRoot,
        source_file: locFile || sourceName,
        is_from_copybook: fromCopybook,
      });

      if (hasChildren) {
        walkItems(children, sectionName, depth + 1, memberInRedefines, effectiveRootOffset);
      }
    }
  };

  const dd = ir.dataDictionary;
  if (dd?.fileSection) {
    for (const fd of dd.fileSection) {
      if (fd.records && fd.records.length > 0) {
        const secLabel = fd.name ? `FILE (${fd.name})` : "FILE SECTION";
        walkItems(fd.records, secLabel, 0, false, null);
      }
    }
  }
  if (dd?.workingStorageSection?.length) {
    walkItems(dd.workingStorageSection, "WORKING-STORAGE", 0, false, null);
  }
  if (dd?.localStorageSection?.length) {
    walkItems(dd.localStorageSection, "LOCAL-STORAGE", 0, false, null);
  }
  if (dd?.linkageSection?.length) {
    walkItems(dd.linkageSection, "LINKAGE", 0, false, null);
  }

  return {
    program_id: programId,
    summary: {
      total_fields: rows.length,
      ws_bytes: dd?.workingStorageBytes ?? 0,
      total_redefines: totalRedefines,
      total_88s: total88s,
    },
    dictionary_rows: rows,
    available_sections: sectionsSeen,
    available_types: Array.from(typesSeen).sort(),
    paragraph_locations: paragraphLocations,
    root_copybooks: rootCopybooks,
  };
}

export function adaptIrToUnitPayload(
  irJson: string | CobolRsIr,
  sourceText: string,
  sourceName: string
): AdaptedIrResult {
  const ir: CobolRsIr =
    typeof irJson === "string" ? (JSON.parse(irJson) as CobolRsIr) : irJson;

  const fallbackId = basename(sourceName).replace(/\.[^.]+$/, "") || "PROGRAM";
  const programId = (ir.programId || fallbackId).toUpperCase();

  const {
    callGraph,
    paragraphLocations,
    fieldReferences,
    callBindings,
    totalStatements,
  } = buildCallGraphAndBindings(ir, programId);

  const dataDictionary = buildDataDictionary(
    ir,
    programId,
    sourceName,
    paragraphLocations,
    fieldReferences
  );

  const totalParagraphs = (ir.paragraphs || []).length;

  const encodedId = encodeURIComponent(programId);
  const programEntry: ProgramEntry = {
    program_id: programId,
    status: "SUCCESS",
    total_paragraphs: totalParagraphs,
    total_statements: totalStatements,
    artifacts: {
      unit_data: `data/${programId}.js`,
      call_graph: `#program=${encodedId}&tab=call_graph`,
      source: `#program=${encodedId}&tab=source`,
      data_dictionary: `#program=${encodedId}&tab=data_dictionary`,
    },
  };

  const unitPayload: UnitPayload = {
    unit_type: "program",
    program_id: programId,
    source: sourceText,
    call_graph: callGraph,
    data_dictionary: dataDictionary,
  };

  return {
    programEntry,
    unitPayload,
    callBindings,
  };
}
