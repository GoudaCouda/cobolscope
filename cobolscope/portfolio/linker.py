"""
cobolscope.portfolio.linker
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Mainframe Cross-Reference Linker.
Correlates JCL batch execution pipelines with COBOL programs, matching:
1. JCL EXEC PGM=<NAME> (and resolved IKJEFT01 SYSTSIN) <-> COBOL PROGRAM-ID <NAME>
2. JCL DD <NAME> DSN=<DSN> (with GDG base normalization) <-> COBOL SELECT/FD 01 records
3. Standard Utility Steps (SORT/DFSORT/ICEMAN/SYNCSORT/IEBGENER/IDCAMS) dataset handoffs
4. Cross-Job producer-to-consumer record field lineage via byte-interval overlap
5. Inter-Program CALL ... USING <-> PROCEDURE DIVISION USING ordinal bindings
6. Cross-Program shared copybook and canonical copybook_field_id inverted indices.
"""

from __future__ import annotations

from collections import deque
import re
from typing import Dict, List, Optional, Sequence, Set, Tuple

from cobolscope.models.data import DataField, FileControlEntry, FileDescriptionEntry
from cobolscope.models.jcl import DatasetIOType, JclDdStatementNode, JclJobModel, JclStepNode, split_gdg_dsn
from cobolscope.models.program import ProgramModel
from cobolscope.models.statements import AnyStatementNode, CallStatementNode, UsingParameterBinding
from cobolscope.models.subsystems import Db2TableDeclaration
from .models import (
    CallParameterBinding,
    CopybookFieldInstance,
    CopybookUsageSummary,
    DataStoreFieldFlowEdge,
    DataStoreLineageNode,
    DatasetFieldFlowEdge,
    DatasetLineageNode,
    DatasetReference,
    JobStepInvocation,
    PortfolioModel,
    PortfolioSummary,
    ProgramCallBinding,
    ProgramFileMapping,
    ProgramJclBinding,
    UtilityDatasetBridge,
)

# Mainframe device prefixes commonly prepended in ASSIGN TO clauses
# e.g. "SELECT MYFILE ASSIGN TO UT-S-INPUT01" -> "INPUT01"
_RE_ASSIGN_CLEAN = re.compile(r"^(?:(?:UT|DA|UR|SQ)-(?:S|D|I|R)-)?(.+)$", re.IGNORECASE)

_UTILITY_PROGRAMS = {
    "SORT", "DFSORT", "ICEMAN", "SYNCSORT", "IEBGENER", "IDCAMS",
}

_UTILITY_IGNORE_DDS = {
    "STEPLIB", "JOBLIB", "SYSOUT", "SYSUDUMP", "SYSABEND",
    "CEEDUMP", "SYSPRINT", "SYSLIST", "SORTMSG", "SYSDBOUT",
}

_SYSTEM_LIBRARY_DDS = {"STEPLIB", "JOBLIB", "SYSLIB", "SORTLIB", "DFSRESLB"}

_UTILITY_INPUT_DDS = {"SORTIN", "SYSUT1", "INDD", "INFILE", "IJSYSIN"}
_UTILITY_OUTPUT_DDS = {"SORTOUT", "SYSUT2", "OUTDD", "OUTFILE", "OUTFIL", "IJSYSOU"}
_UTILITY_CTRL_DDS = {"SYSIN", "TOOLIN", "DFSPARM"}


def clean_assign_to(assign_to: Optional[str]) -> str:
    """Strips mainframe device qualifiers and quotes from COBOL ASSIGN TO names."""
    if not assign_to:
        return ""
    val = assign_to.strip().strip("'\"").strip().upper()
    match = _RE_ASSIGN_CLEAN.match(val)
    if match:
        return match.group(1).strip()
    return val


def _resolve_fd_for_select(
    prog: ProgramModel,
    fc: FileControlEntry,
) -> Optional[FileDescriptionEntry]:
    """Finds the FileDescriptionEntry matching a FileControlEntry via select_name, fd.name, or assign_to."""
    sel_up = (fc.select_name or "").upper().strip()
    assign_up = clean_assign_to(fc.assign_to)
    fds = prog.data_dictionary.file_section if prog.data_dictionary else []
    for fd in fds:
        fd_sel = (fd.select_name or "").upper().strip()
        fd_name = (fd.name or "").upper().strip()
        if sel_up and (fd_sel == sel_up or fd_name == sel_up):
            return fd
    if assign_up:
        for fd in fds:
            if clean_assign_to(fd.assign_to) == assign_up:
                return fd
    return None


def _is_filler_field(field: DataField) -> bool:
    return bool(field.is_filler or (field.name or "").upper().strip() == "FILLER")


