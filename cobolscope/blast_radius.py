"""
cobolscope.blast_radius
~~~~~~~~~~~~~~~~~~~~~~

Transitive PIC Expansion Blast-Radius Engine & Unified Normalized Portfolio Graph Builder.

Compiles all six semantic relationship channels into a normalized PortfolioGraph
(nodes + typed edges) and executes deterministic breadth-first blast-radius
analysis with PIC size math and risk classification:
  1. Intra-Program Dataflow (FieldFlowEdge, group projections, READ INTO / WRITE FROM)
  2. Intra-Program Memory Aliasing (REDEFINES, PARENT_GROUP, CHILD_FIELD, RENAMES, sibling shifts)
  3. Inter-Program CALL ... USING -> PROCEDURE DIVISION USING parameter ordinals
  4. Shared Copybooks (copybook_field_id across COPY ... REPLACING)
  5. Cross-Job Dataset Record Field Lineage (including GDG bases & utility bridges)
  6. Cross-Program DB2 SQL Columns & Adabas Format/Record Buffer Fields.
"""

from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Sequence, Set, Tuple, Union
from pydantic import BaseModel, ConfigDict, Field

from cobolscope.models.data import DataField
from cobolscope.models.pic import estimate_pic_byte_length
from cobolscope.models.program import ProgramModel

if TYPE_CHECKING:
    from cobolscope.portfolio.models import PortfolioModel

PORTFOLIO_GRAPH_SCHEMA_VERSION = 1


class PortfolioGraphNode(BaseModel):
    """Normalized field node in the unified PortfolioGraph."""
    model_config = ConfigDict(populate_by_name=True)

    key: str
    program_id: str
    field_id: str
    field_name: str
    qualified_name: str
    section: str
    level: int = 1
    pic: Optional[str] = None
    usage: str = "DISPLAY"
    byte_offset: int = 0
    relative_offset: int = 0
    byte_length: int = 0
    copybook_field_id: Optional[str] = None
    copybook_name: Optional[str] = None
    storage_cluster_id: Optional[str] = None
    parent_key: Optional[str] = None
    is_renames: bool = False
    redefines: Optional[str] = None
    initial_value: Optional[str] = None
    conditions_88: List[Dict[str, Any]] = Field(default_factory=list)
    assigned_literals: List[str] = Field(default_factory=list)
    compared_literals: List[str] = Field(default_factory=list)
    referencing_paragraphs: List[str] = Field(default_factory=list)
    datastore_bindings: List[Dict[str, Any]] = Field(default_factory=list)
    dataset_bindings: List[Dict[str, Any]] = Field(default_factory=list)


class PortfolioGraphEdge(BaseModel):
    """Normalized directed/bidirectional relationship edge across any of the 6 channels."""
    model_config = ConfigDict(populate_by_name=True)

    source: str
    target: str
    channel: Literal[
        "DATAFLOW",
        "MEMORY_ALIAS",
        "CALL_PARAM",
        "COPYBOOK",
        "DATASET_FIELD",
        "DATASTORE_FIELD",
    ]
    kind: str
    bidirectional: bool = False
    terminal_impact_only: bool = False
    detail: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


class PortfolioGraph(BaseModel):
    """Self-contained normalized Portfolio graph emitted for both Python and client-side JS queries."""
    model_config = ConfigDict(populate_by_name=True)

    schema_version: int = PORTFOLIO_GRAPH_SCHEMA_VERSION
    summary: Dict[str, Any] = Field(default_factory=dict)
    nodes: Dict[str, PortfolioGraphNode] = Field(default_factory=dict)
    edges: List[PortfolioGraphEdge] = Field(default_factory=list)
    lineage: Dict[str, Any] = Field(default_factory=dict)
    datastore_lineage: Dict[str, Any] = Field(default_factory=dict)
    call_bindings: List[Dict[str, Any]] = Field(default_factory=list)
    utility_bridges: List[Dict[str, Any]] = Field(default_factory=list)
    copybook_usages: Dict[str, Any] = Field(default_factory=dict)
    copybook_field_groups: Dict[str, List[str]] = Field(default_factory=dict)
    program_jobs: Dict[str, List[Dict[str, Any]]] = Field(default_factory=dict)
    program_datasets: Dict[str, List[Dict[str, Any]]] = Field(default_factory=dict)

    def to_compact_dict(self) -> Dict[str, Any]:
        """Serializes PortfolioGraph omitting default/empty per-node and per-edge fields."""
        raw = self.model_dump(mode="json")
        compact_nodes: Dict[str, Any] = {}
        for k, n in (raw.get("nodes") or {}).items():
            cn: Dict[str, Any] = {}
            for nk, nv in n.items():
                if nv is None or nv == []:
                    continue
                if nk == "is_renames" and nv is False:
                    continue
                if nk == "usage" and nv == "DISPLAY":
                    continue
                cn[nk] = nv
            compact_nodes[k] = cn
        raw["nodes"] = compact_nodes

        compact_edges: List[Dict[str, Any]] = []
        for e in raw.get("edges") or []:
            ce: Dict[str, Any] = {
                "source": e["source"],
                "target": e["target"],
                "channel": e["channel"],
                "kind": e["kind"],
            }
            if e.get("bidirectional"):
                ce["bidirectional"] = True
            if e.get("terminal_impact_only"):
                ce["terminal_impact_only"] = True
            if e.get("detail"):
                ce["detail"] = e["detail"]
            if e.get("metadata"):
                ce["metadata"] = e["metadata"]
            compact_edges.append(ce)
        raw["edges"] = compact_edges
        return raw


class BlastRadiusHop(BaseModel):
    """Single traversal hop along a blast-radius propagation chain."""
    model_config = ConfigDict(populate_by_name=True)

    source_key: str
    target_key: str
    channel: str
    kind: str
    detail: str = ""


class BlastRadiusImpact(BaseModel):
    """Single impacted COBOL DataField node with risk classification and hop provenance."""
    model_config = ConfigDict(populate_by_name=True)

    node_key: str
    program_id: str
    field_id: str
    field_name: str
    qualified_name: str
    section: str
    pic: Optional[str] = None
    usage: str = "DISPLAY"
    current_byte_length: int = 0
    hop_depth: int = 1
    via_channel: str
    via_kind: str
    risk_kind: Literal[
        "TRUNCATION_RISK",
        "OVERLAY_CORRUPTION",
        "SHARED_LAYOUT_DRIFT",
        "VALUE_DOMAIN_IMPACT",
        "DATAFLOW_PROPAGATION",
    ]
    severity: Literal["HIGH", "MEDIUM", "LOW", "INFO"]
    reason: str
    copybook_field_id: Optional[str] = None
    has_value_domain: bool = False
    propagation_path: List[BlastRadiusHop] = Field(default_factory=list)


class BlastRadiusStoreImpact(BaseModel):
    """External Dataset, DB2 Column, or Adabas Field impacted by a field modification."""
    model_config = ConfigDict(populate_by_name=True)

    store_kind: Literal["DATASET", "DB2", "ADABAS"]
    store_key: str
    store_name: str
    store_field: Optional[str] = None
    program_id: str
    cobol_field_id: str
    store_byte_length: Optional[int] = None
    risk_kind: Literal["TRUNCATION_RISK", "SHARED_LAYOUT_DRIFT"]
    severity: Literal["HIGH", "MEDIUM"]
    reason: str


class BlastRadiusReport(BaseModel):
    """Complete transitive blast-radius report for a target COBOL DataField or copybook field."""
    model_config = ConfigDict(populate_by_name=True)

    target_query: str
    seed_node_keys: List[str] = Field(default_factory=list)
    direction: str = "both"
    current_pic: Optional[str] = None
    current_usage: Optional[str] = None
    current_byte_length: Optional[int] = None
    new_pic: Optional[str] = None
    proposed_byte_length: Optional[int] = None
    delta_bytes: Optional[int] = None
    impacts: List[BlastRadiusImpact] = Field(default_factory=list)
    store_impacts: List[BlastRadiusStoreImpact] = Field(default_factory=list)
    affected_programs: List[str] = Field(default_factory=list)
    affected_copybooks: List[str] = Field(default_factory=list)
    affected_datasets: List[str] = Field(default_factory=list)
    affected_datastores: List[str] = Field(default_factory=list)
    affected_jobs: List[str] = Field(default_factory=list)
    truncation_risks: List[BlastRadiusImpact] = Field(default_factory=list)
    overlay_corruptions: List[BlastRadiusImpact] = Field(default_factory=list)
    shared_layout_drifts: List[BlastRadiusImpact] = Field(default_factory=list)
    value_domain_impacts: List[BlastRadiusImpact] = Field(default_factory=list)

    def to_markdown_checklist(self) -> str:
        """Formats the blast-radius report into an actionable Markdown migration checklist."""
        size_note = (
            f"{self.current_byte_length}B -> {self.proposed_byte_length}B (delta {self.delta_bytes:+d}B)"
            if self.current_byte_length is not None and self.proposed_byte_length is not None and self.delta_bytes is not None
            else f"{self.current_byte_length or '?'}B"
        )
        lines: List[str] = [
            f"# Blast Radius Migration Checklist: `{self.target_query}`",
            "",
            f"- **Size Impact**: {size_note}",
            f"- **Direction**: `{self.direction}`",
            f"- **Affected Programs ({len(self.affected_programs)})**: {', '.join(self.affected_programs) or 'None'}",
            f"- **Affected Copybooks ({len(self.affected_copybooks)})**: {', '.join(self.affected_copybooks) or 'None'}",
            f"- **Affected Datasets ({len(self.affected_datasets)})**: {', '.join(self.affected_datasets) or 'None'}",
            f"- **Affected DB2/Adabas Stores ({len(self.affected_datastores)})**: {', '.join(self.affected_datastores) or 'None'}",
            f"- **Affected JCL Jobs ({len(self.affected_jobs)})**: {', '.join(self.affected_jobs) or 'None'}",
            "",
            "## Impacted Data Fields",
        ]
        for imp in self.impacts:
            lines.append(
                f"- [ ] **[{imp.risk_kind} / {imp.severity}]** "
                f"`{imp.program_id}.{imp.qualified_name}` "
                f"(PIC `{imp.pic or imp.usage}`, {imp.current_byte_length}B, hop {imp.hop_depth} via `{imp.via_channel}`): {imp.reason}"
            )
        if self.store_impacts:
            lines.extend(["", "## Impacted External Stores"])
            for si in self.store_impacts:
                col = f".{si.store_field}" if si.store_field else ""
                lines.append(
                    f"- [ ] **[{si.risk_kind} / {si.severity}]** "
                    f"`{si.store_key}{col}` ({si.program_id}): {si.reason}"
                )
        return "\n".join(lines)


def _node_key(program_id: str, field_id: str) -> str:
    return f"{program_id.upper().strip()}:{field_id}"


def _dedupe_strs(items: Sequence[str]) -> List[str]:
    out: List[str] = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return out


def _attach_record_dataset_bindings(
    field: DataField,
    program_id: str,
    nodes: Dict[str, PortfolioGraphNode],
    ds_entry: Dict[str, Any],
) -> None:
    """Attaches JCL dataset binding metadata onto an FD 01 record and all its child fields."""
    fid = field.id or field.name
    node = nodes.get(_node_key(program_id, fid))
    if node is not None and ds_entry not in node.dataset_bindings:
        node.dataset_bindings.append(ds_entry)
    for child in field.children:
        _attach_record_dataset_bindings(child, program_id, nodes, ds_entry)


def _collect_leaf_slices(field: DataField) -> List[Tuple[DataField, int]]:
    """
    Returns elementary (leaf) fields of a DataField with byte offsets relative to field.
    Skips synthetic Level-66 RENAMES and ignores pure FILLER items when named leaves exist.
    """
    if field.level == 66 or field.renames_from is not None:
        return []
    if not field.children:
        return [(field, 0)]

    all_leaves: List[Tuple[DataField, int]] = []
    origin = field.byte_offset

    def _walk(node: DataField) -> None:
        if node.level == 66 or node.renames_from is not None:
            return
        if not node.children:
            rel = node.byte_offset - origin if node.byte_offset >= origin else node.relative_offset
            all_leaves.append((node, max(rel, 0)))
            return
        for child in node.children:
            _walk(child)

    _walk(field)
    named_leaves = [
        (f, rel)
        for f, rel in all_leaves
        if not (f.is_filler or (f.name or "").upper().strip() == "FILLER")
    ]
    return named_leaves if named_leaves else all_leaves