def _collect_record_leaves(rec: DataField) -> List[Tuple[DataField, int]]:
    """
    Returns elementary (leaf) fields for a record with byte offsets relative to rec.
    Skips synthetic Level-66 RENAMES and ignores pure FILLER items when named leaves exist.
    """
    if rec.level == 66 or rec.renames_from is not None:
        return []
    if not rec.children:
        return [(rec, 0)]

    all_leaves: List[Tuple[DataField, int]] = []
    origin = rec.byte_offset

    def _walk(node: DataField) -> None:
        if node.level == 66 or node.renames_from is not None:
            return
        if not node.children:
            rel = node.byte_offset - origin if node.byte_offset >= origin else node.relative_offset
            all_leaves.append((node, max(rel, 0)))
            return
        for child in node.children:
            _walk(child)

    _walk(rec)
    named_leaves = [(f, rel) for f, rel in all_leaves if not _is_filler_field(f)]
    return named_leaves if named_leaves else all_leaves


def _collect_utility_bridges(
    job: JclJobModel,
    step: JclStepNode,
    utility_prog: str,
) -> List[UtilityDatasetBridge]:
    """Detects input-to-output dataset copies/sorts performed by a standard utility step."""
    inputs: List[JclDdStatementNode] = []
    outputs: List[JclDdStatementNode] = []
    ctrl_parts: List[str] = []

    last_named_dd = ""
    for dd in step.dd_statements:
        raw_dd_up = dd.dd_name.upper().strip()
        if not dd.is_concatenation and raw_dd_up != "CONCAT":
            last_named_dd = raw_dd_up
        dd_up = last_named_dd if dd.is_concatenation else raw_dd_up
        if dd_up in _UTILITY_CTRL_DDS and dd.sysin_data:
            ctrl_parts.append(dd.sysin_data.strip())
            continue
        if not dd.dsn or dd.io_type == DatasetIOType.SCRATCH or dd_up in _UTILITY_IGNORE_DDS:
            continue

        eff_dir = dd.effective_direction
        if dd_up in _UTILITY_INPUT_DDS or dd_up.startswith("SORTIN"):
            inputs.append(dd)
        elif dd_up in _UTILITY_OUTPUT_DDS or dd_up.startswith("SORTOUT"):
            outputs.append(dd)
        elif dd_up not in _UTILITY_CTRL_DDS:
            if eff_dir in (DatasetIOType.OUTPUT, DatasetIOType.INOUT):
                outputs.append(dd)
            elif eff_dir == DatasetIOType.INPUT:
                inputs.append(dd)

    if not inputs or not outputs:
        return []

    ctrl_text = "\n".join(ctrl_parts) if ctrl_parts else None
    bridges: List[UtilityDatasetBridge] = []
    for in_dd in inputs:
        in_dsn = (in_dd.dsn or "").upper().strip()
        in_base = (in_dd.base_dsn or split_gdg_dsn(in_dsn)[0] or in_dsn).upper().strip()
        for out_dd in outputs:
            out_dsn = (out_dd.dsn or "").upper().strip()
            out_base = (out_dd.base_dsn or split_gdg_dsn(out_dsn)[0] or out_dsn).upper().strip()
            bridges.append(UtilityDatasetBridge(
                job_name=job.job_name,
                step_name=step.name,
                utility_program=utility_prog,
                input_dd=in_dd.dd_name,
                input_dsn=in_dsn,
                input_base_dsn=in_base,
                output_dd=out_dd.dd_name,
                output_dsn=out_dsn,
                output_base_dsn=out_base,
                control_cards=ctrl_text,
            ))
    return bridges


def _collect_reachable_consumers(
    start_base_dsn: str,
    lineage: Dict[str, DatasetLineageNode],
    bridges_by_input: Dict[str, List[UtilityDatasetBridge]],
) -> List[Tuple[str, DatasetReference, List[str]]]:
    """
    Returns (consumer_base_dsn, consumer_ref, via_utility_steps) reachable from start_base_dsn
    either directly or transitively across standard utility steps.
    """
    results: List[Tuple[str, DatasetReference, List[str]]] = []
    start_node = lineage.get(start_base_dsn)
    if not start_node:
        return results

    for cref in start_node.consumers:
        results.append((start_base_dsn, cref, []))

    visited: Set[str] = {start_base_dsn}
    queue: deque[Tuple[str, List[str]]] = deque([(start_base_dsn, [])])
    while queue:
        curr_dsn, path = queue.popleft()
        for bridge in bridges_by_input.get(curr_dsn, []):
            next_dsn = bridge.output_base_dsn
            step_label = f"{bridge.job_name}.{bridge.step_name}({bridge.utility_program})"
            next_path = [*path, step_label]
            next_node = lineage.get(next_dsn)
            if next_node:
                for cref in next_node.consumers:
                    results.append((next_dsn, cref, next_path))
            if next_dsn not in visited:
                visited.add(next_dsn)
                queue.append((next_dsn, next_path))

    return results