def build_portfolio_graph(portfolio: PortfolioModel) -> PortfolioGraph:
    """
    Compiles a linked PortfolioModel into a normalized, self-contained 6-channel PortfolioGraph.
    Python performs 100% of mainframe semantic extraction here so both Python and client JS
    share identical adjacency structures.
    """
    nodes: Dict[str, PortfolioGraphNode] = {}
    edges: List[PortfolioGraphEdge] = []
    seen_edges: Set[Tuple[str, str, str, str]] = set()

    canonical_store_map: Dict[str, Tuple[str, str]] = {}
    short_to_canon: Dict[str, Set[Tuple[str, str]]] = {}
    for ds_node in portfolio.datastore_lineage.values():
        canonical_store_map[ds_node.store_key] = (ds_node.store_key, ds_node.store_name)
        if ds_node.store_type == "DB2" and "." in ds_node.store_name:
            short_tbl = ds_node.store_name.rsplit(".", 1)[-1].upper().strip()
            short_to_canon.setdefault(short_tbl, set()).add((ds_node.store_key, ds_node.store_name))
    for short_tbl, cands in short_to_canon.items():
        if len(cands) == 1:
            canonical_store_map.setdefault(f"DB2:{short_tbl}", next(iter(cands)))

    progs_upper: Dict[str, ProgramModel] = {
        raw_pid.upper().strip(): prog
        for raw_pid, prog in portfolio.programs.items()
    }

    def _add_edge(edge: PortfolioGraphEdge) -> None:
        if edge.source == edge.target:
            return
        if edge.source not in nodes or edge.target not in nodes:
            return
        ekey = (edge.source, edge.target, edge.channel, edge.kind)
        if ekey in seen_edges:
            return
        seen_edges.add(ekey)
        edges.append(edge)

    def _index_field_tree(
        prog: ProgramModel,
        pid: str,
        section_label: str,
        fields: Sequence[DataField],
        parent_key: Optional[str] = None,
    ) -> None:
        usage_idx = prog.get_field_usage_index()
        for f in fields:
            fid = f.id or f.name
            nkey = _node_key(pid, fid)
            cb_fid = f.copybook_field_id.upper().strip() if f.copybook_field_id else None
            cb_name = cb_fid.split(":", 1)[0] if (cb_fid and ":" in cb_fid) else cb_fid
            domain = prog.get_field_value_domain(fid)
            c88_dicts = [c.model_dump(mode="json") for c in domain.conditions_88]
            nodes[nkey] = PortfolioGraphNode(
                key=nkey,
                program_id=pid,
                field_id=fid,
                field_name=f.name,
                qualified_name=f.qualified_name or f.name,
                section=section_label,
                level=f.level,
                pic=f.pic,
                usage=f.usage or "DISPLAY",
                byte_offset=f.byte_offset,
                relative_offset=f.relative_offset,
                byte_length=f.byte_length,
                copybook_field_id=cb_fid,
                copybook_name=cb_name,
                storage_cluster_id=prog.get_storage_cluster_id(fid),
                parent_key=parent_key,
                is_renames=(f.level == 66 or f.renames_from is not None),
                redefines=f.redefines,
                initial_value=domain.initial_value,
                conditions_88=c88_dicts,
                assigned_literals=list(domain.assigned_literals),
                compared_literals=list(domain.compared_literals),
                referencing_paragraphs=list(usage_idx.get(fid, [])),
            )
            if f.children:
                _index_field_tree(prog, pid, section_label, f.children, parent_key=nkey)

    # 1. Materialize all DataField nodes & record dataset / subsystem bindings
    program_jobs: Dict[str, List[Dict[str, Any]]] = {}
    program_datasets: Dict[str, List[Dict[str, Any]]] = {}

    for raw_pid, prog in portfolio.programs.items():
        pid = raw_pid.upper().strip()
        dd = prog.data_dictionary
        if dd:
            _index_field_tree(prog, pid, "WORKING_STORAGE", dd.working_storage_section)
            _index_field_tree(prog, pid, "LOCAL_STORAGE", dd.local_storage_section)
            _index_field_tree(prog, pid, "LINKAGE", dd.linkage_section)
            for fd in dd.file_section:
                sec_name = f"FILE:{fd.name or fd.select_name or 'FD'}"
                _index_field_tree(prog, pid, sec_name, fd.records)

        program_jobs[pid] = [inv.to_manifest_dict() for inv in portfolio.get_program_jobs(pid)]
        ds_mappings = portfolio.get_program_datasets(pid)
        program_datasets[pid] = [m.model_dump(mode="json") for m in ds_mappings]

        for fm in ds_mappings:
            ds_entry = {
                "dsn": fm.dsn,
                "base_dsn": fm.base_dsn or fm.dsn,
                "job_name": fm.job_name,
                "step_name": fm.step_name,
                "dd_name": fm.dd_name,
                "io_type": fm.io_type.value if hasattr(fm.io_type, "value") else str(fm.io_type),
                "select_name": fm.select_name,
                "fd_name": fm.fd_name,
            }
            for rec_id in fm.record_field_ids:
                rec_field = prog.get_field_by_id(rec_id)
                if rec_field is not None:
                    _attach_record_dataset_bindings(rec_field, pid, nodes, ds_entry)

        for ds_acc in prog.get_datastore_accesses():
            canon_key, canon_name = canonical_store_map.get(
                ds_acc.store_key, (ds_acc.store_key, ds_acc.store_name)
            )
            for fb in ds_acc.field_bindings:
                if not fb.cobol_field_id:
                    continue
                target_node = nodes.get(_node_key(pid, fb.cobol_field_id))
                if target_node is not None:
                    target_node.datastore_bindings.append({
                        "store_key": canon_key,
                        "store_type": ds_acc.store_type,
                        "store_name": canon_name,
                        "store_field": fb.store_field,
                        "direction": fb.direction,
                        "role": fb.role,
                        "operation": ds_acc.operation,
                        "store_byte_length": fb.store_byte_length,
                        "store_type_spec": fb.store_type_spec,
                    })

    # 2. Emit Intra-Program Dataflow edges (MEMORY_ALIAS resolved dynamically during BFS)
    for raw_pid, prog in portfolio.programs.items():
        pid = raw_pid.upper().strip()
        for f in prog.iter_fields():
            if not f.id:
                continue
            for edge in prog.get_field_dataflow(f.id).outgoing:
                _add_edge(PortfolioGraphEdge(
                    source=_node_key(pid, edge.source_field_id),
                    target=_node_key(pid, edge.target_field_id),
                    channel="DATAFLOW",
                    kind=edge.verb,
                    bidirectional=False,
                    detail=f"{edge.verb} in {edge.paragraph_name}",
                    metadata={"paragraph": edge.paragraph_name, "is_projected": edge.is_projected_from_group},
                ))

    # 3. Emit Inter-Program CALL_PARAM edges (parameter-level & group-to-elementary projection)
    for cb in portfolio.call_bindings:
        if not cb.is_resolved:
            continue
        caller_pid = cb.caller_program_id.upper().strip()
        callee_pid = cb.callee_program_id.upper().strip()
        caller_prog = progs_upper.get(caller_pid)
        callee_prog = progs_upper.get(callee_pid)
        for pb in cb.parameter_bindings:
            if not pb.caller_field_id or not pb.callee_field_id:
                continue
            c_key = _node_key(caller_pid, pb.caller_field_id)
            p_key = _node_key(callee_pid, pb.callee_field_id)
            _add_edge(PortfolioGraphEdge(
                source=c_key,
                target=p_key,
                channel="CALL_PARAM",
                kind=pb.mode,
                detail=f"CALL {callee_pid} param #{pb.ordinal} ({pb.mode})",
                metadata={"ordinal": pb.ordinal, "mode": pb.mode},
            ))
            if pb.has_return_flow:
                _add_edge(PortfolioGraphEdge(
                    source=p_key,
                    target=c_key,
                    channel="CALL_PARAM",
                    kind="BY_REFERENCE_RETURN",
                    detail=f"BY_REFERENCE return from {callee_pid} param #{pb.ordinal}",
                    metadata={"ordinal": pb.ordinal, "mode": pb.mode},
                ))

            caller_field = caller_prog.get_field_by_id(pb.caller_field_id) if caller_prog else None
            callee_field = callee_prog.get_field_by_id(pb.callee_field_id) if callee_prog else None
            if caller_field and callee_field and (caller_field.children or callee_field.children):
                c_slices = _collect_leaf_slices(caller_field)
                p_slices = _collect_leaf_slices(callee_field)
                for c_leaf, c_rel in c_slices:
                    if not c_leaf.id:
                        continue
                    c_end = c_rel + max(c_leaf.byte_length, 0)
                    for p_leaf, p_rel in p_slices:
                        if not p_leaf.id:
                            continue
                        if c_leaf.id == pb.caller_field_id and p_leaf.id == pb.callee_field_id:
                            continue
                        p_end = p_rel + max(p_leaf.byte_length, 0)
                        ov_start = max(c_rel, p_rel)
                        ov_end = min(c_end, p_end)
                        if ov_start < ov_end:
                            c_leaf_key = _node_key(caller_pid, c_leaf.id)
                            p_leaf_key = _node_key(callee_pid, p_leaf.id)
                            _add_edge(PortfolioGraphEdge(
                                source=c_leaf_key,
                                target=p_leaf_key,
                                channel="CALL_PARAM",
                                kind=f"{pb.mode}_PROJECTED",
                                detail=f"CALL {callee_pid} param #{pb.ordinal} projected [{ov_start}..{ov_end})",
                                metadata={
                                    "ordinal": pb.ordinal,
                                    "mode": pb.mode,
                                    "overlap_start": ov_start,
                                    "overlap_end": ov_end,
                                },
                            ))
                            if pb.has_return_flow:
                                _add_edge(PortfolioGraphEdge(
                                    source=p_leaf_key,
                                    target=c_leaf_key,
                                    channel="CALL_PARAM",
                                    kind="BY_REFERENCE_RETURN_PROJECTED",
                                    detail=f"BY_REFERENCE return from {callee_pid} param #{pb.ordinal} projected [{ov_start}..{ov_end})",
                                    metadata={
                                        "ordinal": pb.ordinal,
                                        "mode": pb.mode,
                                        "overlap_start": ov_start,
                                        "overlap_end": ov_end,
                                    },
                                ))

    # 4. Materialize O(P) Shared COPYBOOK groups instead of O(P^2) pairwise clique edges
    copybook_field_groups: Dict[str, List[str]] = {}
    for cb_fid, instances in portfolio.copybook_field_index.items():
        group_keys = _dedupe_strs([
            _node_key(inst.program_id, inst.field_id)
            for inst in instances
            if _node_key(inst.program_id, inst.field_id) in nodes
        ])
        if len(group_keys) >= 2:
            copybook_field_groups[cb_fid.upper().strip()] = group_keys

    # 5. Emit Cross-Job DATASET_FIELD edges
    for ds_node in portfolio.lineage.values():
        for ff in ds_node.field_flows:
            s_key = _node_key(ff.producer_program, ff.producer_field_id)
            t_key = _node_key(ff.consumer_program, ff.consumer_field_id)
            via_str = f" via {' -> '.join(ff.via_utility_steps)}" if ff.via_utility_steps else ""
            _add_edge(PortfolioGraphEdge(
                source=s_key,
                target=t_key,
                channel="DATASET_FIELD",
                kind=ff.match_kind,
                detail=f"{ff.producer_program} -> {ff.dataset_dsn}{via_str} -> {ff.consumer_program}",
                metadata={
                    "dataset_dsn": ff.dataset_dsn,
                    "consumer_dataset_dsn": ff.consumer_dataset_dsn,
                    "via_utility_steps": list(ff.via_utility_steps),
                    "producer_job": ff.producer_job,
                    "consumer_job": ff.consumer_job,
                    "relative_offset": ff.relative_offset,
                    "byte_length": ff.byte_length,
                },
            ))

    # 6. Emit Cross-Program DATASTORE_FIELD (DB2 / Adabas) edges
    for store_node in portfolio.datastore_lineage.values():
        for dff in store_node.field_flows:
            if not dff.writer_field_id or not dff.reader_field_id:
                continue
            s_key = _node_key(dff.writer_program, dff.writer_field_id)
            t_key = _node_key(dff.reader_program, dff.reader_field_id)
            _add_edge(PortfolioGraphEdge(
                source=s_key,
                target=t_key,
                channel="DATASTORE_FIELD",
                kind=f"{dff.store_type}_COLUMN",
                detail=f"{dff.store_key}.{dff.store_field}",
                metadata={
                    "store_key": dff.store_key,
                    "store_type": dff.store_type,
                    "store_name": dff.store_name,
                    "store_field": dff.store_field,
                },
            ))

    return PortfolioGraph(
        schema_version=PORTFOLIO_GRAPH_SCHEMA_VERSION,
        summary={
            **portfolio.summary.model_dump(mode="json"),
            "graph_nodes": len(nodes),
            "graph_edges": len(edges),
        },
        nodes=nodes,
        edges=edges,
        lineage={k: v.model_dump(mode="json") for k, v in portfolio.lineage.items()},
        datastore_lineage={k: v.model_dump(mode="json") for k, v in portfolio.datastore_lineage.items()},
        call_bindings=[c.model_dump(mode="json") for c in portfolio.call_bindings],
        utility_bridges=[u.model_dump(mode="json") for u in portfolio.utility_bridges],
        copybook_usages={k: v.model_dump(mode="json") for k, v in portfolio.copybook_usages.items()},
        copybook_field_groups=copybook_field_groups,
        program_jobs=program_jobs,
        program_datasets=program_datasets,
    )