def _collect_upstream_ws_fields(
    prog: ProgramModel,
    rec: DataField,
    leaf: DataField,
    rel_offset: int,
) -> List[str]:
    """Finds Program-local source field IDs feeding into an FD record leaf."""
    if not leaf.id:
        return []
    seen: List[str] = []

    def _add(fid: str) -> None:
        if fid and fid not in seen:
            seen.append(fid)

    for edge in prog.get_field_dataflow(leaf.id).incoming:
        _add(edge.source_field_id)

    if not seen and rec.id and rec.id != leaf.id:
        leaf_end = rel_offset + max(leaf.byte_length, 0)
        for edge in prog.get_field_dataflow(rec.id).incoming:
            src_f = prog.get_field_by_id(edge.source_field_id)
            if not src_f:
                continue
            if not src_f.children:
                _add(edge.source_field_id)
                continue
            src_origin = src_f.byte_offset
            for child, c_rel in _collect_record_leaves(src_f):
                c_rel_eff = child.byte_offset - src_origin if child.byte_offset >= src_origin else c_rel
                c_end = c_rel_eff + max(child.byte_length, 0)
                if child.id and max(rel_offset, c_rel_eff) < min(leaf_end, c_end):
                    _add(child.id)
    return seen


def _collect_downstream_ws_fields(
    prog: ProgramModel,
    rec: DataField,
    leaf: DataField,
    rel_offset: int,
) -> List[str]:
    """Finds Program-local target field IDs fed by an FD record leaf."""
    if not leaf.id:
        return []
    seen: List[str] = []

    def _add(fid: str) -> None:
        if fid and fid not in seen:
            seen.append(fid)

    for edge in prog.get_field_dataflow(leaf.id).outgoing:
        _add(edge.target_field_id)

    if not seen and rec.id and rec.id != leaf.id:
        leaf_end = rel_offset + max(leaf.byte_length, 0)
        for edge in prog.get_field_dataflow(rec.id).outgoing:
            tgt_f = prog.get_field_by_id(edge.target_field_id)
            if not tgt_f:
                continue
            if not tgt_f.children:
                _add(edge.target_field_id)
                continue
            tgt_origin = tgt_f.byte_offset
            for child, c_rel in _collect_record_leaves(tgt_f):
                c_rel_eff = child.byte_offset - tgt_origin if child.byte_offset >= tgt_origin else c_rel
                c_end = c_rel_eff + max(child.byte_length, 0)
                if child.id and max(rel_offset, c_rel_eff) < min(leaf_end, c_end):
                    _add(child.id)
    return seen


def _project_dataset_field_flows(
    programs_map: Dict[str, ProgramModel],
    lineage: Dict[str, DatasetLineageNode],
    utility_bridges: List[UtilityDatasetBridge],
) -> int:
    """Projects cross-Program byte-interval field lineage across shared and utility-bridged datasets."""
    bridges_by_input: Dict[str, List[UtilityDatasetBridge]] = {}
    for bridge in utility_bridges:
        bridges_by_input.setdefault(bridge.input_base_dsn, []).append(bridge)

    seen_edges: Set[Tuple[str, str, str, str, str, str, str, str]] = set()
    total_edges = 0

    for base_dsn, node in lineage.items():
        if not node.producers:
            continue
        reachable = _collect_reachable_consumers(base_dsn, lineage, bridges_by_input)
        if not reachable:
            continue

        for prod_ref in node.producers:
            if not prod_ref.program_id or not prod_ref.record_field_ids:
                continue
            prod_prog = programs_map.get(prod_ref.program_id.upper().strip())
            if not prod_prog:
                continue

            prod_records = [
                f for fid in prod_ref.record_field_ids
                if (f := prod_prog.get_field_by_id(fid)) is not None
            ]
            if not prod_records:
                continue

            for cons_base_dsn, cons_ref, via_steps in reachable:
                if not cons_ref.program_id or not cons_ref.record_field_ids:
                    continue
                if (
                    cons_ref.job_name == prod_ref.job_name
                    and cons_ref.step_name == prod_ref.step_name
                    and cons_ref.dd_name == prod_ref.dd_name
                    and not via_steps
                ):
                    continue

                cons_prog = programs_map.get(cons_ref.program_id.upper().strip())
                if not cons_prog:
                    continue

                cons_records = [
                    f for fid in cons_ref.record_field_ids
                    if (f := cons_prog.get_field_by_id(fid)) is not None
                ]
                if not cons_records:
                    continue

                for p_rec in prod_records:
                    p_rec_id = p_rec.id or p_rec.name
                    p_leaves = _collect_record_leaves(p_rec)
                    for p_leaf, p_rel in p_leaves:
                        if not p_leaf.id or p_leaf.byte_length <= 0:
                            continue
                        p_end = p_rel + p_leaf.byte_length
                        upstream_ids = _collect_upstream_ws_fields(prod_prog, p_rec, p_leaf, p_rel)

                        for c_rec in cons_records:
                            c_rec_id = c_rec.id or c_rec.name
                            c_leaves = _collect_record_leaves(c_rec)
                            for c_leaf, c_rel in c_leaves:
                                if not c_leaf.id or c_leaf.byte_length <= 0:
                                    continue
                                c_end = c_rel + c_leaf.byte_length
                                ov_start = max(p_rel, c_rel)
                                ov_end = min(p_end, c_end)
                                if ov_start >= ov_end:
                                    continue

                                exact_match = p_rel == c_rel and p_leaf.byte_length == c_leaf.byte_length
                                match_kind = "EXACT_OFFSET_MATCH" if exact_match else "PARTIAL_OVERLAP_SLICE"
                                downstream_ids = _collect_downstream_ws_fields(cons_prog, c_rec, c_leaf, c_rel)

                                edge_key = (
                                    base_dsn,
                                    cons_base_dsn,
                                    prod_ref.job_name,
                                    prod_ref.step_name,
                                    p_leaf.id,
                                    cons_ref.job_name,
                                    cons_ref.step_name,
                                    c_leaf.id,
                                )
                                if edge_key in seen_edges:
                                    continue
                                seen_edges.add(edge_key)

                                edge = DatasetFieldFlowEdge(
                                    dataset_dsn=prod_ref.dsn or base_dsn,
                                    consumer_dataset_dsn=cons_ref.dsn or cons_base_dsn,
                                    via_utility_steps=list(via_steps),
                                    producer_job=prod_ref.job_name,
                                    producer_step=prod_ref.step_name,
                                    producer_program=prod_prog.program_id,
                                    producer_record_id=p_rec_id,
                                    producer_field_id=p_leaf.id,
                                    producer_field_name=p_leaf.name,
                                    producer_pic=p_leaf.pic,
                                    producer_upstream_field_ids=upstream_ids,
                                    consumer_job=cons_ref.job_name,
                                    consumer_step=cons_ref.step_name,
                                    consumer_program=cons_prog.program_id,
                                    consumer_record_id=c_rec_id,
                                    consumer_field_id=c_leaf.id,
                                    consumer_field_name=c_leaf.name,
                                    consumer_pic=c_leaf.pic,
                                    consumer_downstream_field_ids=downstream_ids,
                                    relative_offset=ov_start,
                                    byte_length=ov_end - ov_start,
                                    match_kind=match_kind,
                                    length_mismatch=p_leaf.byte_length != c_leaf.byte_length,
                                )
                                node.field_flows.append(edge)
                                if cons_base_dsn != base_dsn and cons_base_dsn in lineage:
                                    lineage[cons_base_dsn].field_flows.append(edge)
                                total_edges += 1

    return total_edges


def _iter_program_statements(prog: ProgramModel) -> List[Tuple[Optional[str], AnyStatementNode]]:
    """Yields (container_name, stmt) pairs across all sections and paragraphs of a Program."""
    collected: List[Tuple[Optional[str], AnyStatementNode]] = []

    for sec in prog.sections:
        for stmt in sec.statements:
            for sub in stmt.walk_tree():
                collected.append((f"SECTION:{sec.name}", sub))

    for para in prog.paragraphs:
        for stmt in para.statements:
            for sub in stmt.walk_tree():
                collected.append((para.name, sub))

    return collected


def _collect_program_mutated_fields(prog: ProgramModel) -> Set[str]:
    """Collects all field IDs modified inside a Program's Procedure Division."""
    mutated: Set[str] = set()
    for _, stmt in _iter_program_statements(prog):
        if stmt.type == "CALL":
            for arg_fid in stmt.target_field_ids:
                if arg_fid:
                    mutated.add(arg_fid)
            continue
        for tid in getattr(stmt, "target_field_ids", None) or []:
            if tid:
                mutated.add(tid)
                for edge in prog.get_field_dataflow(tid).incoming:
                    mutated.add(edge.target_field_id)
    for field in prog.iter_fields():
        if not field.id:
            continue
        domain = prog.get_field_value_domain(field.id)
        if domain.assigned_literals:
            mutated.add(field.id)
        if prog.get_field_dataflow(field.id).incoming:
            mutated.add(field.id)
    return mutated