def _resolve_seed_keys(graph: PortfolioGraph, target_query: str) -> List[str]:
    """Resolves a target field ID, PROG:FIELD pair, qualified path, or copybook_field_id into seed keys."""
    if not target_query:
        return []
    q = target_query.strip()
    q_up = q.upper()

    if q in graph.nodes:
        return [q]
    for k in graph.nodes:
        if k.upper() == q_up:
            return [k]

    # Check "<PROG>:<FIELD_ID_OR_NAME>" vs copybook_field_id "<COPYBOOK>:L<LINE>"
    if ":" in q:
        left, right = q.split(":", 1)
        left_up = left.upper().strip()
        right_up = right.upper().strip()

        cb_matches = [
            k for k, n in graph.nodes.items()
            if n.copybook_field_id and n.copybook_field_id.upper() == q_up
        ]
        if cb_matches:
            return cb_matches

        prog_nodes = [n for n in graph.nodes.values() if n.program_id == left_up]
        if prog_nodes:
            for matcher in (
                lambda n: n.field_id.upper() == right_up,
                lambda n: n.qualified_name.upper() == right_up,
                lambda n: n.field_name.upper() == right_up,
            ):
                hits = [n.key for n in prog_nodes if matcher(n)]
                if hits:
                    return hits

    # Global fallback by field_id, qualified_name, or field_name
    for matcher in (
        lambda n: n.field_id.upper() == q_up,
        lambda n: n.qualified_name.upper() == q_up,
        lambda n: n.field_name.upper() == q_up,
    ):
        hits = [n.key for n in graph.nodes.values() if matcher(n)]
        if hits:
            return hits

    return []