def _resolve_call_target(
    caller: ProgramModel,
    raw_program: str,
    programs_map: Dict[str, ProgramModel],
) -> Tuple[str, bool]:
    """Resolves CALL target name and whether the CALL is dynamic (variable-dispatched)."""
    raw = (raw_program or "").strip()
    is_quoted = (len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'))
    cleaned = raw.strip("'\"").strip().upper()
    if is_quoted or cleaned in programs_map:
        return cleaned, False

    target_field = caller.find_field(cleaned)
    if not target_field:
        return cleaned, False

    # Best-effort static value-domain resolution for dynamic CALL variable
    domain = caller.get_field_value_domain(target_field.id or target_field.name)
    candidates: List[str] = []
    if domain.initial_value:
        candidates.append(domain.initial_value.strip("'\"").strip().upper())
    for lit in domain.assigned_literals:
        val = lit.strip("'\"").strip().upper()
        if val not in candidates:
            candidates.append(val)
    for cand in candidates:
        if cand in programs_map:
            return cand, True
    return cleaned, True


def _resolve_call_arguments(
    caller: ProgramModel,
    call_stmt: CallStatementNode,
) -> List[UsingParameterBinding]:
    if call_stmt.call_arguments:
        return list(call_stmt.call_arguments)
    args: List[UsingParameterBinding] = []
    for idx, arg_text in enumerate(call_stmt.using_parameters):
        clean_name = arg_text.strip()
        field = caller.find_field(clean_name) if clean_name else None
        args.append(UsingParameterBinding(
            ordinal=idx,
            name=clean_name,
            field_id=field.id if field else None,
            mode="BY_REFERENCE",
        ))
    return args


def _build_call_bindings(programs_map: Dict[str, ProgramModel]) -> List[ProgramCallBinding]:
    """Correlates CALL ... USING arguments to callee PROCEDURE DIVISION USING parameter ordinals."""
    mutated_cache: Dict[str, Set[str]] = {}

    def _is_callee_param_modified(callee: ProgramModel, callee_fid: Optional[str]) -> bool:
        if not callee_fid:
            return False
        pid = callee.program_id.upper().strip()
        mut_set = mutated_cache.get(pid)
        if mut_set is None:
            mut_set = _collect_program_mutated_fields(callee)
            mutated_cache[pid] = mut_set
        if callee_fid in mut_set:
            return True
        for alias in callee.get_memory_aliases(callee_fid):
            if alias.field_id in mut_set and alias.kind.value != "SIBLING_OFFSET_SHIFT":
                return True
        return False

    bindings: List[ProgramCallBinding] = []
    for caller_id, caller in programs_map.items():
        for container_name, stmt in _iter_program_statements(caller):
            if not isinstance(stmt, CallStatementNode):
                continue
            callee_id, is_dynamic = _resolve_call_target(caller, stmt.program, programs_map)
            if not callee_id:
                continue
            callee = programs_map.get(callee_id)
            caller_args = _resolve_call_arguments(caller, stmt)
            callee_params = list(callee.using_parameters) if callee else []

            max_len = max(len(caller_args), len(callee_params))
            param_bindings: List[CallParameterBinding] = []

            for ordinal in range(max_len):
                arg = caller_args[ordinal] if ordinal < len(caller_args) else None
                parm = callee_params[ordinal] if ordinal < len(callee_params) else None

                caller_field = None
                if arg:
                    caller_field = (
                        caller.get_field_by_id(arg.field_id) if arg.field_id else None
                    ) or (caller.find_field(arg.name) if arg.name else None)

                callee_field = None
                if callee and parm:
                    callee_field = (
                        callee.get_field_by_id(parm.field_id) if parm.field_id else None
                    ) or (callee.find_field(parm.name) if parm.name else None)

                mode = (
                    (arg.mode if arg and arg.mode else None)
                    or (parm.mode if parm and parm.mode else None)
                    or "BY_REFERENCE"
                ).upper()
                caller_len = caller_field.byte_length if caller_field else None
                callee_len = callee_field.byte_length if callee_field else None
                callee_fid = callee_field.id if callee_field else (parm.field_id if parm else None)

                modifies_param = bool(callee and _is_callee_param_modified(callee, callee_fid))
                has_return_flow = mode == "BY_REFERENCE" and modifies_param
                length_mismatch = (
                    caller_len is not None
                    and callee_len is not None
                    and caller_len != callee_len
                )
                truncation_risk = bool(
                    length_mismatch
                    and caller_len is not None
                    and callee_len is not None
                    and (caller_len > callee_len or (has_return_flow and callee_len > caller_len))
                )

                param_bindings.append(CallParameterBinding(
                    ordinal=ordinal,
                    mode=mode,
                    caller_field_id=caller_field.id if caller_field else (arg.field_id if arg else None),
                    caller_field_name=(caller_field.name if caller_field else (arg.name if arg else "")),
                    caller_byte_length=caller_len,
                    caller_pic=caller_field.pic if caller_field else None,
                    callee_field_id=callee_fid,
                    callee_field_name=(callee_field.name if callee_field else (parm.name if parm else None)),
                    callee_byte_length=callee_len,
                    callee_pic=callee_field.pic if callee_field else None,
                    callee_modifies_parameter=modifies_param,
                    has_return_flow=has_return_flow,
                    length_mismatch=length_mismatch,
                    truncation_risk=truncation_risk,
                ))

            count_mismatch = bool(callee is not None and len(caller_args) != len(callee_params))
            bindings.append(ProgramCallBinding(
                caller_program_id=caller_id,
                caller_paragraph=container_name,
                callee_program_id=callee_id,
                is_dynamic=is_dynamic,
                is_resolved=callee is not None,
                parameter_count_mismatch=count_mismatch,
                parameter_bindings=param_bindings,
            ))

    return bindings


def _build_copybook_indices(
    programs_map: Dict[str, ProgramModel],
) -> Tuple[Dict[str, CopybookUsageSummary], Dict[str, List[CopybookFieldInstance]]]:
    """Builds cross-Program inverted indices by copybook name and canonical copybook_field_id."""
    usages: Dict[str, CopybookUsageSummary] = {}
    field_index: Dict[str, List[CopybookFieldInstance]] = {}

    def _walk_fields(prog_id: str, section_name: str, fields: Sequence[DataField]) -> None:
        for field in fields:
            cb_fid = field.copybook_field_id
            if cb_fid:
                cb_fid_key = cb_fid.upper().strip()
                cb_name = cb_fid_key.split(":", 1)[0].strip() if ":" in cb_fid_key else cb_fid_key
                instance = CopybookFieldInstance(
                    copybook_name=cb_name,
                    copybook_field_id=cb_fid_key,
                    program_id=prog_id,
                    field_id=field.id or field.name,
                    field_name=field.name,
                    qualified_name=field.qualified_name,
                    section=section_name,
                    level=field.level,
                    pic=field.pic,
                    usage=field.usage,
                    byte_offset=field.byte_offset,
                    relative_offset=field.relative_offset,
                    byte_length=field.byte_length,
                )
                summary = usages.setdefault(cb_name, CopybookUsageSummary(copybook_name=cb_name))
                if prog_id not in summary.programs:
                    summary.programs.append(prog_id)
                summary.field_instances.append(instance)
                field_index.setdefault(cb_fid_key, []).append(instance)

            if field.children:
                _walk_fields(prog_id, section_name, field.children)

    for pid, prog in programs_map.items():
        dd = prog.data_dictionary
        if not dd:
            continue
        _walk_fields(pid, "WORKING_STORAGE", dd.working_storage_section)
        _walk_fields(pid, "LOCAL_STORAGE", dd.local_storage_section)
        _walk_fields(pid, "LINKAGE", dd.linkage_section)
        for fd in dd.file_section:
            _walk_fields(pid, f"FILE:{fd.name or fd.select_name or 'FD'}", fd.records)

    return usages, field_index


def _build_datastore_lineage(
    programs_map: Dict[str, ProgramModel],
) -> Tuple[Dict[str, DataStoreLineageNode], int]:
    """Aggregates uniform DB2 and Adabas accesses across the Portfolio and projects column/field flows."""
    # Pre-index unambiguous DB2 qualified table names (e.g., CUSTOMER -> BANK.CUSTOMER)
    short_to_qualified: Dict[str, Set[str]] = {}
    table_decls: Dict[str, Db2TableDeclaration] = {}
    for prog in programs_map.values():
        for tbl in prog.get_db2_tables():
            short_to_qualified.setdefault(tbl.table_name, set()).add(tbl.qualified_name)
            table_decls.setdefault(f"DB2:{tbl.qualified_name}", tbl)

    unambiguous_db2_names: Dict[str, str] = {
        short: next(iter(qset))
        for short, qset in short_to_qualified.items()
        if len(qset) == 1
    }

    nodes: Dict[str, DataStoreLineageNode] = {}
    total_accesses = 0
    writer_ops = {"INSERT", "UPDATE", "DELETE"}

    for prog in programs_map.values():
        for acc in prog.get_datastore_accesses():
            total_accesses += 1
            store_name = acc.store_name
            store_key = acc.store_key
            if acc.store_type == "DB2":
                store_name = unambiguous_db2_names.get(acc.store_name, acc.store_name)
                store_key = f"DB2:{store_name}"

            node = nodes.get(store_key)
            if node is None:
                node = DataStoreLineageNode(
                    store_key=store_key,
                    store_type=acc.store_type,
                    store_name=store_name,
                    table_declaration=table_decls.get(store_key),
                )
                nodes[store_key] = node

            norm_acc = acc if acc.store_key == store_key else acc.model_copy(
                update={"store_name": store_name, "store_key": store_key}
            )
            if norm_acc.operation.upper() in writer_ops:
                node.writers.append(norm_acc)
            else:
                node.readers.append(norm_acc)

    # Project cross-Program column/field lineage from writers to readers on each datastore
    seen_flows: Set[Tuple[str, str, str, str, str, str, str, str]] = set()
    for node in nodes.values():
        for writer in node.writers:
            write_bindings = [b for b in writer.field_bindings if b.direction == "COBOL_TO_STORE"]
            if not write_bindings:
                continue
            for reader in node.readers:
                if reader.program_id == writer.program_id:
                    continue
                read_bindings = [b for b in reader.field_bindings if b.direction == "STORE_TO_COBOL"]
                for wb in write_bindings:
                    for rb in read_bindings:
                        if wb.store_field != rb.store_field:
                            continue
                        fkey = (
                            node.store_key,
                            wb.store_field,
                            writer.program_id,
                            writer.operation,
                            wb.cobol_field_id or wb.cobol_field_name,
                            reader.program_id,
                            reader.operation,
                            rb.cobol_field_id or rb.cobol_field_name,
                        )
                        if fkey in seen_flows:
                            continue
                        seen_flows.add(fkey)
                        len_mismatch = bool(
                            wb.cobol_byte_length is not None
                            and rb.cobol_byte_length is not None
                            and wb.cobol_byte_length != rb.cobol_byte_length
                        )
                        node.field_flows.append(DataStoreFieldFlowEdge(
                            store_key=node.store_key,
                            store_type=node.store_type,
                            store_name=node.store_name,
                            store_field=wb.store_field,
                            writer_program=writer.program_id,
                            writer_paragraph=writer.paragraph_name,
                            writer_operation=writer.operation,
                            writer_field_id=wb.cobol_field_id,
                            writer_field_name=wb.cobol_field_name,
                            reader_program=reader.program_id,
                            reader_paragraph=reader.paragraph_name,
                            reader_operation=reader.operation,
                            reader_field_id=rb.cobol_field_id,
                            reader_field_name=rb.cobol_field_name,
                            length_mismatch=len_mismatch,
                        ))

    return nodes, total_accesses


def link_portfolio(
    programs: Sequence[ProgramModel],
    jobs: Sequence[JclJobModel],
) -> PortfolioModel:
    """
    Links a collection of COBOL programs and JCL batch jobs into a unified
    PortfolioModel with resolved execution paths, dataset-to-record-to-field lineage,
    inter-program call parameter bindings, and shared copybook indices.
    """
    programs_map: Dict[str, ProgramModel] = {}
    for p in programs:
        pid = (p.program_id or "").upper().strip()
        if pid:
            programs_map[pid] = p

    jobs_map: Dict[str, JclJobModel] = {}
    for j in jobs:
        jname = (j.job_name or "").upper().strip()
        if jname:
            jobs_map[jname] = j

    bindings: Dict[str, ProgramJclBinding] = {
        pid: ProgramJclBinding(program_id=pid) for pid in programs_map
    }
    lineage: Dict[str, DatasetLineageNode] = {}
    utility_bridges: List[UtilityDatasetBridge] = []

    total_steps = 0
    all_datasets: Set[str] = set()

    # 1. Walk JCL jobs and link steps to programs, FD records, utility handoffs, and datasets
    for job in jobs_map.values():
        for step in job.steps:
            total_steps += 1
            target_prog = (step.target or "").upper().strip()
            # If target didn't match directly, check if resolved actual_program exists (e.g. TSO IKJEFT01)
            if target_prog not in programs_map and step.actual_program:
                act = step.actual_program.upper().strip()
                if act in programs_map:
                    target_prog = act

            is_linked = target_prog in programs_map
            prog = programs_map.get(target_prog)

            if is_linked:
                binding = bindings[target_prog]
                binding.invoked_by.append(JobStepInvocation(
                    job_name=job.job_name,
                    step_name=step.name,
                    parm=step.parm or "",
                    cond=step.cond or "",
                    proc_name=step.proc_name,
                    db2_plan=step.db2_plan,
                ))

            # Collect DD statements and bind against COBOL SELECT / FD records
            last_named_dd = ""
            for dd in step.dd_statements:
                raw_dd_up = dd.dd_name.upper().strip()
                if not dd.is_concatenation and raw_dd_up != "CONCAT":
                    last_named_dd = raw_dd_up
                effective_dd = last_named_dd if dd.is_concatenation else raw_dd_up

                dsn = dd.dsn
                if not dsn:
                    continue

                if effective_dd in _SYSTEM_LIBRARY_DDS:
                    continue

                # Non-persistent/non-dataset allocations (SCRATCH, DUMMY/NULLFILE, INLINE, SYSOUT)
                if dd.io_type in (
                    DatasetIOType.SCRATCH,
                    DatasetIOType.DUMMY,
                    DatasetIOType.INLINE,
                    DatasetIOType.SYSOUT,
                ):
                    continue

                dsn_clean = dsn.upper().strip()
                base_dsn = (dd.base_dsn or split_gdg_dsn(dsn_clean)[0] or dsn_clean).upper().strip()
                if base_dsn in ("NULLFILE", "DUMMY"):
                    continue
                gdg_gen = dd.gdg_generation
                if gdg_gen is None and base_dsn != dsn_clean:
                    _, gdg_gen = split_gdg_dsn(dsn_clean)

                eff_dir = dd.effective_direction
                if eff_dir == DatasetIOType.DELETE and base_dsn not in lineage:
                    continue

                all_datasets.add(base_dsn)

                node = lineage.get(base_dsn)
                if node is None:
                    node = DatasetLineageNode(
                        dsn=base_dsn,
                        is_temporary=bool(
                            base_dsn.startswith("&")
                            or base_dsn.startswith("*.")
                            or dd.io_type == DatasetIOType.TEMPORARY
                            or dd.is_temporary
                        ),
                    )
                    lineage[base_dsn] = node
                if dsn_clean not in node.observed_dsns:
                    node.observed_dsns.append(dsn_clean)

                matched_select: Optional[str] = None
                matched_fd_name: Optional[str] = None
                matched_rec_ids: List[str] = []

                if prog and prog.file_control:
                    dd_up = dd.dd_name.upper().strip()
                    for fc in prog.file_control:
                        fc_assign = clean_assign_to(fc.assign_to)
                        if fc_assign and fc_assign == dd_up:
                            fd = _resolve_fd_for_select(prog, fc)
                            rec_ids = [r.id for r in fd.records if r.id] if fd else []
                            rec_names = [r.name for r in fd.records] if fd else []
                            fd_name = (fd.name or fd.select_name) if fd else None

                            if matched_select is None:
                                matched_select = fc.select_name
                                matched_fd_name = fd_name
                                matched_rec_ids = rec_ids

                            bindings[target_prog].file_mappings.append(ProgramFileMapping(
                                select_name=fc.select_name,
                                assign_to=fc.assign_to or fc_assign,
                                dd_name=dd.dd_name,
                                dsn=dsn_clean,
                                base_dsn=base_dsn,
                                gdg_generation=gdg_gen,
                                job_name=job.job_name,
                                step_name=step.name,
                                io_type=dd.io_type,
                                fd_name=fd_name,
                                record_field_ids=rec_ids,
                                record_names=rec_names,
                            ))

                ref = DatasetReference(
                    job_name=job.job_name,
                    step_name=step.name,
                    program_id=target_prog if is_linked else None,
                    step_target=target_prog or None,
                    dd_name=dd.dd_name,
                    dsn=dsn_clean,
                    base_dsn=base_dsn,
                    gdg_generation=gdg_gen,
                    disp=dd.disp,
                    io_type=dd.io_type,
                    select_name=matched_select,
                    fd_name=matched_fd_name,
                    record_field_ids=matched_rec_ids,
                )

                if eff_dir in (DatasetIOType.OUTPUT, DatasetIOType.INOUT):
                    node.producers.append(ref)
                elif eff_dir == DatasetIOType.INPUT:
                    node.consumers.append(ref)

            # Bridge standard utility step inputs -> outputs (SORT/IEBGENER/IDCAMS)
            if not is_linked and target_prog in _UTILITY_PROGRAMS:
                step_bridges = _collect_utility_bridges(job, step, target_prog)
                for bridge in step_bridges:
                    utility_bridges.append(bridge)
                    if bridge.input_base_dsn in lineage:
                        lineage[bridge.input_base_dsn].utility_bridges.append(bridge)
                    if (
                        bridge.output_base_dsn != bridge.input_base_dsn
                        and bridge.output_base_dsn in lineage
                    ):
                        lineage[bridge.output_base_dsn].utility_bridges.append(bridge)

    # 2. Project cross-Job record field lineage across shared & utility-bridged datasets
    total_field_edges = _project_dataset_field_flows(programs_map, lineage, utility_bridges)

    # 3. Correlate inter-Program CALL ... USING -> PROCEDURE DIVISION USING bindings
    call_bindings = _build_call_bindings(programs_map)

    # 4. Build cross-Program Copybook & copybook_field_id inverted index
    copybook_usages, copybook_field_index = _build_copybook_indices(programs_map)

    # 5. Aggregate uniform DB2 & Adabas subsystem datastore lineage
    datastore_lineage, total_datastore_accesses = _build_datastore_lineage(programs_map)

    linked_count = sum(1 for b in bindings.values() if b.invoked_by)

    summary = PortfolioSummary(
        total_jobs=len(jobs_map),
        total_steps=total_steps,
        total_programs=len(programs_map),
        total_datasets=len(all_datasets),
        linked_programs=linked_count,
        total_call_bindings=len(call_bindings),
        total_copybooks=len(copybook_usages),
        total_field_lineage_edges=total_field_edges,
        total_datastores=len(datastore_lineage),
        total_datastore_accesses=total_datastore_accesses,
    )

    return PortfolioModel(
        jobs=jobs_map,
        programs=programs_map,
        bindings=bindings,
        lineage=lineage,
        call_bindings=call_bindings,
        utility_bridges=utility_bridges,
        copybook_usages=copybook_usages,
        copybook_field_index=copybook_field_index,
        datastore_lineage=datastore_lineage,
        summary=summary,
    )