def _classify_impact(
    *,
    edge: PortfolioGraphEdge,
    target_node: PortfolioGraphNode,
    proposed_byte_length: Optional[int],
    delta_bytes: Optional[int],
) -> Tuple[
    Literal[
        "TRUNCATION_RISK",
        "OVERLAY_CORRUPTION",
        "SHARED_LAYOUT_DRIFT",
        "VALUE_DOMAIN_IMPACT",
        "DATAFLOW_PROPAGATION",
    ],
    Literal["HIGH", "MEDIUM", "LOW", "INFO"],
    str,
]:
    has_val_domain = bool(
        target_node.conditions_88
        or target_node.assigned_literals
        or target_node.compared_literals
        or target_node.initial_value
    )
    if edge.channel == "MEMORY_ALIAS" and edge.kind in (
        "REDEFINES_OVERLAY",
        "RENAMES_SPAN",
        "SIBLING_OFFSET_SHIFT",
    ):
        sev: Literal["HIGH", "MEDIUM"] = "HIGH" if (
            (delta_bytes is not None and delta_bytes != 0)
            or edge.kind in ("REDEFINES_OVERLAY", "RENAMES_SPAN")
        ) else "MEDIUM"
        reason = (
            f"Physical memory layout {edge.kind} overlap ({edge.detail})"
            + (f" when size shifts by {delta_bytes:+d} bytes" if delta_bytes else "")
        )
        return "OVERLAY_CORRUPTION", sev, reason

    if (
        proposed_byte_length is not None
        and target_node.byte_length > 0
        and edge.channel in ("DATAFLOW", "CALL_PARAM", "DATASET_FIELD", "DATASTORE_FIELD")
        and target_node.byte_length < proposed_byte_length
    ):
        return (
            "TRUNCATION_RISK",
            "HIGH",
            f"Receiving field is {target_node.byte_length} bytes (< proposed {proposed_byte_length} bytes) via {edge.channel} ({edge.detail})",
        )

    if edge.channel in ("COPYBOOK", "DATASET_FIELD", "DATASTORE_FIELD") or (
        edge.channel == "MEMORY_ALIAS" and edge.kind in ("PARENT_GROUP", "CHILD_FIELD")
    ):
        sev_drift: Literal["MEDIUM", "LOW"] = (
            "MEDIUM" if edge.channel in ("COPYBOOK", "DATASET_FIELD", "DATASTORE_FIELD") else "LOW"
        )
        return (
            "SHARED_LAYOUT_DRIFT",
            sev_drift,
            f"Shared layout/structure alignment required via {edge.channel} ({edge.detail})",
        )

    if has_val_domain:
        return (
            "VALUE_DOMAIN_IMPACT",
            "MEDIUM",
            f"Field carries literal/Condition-88 value constraints via {edge.channel} ({edge.detail})",
        )

    return (
        "DATAFLOW_PROPAGATION",
        "LOW",
        f"Dataflow dependency via {edge.channel} ({edge.detail})",
    )


_DIRECTED_CHANNELS = frozenset({"DATAFLOW", "CALL_PARAM", "DATASET_FIELD", "DATASTORE_FIELD"})


def analyze_blast_radius(
    portfolio_or_graph: Union[PortfolioModel, PortfolioGraph],
    target_field_id: str,
    new_pic: Optional[str] = None,
    new_usage: Optional[str] = None,
    direction: str = "both",
    max_depth: Optional[int] = None,
) -> BlastRadiusReport:
    """
    Calculates transitive blast radius across all 6 relationship channels:
    dataflow, memory aliasing, CALL parameter ordinals, shared copybooks,
    cross-job dataset record flows, and DB2/Adabas subsystem stores.
    """
    graph = (
        portfolio_or_graph
        if isinstance(portfolio_or_graph, PortfolioGraph)
        else build_portfolio_graph(portfolio_or_graph)
    )
    dir_norm = (direction or "both").lower().strip()
    if dir_norm not in ("forward", "backward", "both"):
        dir_norm = "both"

    seed_keys = _resolve_seed_keys(graph, target_field_id)
    if not seed_keys:
        return BlastRadiusReport(target_query=target_field_id, direction=dir_norm, new_pic=new_pic)

    primary_seed = graph.nodes[seed_keys[0]]
    current_pic = primary_seed.pic
    current_usage = primary_seed.usage
    current_len = (
        primary_seed.byte_length
        if primary_seed.byte_length > 0
        else estimate_pic_byte_length(current_pic, current_usage)
    )

    eff_new_usage = new_usage or current_usage
    proposed_len = estimate_pic_byte_length(new_pic, eff_new_usage) if new_pic else None
    delta_bytes = (
        proposed_len - current_len
        if (proposed_len is not None and current_len is not None)
        else None
    )

    out_edges: Dict[str, List[PortfolioGraphEdge]] = {}
    in_edges: Dict[str, List[PortfolioGraphEdge]] = {}
    has_materialized_mem_alias = False
    for e in graph.edges:
        if e.channel == "MEMORY_ALIAS":
            has_materialized_mem_alias = True
        out_edges.setdefault(e.source, []).append(e)
        in_edges.setdefault(e.target, []).append(e)

    cb_groups: Dict[str, List[str]] = dict(graph.copybook_field_groups)
    if not cb_groups:
        tmp_cb: Dict[str, List[str]] = {}
        for k, n in graph.nodes.items():
            if n.copybook_field_id:
                tmp_cb.setdefault(n.copybook_field_id.upper().strip(), []).append(k)
        cb_groups = {ck: ks for ck, ks in tmp_cb.items() if len(ks) >= 2}

    cluster_members: Dict[str, List[str]] = {}
    children_by_parent: Dict[str, List[str]] = {}
    for k, n in graph.nodes.items():
        if n.storage_cluster_id:
            cluster_members.setdefault(f"{n.program_id}|{n.storage_cluster_id}", []).append(k)
        if n.parent_key:
            children_by_parent.setdefault(n.parent_key, []).append(k)

    init_flow_dir = (
        "forward" if dir_norm == "forward"
        else ("backward" if dir_norm == "backward" else "any")
    )
    seed_set: Set[str] = set(seed_keys)
    visited_states: Set[Tuple[str, str, bool]] = {
        (sk, init_flow_dir, False) for sk in seed_keys
    }
    best_container_only: Dict[str, bool] = {sk: False for sk in seed_keys}
    impact_by_key: Dict[str, int] = {}
    queue: deque[Tuple[str, int, List[BlastRadiusHop], bool, str]] = deque(
        [(sk, 0, [], False, init_flow_dir) for sk in seed_keys]
    )
    impacts: List[BlastRadiusImpact] = []

    while queue:
        curr_key, depth, path, container_only, flow_dir = queue.popleft()
        if max_depth is not None and depth >= max_depth:
            continue
        curr_node = graph.nodes.get(curr_key)
        if curr_node is None:
            continue

        candidates: List[Tuple[PortfolioGraphEdge, str, bool]] = []
        if dir_norm in ("forward", "both"):
            for e in out_edges.get(curr_key, []):
                if e.channel in _DIRECTED_CHANNELS and flow_dir == "backward":
                    continue
                candidates.append((e, e.target, False))
        if dir_norm in ("backward", "both"):
            for e in in_edges.get(curr_key, []):
                if e.channel == "MEMORY_ALIAS" and e.kind == "SIBLING_OFFSET_SHIFT":
                    continue
                if e.channel in _DIRECTED_CHANNELS and flow_dir == "forward":
                    continue
                candidates.append((e, e.source, True))

        if curr_node.copybook_field_id:
            cb_key = curr_node.copybook_field_id.upper().strip()
            for peer_key in cb_groups.get(cb_key, []):
                if peer_key == curr_key:
                    continue
                candidates.append((
                    PortfolioGraphEdge(
                        source=curr_key,
                        target=peer_key,
                        channel="COPYBOOK",
                        kind="COPYBOOK_SHARED",
                        bidirectional=True,
                        detail=f"Shared copybook {cb_key}",
                        metadata={
                            "copybook_field_id": cb_key,
                            "copybook_name": curr_node.copybook_name,
                        },
                    ),
                    peer_key,
                    False,
                ))

        if curr_node.storage_cluster_id:
            curr_start = curr_node.byte_offset
            curr_end = curr_start + max(curr_node.byte_length, 0)
            curr_is_ren = curr_node.level == 66 or curr_node.is_renames

            if not has_materialized_mem_alias:
                ancestors_list: List[str] = []
                anc_cur = curr_node.parent_key
                seen_anc: Set[str] = {curr_key}
                while anc_cur and anc_cur not in seen_anc and anc_cur in graph.nodes:
                    seen_anc.add(anc_cur)
                    ancestors_list.append(anc_cur)
                    anc_cur = graph.nodes[anc_cur].parent_key
                ancestors_set = set(ancestors_list)

                if container_only:
                    for anc_key in ancestors_list:
                        anc_node = graph.nodes[anc_key]
                        candidates.append((
                            PortfolioGraphEdge(
                                source=curr_key,
                                target=anc_key,
                                channel="MEMORY_ALIAS",
                                kind="PARENT_GROUP",
                                bidirectional=False,
                                terminal_impact_only=False,
                                detail=f"PARENT_GROUP [{curr_start}..{curr_end})",
                                metadata={
                                    "overlap_start": curr_start,
                                    "overlap_end": curr_end,
                                    "alias_byte_offset": anc_node.byte_offset,
                                    "alias_byte_length": anc_node.byte_length,
                                },
                            ),
                            anc_key,
                            False,
                        ))
                else:
                    descendants_set: Set[str] = set()
                    desc_stack = list(children_by_parent.get(curr_key, []))
                    while desc_stack:
                        dk = desc_stack.pop()
                        if dk not in descendants_set:
                            descendants_set.add(dk)
                            desc_stack.extend(children_by_parent.get(dk, []))

                    for peer_key in cluster_members.get(
                        f"{curr_node.program_id}|{curr_node.storage_cluster_id}", []
                    ):
                        if peer_key == curr_key:
                            continue
                        peer_node = graph.nodes.get(peer_key)
                        if peer_node is None:
                            continue
                        peer_start = peer_node.byte_offset
                        peer_end = peer_start + max(peer_node.byte_length, 0)
                        peer_is_ren = peer_node.level == 66 or peer_node.is_renames

                        kind: Optional[str] = None
                        ov_s = max(curr_start, peer_start)
                        ov_e = min(curr_end, peer_end)
                        bidir = False
                        term_only = False

                        if peer_key in ancestors_set:
                            kind = "PARENT_GROUP"
                            ov_s, ov_e = curr_start, curr_end
                        elif peer_key in descendants_set:
                            kind = "CHILD_FIELD"
                            ov_s, ov_e = peer_start, peer_end
                        elif (curr_is_ren or peer_is_ren) and ov_s < ov_e:
                            kind = "RENAMES_SPAN"
                            bidir = True
                        elif ov_s < ov_e:
                            kind = "REDEFINES_OVERLAY"
                            bidir = True
                        elif (
                            not curr_is_ren
                            and not peer_is_ren
                            and curr_node.byte_length > 0
                            and peer_start >= curr_end
                            and dir_norm in ("forward", "both")
                            and flow_dir in ("any", "forward")
                        ):
                            kind = "SIBLING_OFFSET_SHIFT"
                            ov_s, ov_e = peer_start, peer_start
                            term_only = True

                        if kind is not None:
                            candidates.append((
                                PortfolioGraphEdge(
                                    source=curr_key,
                                    target=peer_key,
                                    channel="MEMORY_ALIAS",
                                    kind=kind,
                                    bidirectional=bidir,
                                    terminal_impact_only=term_only,
                                    detail=f"{kind} [{ov_s}..{ov_e})",
                                    metadata={
                                        "overlap_start": ov_s,
                                        "overlap_end": ov_e,
                                        "alias_byte_offset": peer_start,
                                        "alias_byte_length": peer_node.byte_length,
                                    },
                                ),
                                peer_key,
                                False,
                            ))
            elif (
                not container_only
                and dir_norm in ("forward", "both")
                and flow_dir in ("any", "forward")
                and curr_node.level != 66
                and curr_node.byte_length > 0
            ):
                for peer_key in cluster_members.get(
                    f"{curr_node.program_id}|{curr_node.storage_cluster_id}", []
                ):
                    if peer_key == curr_key:
                        continue
                    peer_node = graph.nodes.get(peer_key)
                    if (
                        peer_node is not None
                        and peer_node.level != 66
                        and peer_node.byte_offset >= curr_end
                    ):
                        candidates.append((
                            PortfolioGraphEdge(
                                source=curr_key,
                                target=peer_key,
                                channel="MEMORY_ALIAS",
                                kind="SIBLING_OFFSET_SHIFT",
                                bidirectional=False,
                                terminal_impact_only=True,
                                detail=f"SIBLING_OFFSET_SHIFT [{peer_node.byte_offset}..{peer_node.byte_offset})",
                                metadata={
                                    "overlap_start": peer_node.byte_offset,
                                    "overlap_end": peer_node.byte_offset,
                                    "alias_byte_offset": peer_node.byte_offset,
                                    "alias_byte_length": peer_node.byte_length,
                                },
                            ),
                            peer_key,
                            False,
                        ))

        for edge, neighbor_key, is_rev in candidates:
            if neighbor_key in seed_set:
                continue
            target_node = graph.nodes.get(neighbor_key)
            if target_node is None:
                continue

            is_parent_hop = edge.channel == "MEMORY_ALIAS" and (
                (not is_rev and edge.kind == "PARENT_GROUP")
                or (is_rev and edge.kind == "CHILD_FIELD")
            )
            is_child_hop = edge.channel == "MEMORY_ALIAS" and (
                (not is_rev and edge.kind == "CHILD_FIELD")
                or (is_rev and edge.kind == "PARENT_GROUP")
            )

            if container_only:
                if is_child_hop:
                    continue
                if edge.channel == "MEMORY_ALIAS" and edge.kind in (
                    "REDEFINES_OVERLAY",
                    "RENAMES_SPAN",
                    "SIBLING_OFFSET_SHIFT",
                ):
                    continue
                if edge.channel in ("DATASTORE_FIELD", "DATASET_FIELD", "COPYBOOK"):
                    continue
                next_container_only = True
            else:
                if is_parent_hop or (
                    edge.channel == "MEMORY_ALIAS"
                    and edge.kind in ("REDEFINES_OVERLAY", "RENAMES_SPAN")
                    and target_node.byte_length > curr_node.byte_length > 0
                    and (target_node.pic is None or target_node.level < curr_node.level)
                ):
                    next_container_only = True
                else:
                    next_container_only = False

            next_flow_dir = (
                ("backward" if is_rev else "forward")
                if edge.channel in _DIRECTED_CHANNELS
                else flow_dir
            )
            state_key = (neighbor_key, next_flow_dir, next_container_only)
            if state_key in visited_states:
                continue
            visited_states.add(state_key)

            first_visit = neighbor_key not in best_container_only
            upgraded = (
                (not first_visit)
                and best_container_only[neighbor_key]
                and (not next_container_only)
            )
            hop = BlastRadiusHop(
                source_key=curr_key,
                target_key=neighbor_key,
                channel=edge.channel,
                kind=edge.kind if not is_rev else f"{edge.kind}_REV",
                detail=edge.detail,
            )
            next_path = [*path, hop]

            if first_visit or upgraded:
                best_container_only[neighbor_key] = next_container_only
                eff_proposed_len = (
                    (curr_node.byte_length + delta_bytes)
                    if (container_only and delta_bytes is not None and curr_node.byte_length > 0)
                    else proposed_len
                )
                risk_kind, severity, reason = _classify_impact(
                    edge=edge,
                    target_node=target_node,
                    proposed_byte_length=eff_proposed_len,
                    delta_bytes=delta_bytes,
                )
                has_val = bool(
                    target_node.conditions_88
                    or target_node.assigned_literals
                    or target_node.compared_literals
                    or target_node.initial_value
                )
                impact_obj = BlastRadiusImpact(
                    node_key=neighbor_key,
                    program_id=target_node.program_id,
                    field_id=target_node.field_id,
                    field_name=target_node.field_name,
                    qualified_name=target_node.qualified_name,
                    section=target_node.section,
                    pic=target_node.pic,
                    usage=target_node.usage,
                    current_byte_length=target_node.byte_length,
                    hop_depth=depth + 1,
                    via_channel=edge.channel,
                    via_kind=edge.kind,
                    risk_kind=risk_kind,
                    severity=severity,
                    reason=reason,
                    copybook_field_id=target_node.copybook_field_id,
                    has_value_domain=has_val,
                    propagation_path=next_path,
                )
                if first_visit:
                    impact_by_key[neighbor_key] = len(impacts)
                    impacts.append(impact_obj)
                elif neighbor_key in impact_by_key:
                    impacts[impact_by_key[neighbor_key]] = impact_obj

            if not edge.terminal_impact_only:
                queue.append((neighbor_key, depth + 1, next_path, next_container_only, next_flow_dir))

    # Aggregate touched stores (datasets, DB2 tables/columns, Adabas FNR fields) & affected jobs
    touched_nodes: List[PortfolioGraphNode] = [
        graph.nodes[k] for k in [*seed_keys, *[i.node_key for i in impacts]] if k in graph.nodes
    ]
    structural_only_keys = {
        *(
            i.node_key for i in impacts
            if i.via_channel == "MEMORY_ALIAS" and i.via_kind in ("PARENT_GROUP", "CHILD_FIELD")
        ),
        *(k for k, c_only in best_container_only.items() if c_only),
    }

    store_impacts: List[BlastRadiusStoreImpact] = []
    seen_store_impacts: Set[Tuple[str, str, str, str]] = set()
    affected_datasets: List[str] = []
    affected_datastores: List[str] = []
    affected_jobs: List[str] = []

    for node in touched_nodes:
        for dbind in node.dataset_bindings:
            base_dsn = dbind.get("base_dsn") or dbind.get("dsn") or ""
            if base_dsn:
                if base_dsn not in affected_datasets:
                    affected_datasets.append(base_dsn)
                if dbind.get("job_name") and dbind["job_name"] not in affected_jobs:
                    affected_jobs.append(dbind["job_name"])
                skey = ("DATASET", base_dsn, node.program_id, node.field_id)
                if skey not in seen_store_impacts:
                    seen_store_impacts.add(skey)
                    store_impacts.append(BlastRadiusStoreImpact(
                        store_kind="DATASET",
                        store_key=base_dsn,
                        store_name=base_dsn,
                        store_field=node.field_name,
                        program_id=node.program_id,
                        cobol_field_id=node.field_id,
                        store_byte_length=node.byte_length or None,
                        risk_kind="SHARED_LAYOUT_DRIFT",
                        severity="MEDIUM",
                        reason=f"Record layout of dataset {base_dsn} ({dbind.get('job_name')}.{dbind.get('step_name')}) contains impacted field {node.field_name}",
                    ))

        if best_container_only.get(node.key) is not True:
            for sbind in node.datastore_bindings:
                st_key = sbind.get("store_key") or ""
                st_name = sbind.get("store_name") or st_key
                st_type = sbind.get("store_type") or "DB2"
                st_field = sbind.get("store_field") or ""
                st_len = sbind.get("store_byte_length")
                if st_key and st_key not in affected_datastores:
                    affected_datastores.append(st_key)

                skey = (st_type, st_key, st_field, node.key)
                if skey in seen_store_impacts:
                    continue
                seen_store_impacts.add(skey)

                is_trunc = bool(
                    proposed_len is not None
                    and st_len is not None
                    and node.key not in structural_only_keys
                    and st_len < proposed_len
                )
                store_impacts.append(BlastRadiusStoreImpact(
                    store_kind="DB2" if st_type == "DB2" else "ADABAS",
                    store_key=st_key,
                    store_name=st_name,
                    store_field=st_field or None,
                    program_id=node.program_id,
                    cobol_field_id=node.field_id,
                    store_byte_length=st_len,
                    risk_kind="TRUNCATION_RISK" if is_trunc else "SHARED_LAYOUT_DRIFT",
                    severity="HIGH" if is_trunc else "MEDIUM",
                    reason=(
                        f"{st_key}.{st_field} is {st_len} bytes (< proposed {proposed_len} bytes)"
                        if is_trunc
                        else f"{st_key}.{st_field} mapped to {node.program_id}.{node.field_name} via {sbind.get('operation', 'ACCESS')}"
                    ),
                ))

    affected_programs = _dedupe_strs([n.program_id for n in touched_nodes])
    for pid in affected_programs:
        for inv in graph.program_jobs.get(pid, []):
            jname = inv.get("job_name") or inv.get("job")
            if jname and jname not in affected_jobs:
                affected_jobs.append(jname)
    affected_copybooks = _dedupe_strs([n.copybook_name for n in touched_nodes if n.copybook_name])

    return BlastRadiusReport(
        target_query=target_field_id,
        seed_node_keys=seed_keys,
        direction=dir_norm,
        current_pic=current_pic,
        current_usage=current_usage,
        current_byte_length=current_len,
        new_pic=new_pic,
        proposed_byte_length=proposed_len,
        delta_bytes=delta_bytes,
        impacts=impacts,
        store_impacts=store_impacts,
        affected_programs=affected_programs,
        affected_copybooks=affected_copybooks,
        affected_datasets=affected_datasets,
        affected_datastores=affected_datastores,
        affected_jobs=affected_jobs,
        truncation_risks=[i for i in impacts if i.risk_kind == "TRUNCATION_RISK"],
        overlay_corruptions=[i for i in impacts if i.risk_kind == "OVERLAY_CORRUPTION"],
        shared_layout_drifts=[i for i in impacts if i.risk_kind == "SHARED_LAYOUT_DRIFT"],
        value_domain_impacts=[i for i in impacts if i.risk_kind == "VALUE_DOMAIN_IMPACT"],
    )
