"""
Root ProgramModel for COBOL AST IR.
Provides fast O(1) hash indexing, field lookup, qualification resolution,
intra-Program dataflow, Memory Alias overlap indexing, value domains, and serialization.
"""

from __future__ import annotations
from enum import Enum
from pathlib import Path
import re as _re
from typing import List, Dict, Optional, Any, Union, Sequence, Set, Tuple
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator, AliasChoices
from .data import Condition88, ConditionValueInterval, DataField, DataDictionary
from .statements import (
    AnyStatementNode,
    IfStatementNode,
    MoveStatementNode,
    ReadStatementNode,
    RefModSpan,
    UsingParameterBinding,
)
from .procedure import SectionNode, ParagraphNode, AsgAuditSummary
from .subsystems import (
    AdabasCallAccess,
    DataStoreAccess,
    Db2CursorDeclaration,
    Db2SqlAccess,
    Db2TableDeclaration,
)
from .base import SourceLocation


_PROLEAP_CE_TAG = _re.compile(r"\*>CE\s*", _re.IGNORECASE)
_RE_QUOTED_LIT = _re.compile(r"'([^']*(?:''[^']*)*)'|\"([^\"]*(?:\"\"[^\"]*)*)\"")
_RE_NUM_LIT = _re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$")
_FIGURATIVE_LITERALS = {
    "SPACE", "SPACES", "ZERO", "ZEROS", "ZEROES",
    "HIGH-VALUE", "HIGH-VALUES", "LOW-VALUE", "LOW-VALUES",
    "QUOTE", "QUOTES", "NULL", "NULLS", "TRUE", "FALSE",
}
_MUTATING_VERBS = {
    "MOVE", "SET", "INITIALIZE", "COMPUTE", "ADD", "SUBTRACT",
    "MULTIPLY", "DIVIDE", "STRING", "UNSTRING", "WRITE", "REWRITE",
}
_CONDITIONAL_VERBS = {"IF", "EVALUATE", "SEARCH", "PERFORM"}


class MemoryAliasKind(str, Enum):
    """Classification of physical byte-interval relationship between two DataFields."""
    PARENT_GROUP = "PARENT_GROUP"
    CHILD_FIELD = "CHILD_FIELD"
    REDEFINES_OVERLAY = "REDEFINES_OVERLAY"
    RENAMES_SPAN = "RENAMES_SPAN"
    SIBLING_OFFSET_SHIFT = "SIBLING_OFFSET_SHIFT"


class MemoryAliasMatch(BaseModel):
    """A single Memory Alias relationship inside the same storage section or buffer."""
    model_config = ConfigDict(populate_by_name=True)

    field_id: str
    field_name: str
    qualified_name: str
    kind: MemoryAliasKind
    byte_offset: int
    byte_length: int
    overlap_start: int
    overlap_end: int


class FieldFlowEdge(BaseModel):
    """Directed field-to-field dataflow edge extracted from a Procedure Division statement."""
    model_config = ConfigDict(populate_by_name=True)

    source_field_id: str
    target_field_id: str
    verb: str
    paragraph_name: str
    location: Optional[SourceLocation] = None
    is_projected_from_group: bool = False
    ref_mod_span: Optional[RefModSpan] = None


class FieldDataflowSummary(BaseModel):
    """Directed incoming and outgoing dataflow edges for a single DataField."""
    model_config = ConfigDict(populate_by_name=True)

    field_id: str
    incoming: List[FieldFlowEdge] = Field(default_factory=list)
    outgoing: List[FieldFlowEdge] = Field(default_factory=list)


class FieldValueDomain(BaseModel):
    """Observed static and procedural literal values associated with a DataField."""
    model_config = ConfigDict(populate_by_name=True)

    field_id: str
    initial_value: Optional[str] = None
    conditions_88: List[Condition88] = Field(default_factory=list)
    assigned_literals: List[str] = Field(default_factory=list)
    compared_literals: List[str] = Field(default_factory=list)


def _sanitize_id_field(value: Optional[str]) -> Optional[str]:
    """
    Strip ProLeap *>CE annotation markers from IDENTIFICATION DIVISION metadata fields.
    """
    if not value:
        return value
    cleaned = _PROLEAP_CE_TAG.sub("", value).strip().rstrip(".")
    cleaned = " ".join(cleaned.split())
    return cleaned if cleaned else None


def _extract_fallback_literals(text: Optional[str]) -> List[str]:
    """Extracts quoted, numeric, and figurative literals when statement literal_values is empty."""
    if not text:
        return []
    found: List[str] = []

    def _add(val: str) -> None:
        if val not in found:
            found.append(val)

    def _repl(match: _re.Match[str]) -> str:
        raw = match.group(1) if match.group(1) is not None else match.group(2)
        _add(raw.replace("''", "'").replace('""', '"'))
        return " "

    remainder = _RE_QUOTED_LIT.sub(_repl, text)
    for tok in _re.split(r"[^a-zA-Z0-9.+_-]+", remainder):
        t = tok.strip()
        if not t:
            continue
        up = t.upper()
        if up in _FIGURATIVE_LITERALS:
            _add(up)
        elif _RE_NUM_LIT.match(t):
            _add(t)
    return found


def _collect_elementary_slices(
    root: DataField,
    base_offset: Optional[int] = None,
) -> List[Tuple[DataField, int, int]]:
    """Returns elementary descendants with offsets relative to root.byte_offset."""
    origin = root.byte_offset if base_offset is None else base_offset
    if not root.children:
        if root.level == 66 or root.renames_from is not None:
            return []
        rel_start = root.byte_offset - origin
        return [(root, rel_start, rel_start + max(root.byte_length, 0))]

    leaves: List[Tuple[DataField, int, int]] = []
    for child in root.children:
        if child.level == 66 or child.renames_from is not None:
            continue
        leaves.extend(_collect_elementary_slices(child, origin))
    return leaves


def _partition_storage_clusters(roots: Sequence[DataField]) -> List[List[DataField]]:
    """
    Partitions top-level 01/77 storage records into independent memory clusters.
    Unrelated 01/77 records do not shift one another in memory; only groups joined
    by explicit REDEFINES, top-level Level-66 RENAMES, or overlapping byte ranges
    share physical storage aliases.
    """
    n = len(roots)
    if n <= 1:
        return [list(roots)] if n == 1 else []

    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    def collect_tokens(field: DataField, ids: Set[str], names: Set[str]) -> None:
        if field.id:
            ids.add(field.id)
        if field.name:
            names.add(field.name.upper().strip())
        for ch in field.children:
            collect_tokens(ch, ids, names)

    root_ids: List[Set[str]] = []
    root_names: List[Set[str]] = []
    for root in roots:
        ids: Set[str] = set()
        names: Set[str] = set()
        collect_tokens(root, ids, names)
        root_ids.append(ids)
        root_names.append(names)

    # 1. Explicit REDEFINES (bind to nearest preceding matching 01/77 root)
    for i, root in enumerate(roots):
        if root.redefines:
            target_up = root.redefines.upper().strip()
            for j in range(i - 1, -1, -1):
                if (roots[j].name or "").upper().strip() == target_up:
                    union(i, j)
                    break

    # 2. Top-level Level-66 RENAMES
    for i, root in enumerate(roots):
        is_renames = (
            root.level == 66
            or root.renames_from is not None
            or root.renames_from_field_id is not None
            or root.renames_thru_field_id is not None
        )
        if not is_renames:
            continue
        ref_ids = {
            rid for rid in (root.renames_from_field_id, root.renames_thru_field_id) if rid
        }
        ref_names = {
            rname.upper().strip() for rname in (root.renames_from, root.renames_thru) if rname
        }
        for j in range(n):
            if i == j:
                continue
            if (ref_ids & root_ids[j]) or (ref_names & root_names[j]):
                union(i, j)

    # 3. Physical byte-interval overlap sweep for roots with byte_length > 0
    intervals: List[Tuple[int, int, int]] = []
    for i, root in enumerate(roots):
        if root.byte_length > 0:
            intervals.append((root.byte_offset, root.byte_offset + root.byte_length, i))
    intervals.sort(key=lambda item: (item[0], item[1]))
    if intervals:
        cur_end, cur_idx = intervals[0][1], intervals[0][2]
        for start, end, idx in intervals[1:]:
            if start < cur_end:
                union(cur_idx, idx)
                if end > cur_end:
                    cur_end = end
                    cur_idx = idx
            else:
                cur_end = end
                cur_idx = idx

    clusters_by_rep: Dict[int, List[DataField]] = {}
    for i, root in enumerate(roots):
        clusters_by_rep.setdefault(find(i), []).append(root)
    return list(clusters_by_rep.values())


class ProgramModel(BaseModel):
    """The root canonical Intermediate Representation (IR) container."""
    model_config = ConfigDict(populate_by_name=True)

    ir_schema_version: int = Field(default=3, validation_alias=AliasChoices("irSchemaVersion", "ir_schema_version"))
    program_id: str = Field(default="", validation_alias=AliasChoices("programId", "program_id"))
    author: Optional[str] = None
    installation: Optional[str] = None
    date_written: Optional[str] = Field(default=None, validation_alias=AliasChoices("dateWritten", "date_written"))
    date_compiled: Optional[str] = Field(default=None, validation_alias=AliasChoices("dateCompiled", "date_compiled"))
    source_file_path: str = Field(default="", validation_alias=AliasChoices("sourceFile", "source_file_path", "source_file"))
    source_code: Optional[str] = Field(default=None, validation_alias=AliasChoices("sourceCode", "source_code"))
    format: str = "FIXED"
    data_dictionary: DataDictionary = Field(default_factory=DataDictionary, validation_alias=AliasChoices("dataDictionary", "data_dictionary"))
    using_parameters: List[UsingParameterBinding] = Field(default_factory=list, validation_alias=AliasChoices("usingParameters", "using_parameters"))
    giving_parameter: Optional[str] = Field(default=None, validation_alias=AliasChoices("givingParameter", "giving_parameter"))
    giving_field_id: Optional[str] = Field(default=None, validation_alias=AliasChoices("givingFieldId", "giving_field_id"))
    sections: List[SectionNode] = Field(default_factory=list)
    paragraphs: List[ParagraphNode] = Field(default_factory=list)
    asg_audit_summary: Optional[AsgAuditSummary] = Field(default=None, validation_alias=AliasChoices("asgAuditSummary", "asg_audit_summary"))

    # Precomputed in-memory indices for O(1) lookups
    _field_id_map: Dict[str, DataField] = PrivateAttr(default_factory=dict)
    _field_name_map: Dict[str, List[DataField]] = PrivateAttr(default_factory=dict)
    _field_qualified_map: Dict[str, DataField] = PrivateAttr(default_factory=dict)
    _paragraph_map: Dict[str, ParagraphNode] = PrivateAttr(default_factory=dict)
    _field_usage_index: Dict[str, List[str]] = PrivateAttr(default_factory=dict)
    _memory_alias_index: Dict[str, List[MemoryAliasMatch]] = PrivateAttr(default_factory=dict)
    _storage_cluster_map: Dict[str, str] = PrivateAttr(default_factory=dict)
    _storage_scopes: Dict[str, Tuple[List[DataField], Dict[str, Set[str]], Dict[str, Set[str]]]] = PrivateAttr(default_factory=dict)
    _incoming_flows: Dict[str, List[FieldFlowEdge]] = PrivateAttr(default_factory=dict)
    _outgoing_flows: Dict[str, List[FieldFlowEdge]] = PrivateAttr(default_factory=dict)
    _assigned_literals: Dict[str, List[str]] = PrivateAttr(default_factory=dict)
    _compared_literals: Dict[str, List[str]] = PrivateAttr(default_factory=dict)
    _db2_tables: List[Db2TableDeclaration] = PrivateAttr(default_factory=list)
    _db2_cursors: List[Db2CursorDeclaration] = PrivateAttr(default_factory=list)
    _db2_accesses: List[Db2SqlAccess] = PrivateAttr(default_factory=list)
    _adabas_accesses: List[AdabasCallAccess] = PrivateAttr(default_factory=list)
    _datastore_accesses: List[DataStoreAccess] = PrivateAttr(default_factory=list)

    def get_source_text(self) -> str:
        """Returns the raw source code text from memory or loads it from disk if available."""
        if self.source_code:
            return self.source_code
        if self.source_file_path:
            p = Path(self.source_file_path)
            if p.is_file():
                try:
                    return p.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    return ""
        return ""

    @model_validator(mode="before")
    @classmethod
    def normalize_paragraphs(cls, data: Any) -> Any:
        if isinstance(data, dict):
            paras = data.get("paragraphs")
            if isinstance(paras, dict):
                data["paragraphs"] = list(paras.values())
            for key in ("author", "installation", "dateWritten", "date_written",
                        "dateCompiled", "date_compiled"):
                if key in data:
                    data[key] = _sanitize_id_field(data[key])
        return data

    def model_post_init(self, __context: Any) -> None:
        self._rebuild_indices()

    def _rebuild_indices(self) -> None:
        """Constructs fast O(1) indices for fields, paragraphs, dataflow, Memory Aliases, and value domains."""
        field_id_map: Dict[str, DataField] = {}
        field_name_map: Dict[str, List[DataField]] = {}
        field_qualified_map: Dict[str, DataField] = {}
        condition_by_name: Dict[str, List[Condition88]] = {}
        primary_name = Path(self.source_file_path).name.lower() if self.source_file_path else ""

        # Backfill FD select_name / assign_to from FileControlEntry if omitted
        fc_by_select = {
            fc.select_name.upper().strip(): fc
            for fc in self.data_dictionary.file_controls
            if fc.select_name
        }
        fd_record_ids: Dict[str, List[str]] = {}
        for fd in self.data_dictionary.file_section:
            if not fd.select_name and fd.name and fd.name.upper().strip() in fc_by_select:
                fd.select_name = fd.name
            if fd.select_name and not fd.assign_to:
                fc = fc_by_select.get(fd.select_name.upper().strip())
                if fc:
                    fd.assign_to = fc.assign_to

        def index_field(f: DataField) -> None:
            if f.id:
                field_id_map[f.id] = f
            if (
                f.copybook_field_id is None
                and primary_name
                and f.location
                and f.location.source_file
                and Path(f.location.source_file).name.lower() != primary_name
            ):
                copy_stem = Path(f.location.source_file).stem.upper()
                f.copybook_field_id = f"{copy_stem}:L{f.location.start_line}"

            uname = f.name.upper().strip()
            field_name_map.setdefault(uname, []).append(f)
            if f.qualified_name:
                field_qualified_map[f.qualified_name.upper().strip()] = f

            for c88 in f.conditions:
                if f.id and not c88.parent_field_id:
                    c88.parent_field_id = f.id
                if f.id and not c88.id:
                    clean_c = _re.sub(r"[^a-zA-Z0-9_-]", "_", c88.name or "COND")
                    c88.id = f"{f.id}_88_{clean_c}"
                if not c88.value_intervals and c88.values:
                    for val in c88.values:
                        upper_v = val.upper()
                        if " THRU " in upper_v or " THROUGH " in upper_v:
                            parts = _re.split(r"\s+(?:THRU|THROUGH)\s+", val, maxsplit=1, flags=_re.IGNORECASE)
                            c88.value_intervals.append(
                                ConditionValueInterval(from_value=parts[0].strip(), thru_value=parts[1].strip())
                            )
                        else:
                            c88.value_intervals.append(ConditionValueInterval(from_value=val))
                if c88.name:
                    condition_by_name.setdefault(c88.name.upper().strip(), []).append(c88)

            for child in f.children:
                index_field(child)

        for ws in self.data_dictionary.working_storage_section:
            index_field(ws)
        for lk in self.data_dictionary.linkage_section:
            index_field(lk)
        for ls in self.data_dictionary.local_storage_section:
            index_field(ls)
        for fd in self.data_dictionary.file_section:
            rec_ids: List[str] = []
            for rec in fd.records:
                index_field(rec)
                if rec.id:
                    rec_ids.append(rec.id)
            if rec_ids:
                if fd.name:
                    fd_record_ids[fd.name.upper().strip()] = rec_ids
                if fd.select_name:
                    fd_record_ids[fd.select_name.upper().strip()] = rec_ids

        self._field_id_map = field_id_map
        self._field_name_map = field_name_map
        self._field_qualified_map = field_qualified_map
        self._paragraph_map = {p.name.upper().strip(): p for p in self.paragraphs}

        self._resolve_synthetic_renames(field_id_map, field_name_map)
        self._build_memory_alias_index(field_id_map)
        self._build_procedure_indices(field_id_map, fd_record_ids, condition_by_name)
        self._build_subsystem_indices()

    def _build_subsystem_indices(self) -> None:
        """Populates DB2 and Adabas subsystem indices and updates field usage references."""
        from cobolscope.subsystems import extract_adabas_semantics, extract_db2_semantics

        db2_tables, db2_cursors, db2_accesses, db2_stores = extract_db2_semantics(self)
        ada_accesses, ada_stores = extract_adabas_semantics(self)

        self._db2_tables = db2_tables
        self._db2_cursors = db2_cursors
        self._db2_accesses = db2_accesses
        self._adabas_accesses = ada_accesses
        self._datastore_accesses = [*db2_stores, *ada_stores]

        def _add_ref(fid: Optional[str], para_name: Optional[str]) -> None:
            if not fid or not para_name or para_name.startswith("SECTION:"):
                return
            p = self.get_paragraph(para_name)
            if p and p.section_parent and p.section_parent.strip().upper() != p.name.strip().upper():
                ref_label = f"{p.section_parent.strip()} > {p.name.strip()}"
            else:
                ref_label = para_name.strip()
            lst = self._field_usage_index.setdefault(fid, [])
            if ref_label not in lst:
                lst.append(ref_label)

        for sql_acc in db2_accesses:
            for hb in sql_acc.host_bindings:
                _add_ref(hb.cobol_field_id, sql_acc.paragraph_name)
                _add_ref(hb.indicator_field_id, sql_acc.paragraph_name)

        for ada_acc in ada_accesses:
            for arg_fid in (
                ada_acc.control_block_field_id,
                ada_acc.record_buffer_field_id,
                ada_acc.value_buffer_field_id,
                ada_acc.response_code_field_id,
            ):
                _add_ref(arg_fid, ada_acc.paragraph_name)
            for fb in ada_acc.field_bindings:
                _add_ref(fb.cobol_field_id, ada_acc.paragraph_name)

    def _resolve_synthetic_renames(
        self,
        field_id_map: Dict[str, DataField],
        field_name_map: Dict[str, List[DataField]],
    ) -> None:
        """Backfills byte spans for synthetic Level-66 RENAMES fields when length is 0."""
        for f in field_id_map.values():
            if (f.level == 66 or f.renames_from) and f.byte_length == 0 and f.renames_from:
                from_f = field_id_map.get(f.renames_from_field_id or "") or (
                    field_name_map.get(f.renames_from.upper().strip(), [None])[0]
                )
                thru_f = None
                if f.renames_thru:
                    thru_f = field_id_map.get(f.renames_thru_field_id or "") or (
                        field_name_map.get(f.renames_thru.upper().strip(), [None])[0]
                    )
                if from_f:
                    f.renames_from_field_id = from_f.id
                    f.byte_offset = from_f.byte_offset
                    f.relative_offset = from_f.relative_offset
                    if thru_f:
                        f.renames_thru_field_id = thru_f.id
                        span_end = thru_f.byte_offset + thru_f.byte_length
                        f.byte_length = max(span_end - from_f.byte_offset, from_f.byte_length)
                    else:
                        f.byte_length = from_f.byte_length
                    f.element_byte_length = f.byte_length

    def _build_memory_alias_index(self, field_id_map: Dict[str, DataField]) -> None:
        """Indexes storage scopes and cluster mappings so Memory Aliases can be resolved lazily per field."""
        cluster_map: Dict[str, str] = {}
        storage_scopes: Dict[str, Tuple[List[DataField], Dict[str, Set[str]], Dict[str, Set[str]]]] = {}

        labeled_scopes: List[Tuple[str, List[DataField]]] = []
        if self.data_dictionary.working_storage_section:
            for idx, cluster in enumerate(
                _partition_storage_clusters(self.data_dictionary.working_storage_section)
            ):
                labeled_scopes.append((f"WS:{idx}", cluster))
        if self.data_dictionary.local_storage_section:
            for idx, cluster in enumerate(
                _partition_storage_clusters(self.data_dictionary.local_storage_section)
            ):
                labeled_scopes.append((f"LS:{idx}", cluster))
        for idx, lk_root in enumerate(self.data_dictionary.linkage_section):
            labeled_scopes.append((f"LK:{idx}", [lk_root]))
        for idx, fd in enumerate(self.data_dictionary.file_section):
            if fd.records:
                labeled_scopes.append((f"FD:{idx}", fd.records))

        def walk_scope(
            field: DataField,
            anc: List[str],
            nodes: List[DataField],
            ancestors: Dict[str, Set[str]],
            descendants: Dict[str, Set[str]],
        ) -> Set[str]:
            fid = field.id
            desc: Set[str] = set()
            if fid:
                nodes.append(field)
                ancestors[fid] = set(anc)
            next_anc = anc + ([fid] if fid else [])
            for ch in field.children:
                ch_desc = walk_scope(ch, next_anc, nodes, ancestors, descendants)
                desc.update(ch_desc)
                if ch.id:
                    desc.add(ch.id)
            if fid:
                descendants[fid] = desc
            return desc

        for scope_label, roots in labeled_scopes:
            nodes: List[DataField] = []
            ancestors: Dict[str, Set[str]] = {}
            descendants: Dict[str, Set[str]] = {}

            for r in roots:
                walk_scope(r, [], nodes, ancestors, descendants)

            for node in nodes:
                if node.id:
                    cluster_map[node.id] = scope_label
            storage_scopes[scope_label] = (nodes, ancestors, descendants)

        self._memory_alias_index = {}
        self._storage_cluster_map = cluster_map
        self._storage_scopes = storage_scopes

    def _compute_memory_aliases_for_field(self, fid: str) -> List[MemoryAliasMatch]:
        """Computes MemoryAliasMatch entries for a single DataField inside its storage scope."""
        a = self._field_id_map.get(fid)
        scope_label = self._storage_cluster_map.get(fid)
        if a is None or not scope_label:
            return []
        scope_data = self._storage_scopes.get(scope_label)
        if scope_data is None:
            return []
        nodes, ancestors, descendants = scope_data
        a_id = a.id or fid
        a_start = a.byte_offset
        a_end = a.byte_offset + max(a.byte_length, 0)
        a_anc = ancestors.get(a_id, set())
        a_desc = descendants.get(a_id, set())
        a_is_renames = a.level == 66 or a.renames_from is not None
        matches: List[MemoryAliasMatch] = []

        for b in nodes:
            if not b.id or b.id == a_id:
                continue
            b_id = b.id
            b_start = b.byte_offset
            b_end = b.byte_offset + max(b.byte_length, 0)
            b_is_renames = b.level == 66 or b.renames_from is not None

            kind: Optional[MemoryAliasKind] = None
            ov_start = max(a_start, b_start)
            ov_end = min(a_end, b_end)

            if b_id in a_anc:
                kind = MemoryAliasKind.PARENT_GROUP
                ov_start, ov_end = a_start, a_end
            elif b_id in a_desc:
                kind = MemoryAliasKind.CHILD_FIELD
                ov_start, ov_end = b_start, b_end
            elif (a_is_renames or b_is_renames) and ov_start < ov_end:
                kind = MemoryAliasKind.RENAMES_SPAN
            elif ov_start < ov_end:
                kind = MemoryAliasKind.REDEFINES_OVERLAY
            elif not a_is_renames and not b_is_renames and b_start >= a_end:
                kind = MemoryAliasKind.SIBLING_OFFSET_SHIFT
                ov_start, ov_end = b_start, b_start

            if kind is not None:
                matches.append(MemoryAliasMatch(
                    field_id=b_id,
                    field_name=b.name,
                    qualified_name=b.qualified_name or b.name,
                    kind=kind,
                    byte_offset=b.byte_offset,
                    byte_length=b.byte_length,
                    overlap_start=ov_start,
                    overlap_end=ov_end,
                ))

        return matches

    def _build_procedure_indices(
        self,
        field_id_map: Dict[str, DataField],
        fd_record_ids: Dict[str, List[str]],
        condition_by_name: Dict[str, List[Condition88]],
    ) -> None:
        """Builds usage, directed field-to-field dataflow (with group projection), and value-domain indices."""
        usage: Dict[str, List[str]] = {}
        incoming: Dict[str, List[FieldFlowEdge]] = {}
        outgoing: Dict[str, List[FieldFlowEdge]] = {}
        assigned_lits: Dict[str, List[str]] = {}
        compared_lits: Dict[str, List[str]] = {}
        seen_edges: Set[Tuple[str, str, str, str, int, bool]] = set()

        def add_usage(fid: str, container_name: str) -> None:
            lst = usage.setdefault(fid, [])
            if container_name not in lst:
                lst.append(container_name)

        def add_edge(edge: FieldFlowEdge) -> None:
            line = edge.location.start_line if edge.location else 0
            key = (
                edge.source_field_id,
                edge.target_field_id,
                edge.verb,
                edge.paragraph_name,
                line,
                edge.is_projected_from_group,
            )
            if key in seen_edges:
                return
            seen_edges.add(key)
            outgoing.setdefault(edge.source_field_id, []).append(edge)
            incoming.setdefault(edge.target_field_id, []).append(edge)

        def add_lit(store: Dict[str, List[str]], fid: str, val: str) -> None:
            lst = store.setdefault(fid, [])
            if val not in lst:
                lst.append(val)

        def record_stmt(stmt: AnyStatementNode, container_name: str) -> None:
            src_ids = list(getattr(stmt, "source_field_ids", None) or [])
            tgt_ids = list(getattr(stmt, "target_field_ids", None) or [])
            verb = (getattr(stmt, "type", None) or "UNKNOWN").upper()
            loc = getattr(stmt, "location", None)

            # Synthetic Python ReadStatementNode support when Java didn't populate FD record IDs
            if isinstance(stmt, ReadStatementNode) and stmt.file:
                rec_ids = fd_record_ids.get(stmt.file.upper().strip(), [])
                if stmt.into:
                    for rid in rec_ids:
                        if rid not in src_ids:
                            src_ids.append(rid)
                    if not tgt_ids:
                        into_f = self.find_field(stmt.into)
                        if into_f and into_f.id:
                            tgt_ids.append(into_f.id)
                elif not tgt_ids:
                    for rid in rec_ids:
                        if rid not in tgt_ids:
                            tgt_ids.append(rid)

            for fid in src_ids + tgt_ids:
                add_usage(fid, container_name)

            # Index literal value domains
            lits = list(getattr(stmt, "literal_values", None) or [])
            if not lits:
                if isinstance(stmt, MoveStatementNode) and stmt.from_expr:
                    lits = _extract_fallback_literals(stmt.from_expr)
                elif isinstance(stmt, IfStatementNode) and stmt.condition:
                    lits = _extract_fallback_literals(stmt.condition)
            if not lits:
                for cname in getattr(stmt, "condition_88_names", None) or []:
                    for c88 in condition_by_name.get(cname.upper().strip(), []):
                        for v in c88.values:
                            if v not in lits:
                                lits.append(v)

            if lits:
                if verb in _MUTATING_VERBS:
                    for tid in tgt_ids:
                        for v in lits:
                            add_lit(assigned_lits, tid, v)
                if verb in _CONDITIONAL_VERBS:
                    for sid in src_ids:
                        for v in lits:
                            add_lit(compared_lits, sid, v)

            # CALL statements propagate parameters via CALL_PARAM / DATASTORE channels rather than intra-CALL cartesian flows
            if verb == "CALL":
                return

            # Index directed field-to-field flows and group projections
            ref_mods = list(getattr(stmt, "ref_modifications", None) or [])
            ref_by_fid = {rm.field_id: rm for rm in ref_mods if rm.field_id}
            is_corr = bool(getattr(stmt, "is_corresponding", False))

            for s_id in src_ids:
                for t_id in tgt_ids:
                    rm_match = ref_by_fid.get(s_id) or ref_by_fid.get(t_id)
                    add_edge(FieldFlowEdge(
                        source_field_id=s_id,
                        target_field_id=t_id,
                        verb=verb,
                        paragraph_name=container_name,
                        location=loc,
                        is_projected_from_group=False,
                        ref_mod_span=rm_match,
                    ))

                    s_field = field_id_map.get(s_id)
                    t_field = field_id_map.get(t_id)
                    if not s_field or not t_field:
                        continue
                    if not (s_field.children or t_field.children):
                        continue

                    if is_corr:
                        s_leaves = _collect_elementary_slices(s_field)
                        t_leaves = _collect_elementary_slices(t_field)
                        t_by_name: Dict[str, List[DataField]] = {}
                        for tl, _, _ in t_leaves:
                            t_by_name.setdefault(tl.name.upper().strip(), []).append(tl)
                        for sl, _, _ in s_leaves:
                            if not sl.id:
                                continue
                            for tl in t_by_name.get(sl.name.upper().strip(), []):
                                if tl.id and not (sl.id == s_id and tl.id == t_id):
                                    add_usage(sl.id, container_name)
                                    add_usage(tl.id, container_name)
                                    add_edge(FieldFlowEdge(
                                        source_field_id=sl.id,
                                        target_field_id=tl.id,
                                        verb=verb,
                                        paragraph_name=container_name,
                                        location=loc,
                                        is_projected_from_group=True,
                                    ))
                    else:
                        s_leaves = _collect_elementary_slices(s_field)
                        t_leaves = _collect_elementary_slices(t_field)
                        for sl, s_rs, s_re in s_leaves:
                            if not sl.id:
                                continue
                            for tl, t_rs, t_re in t_leaves:
                                if not tl.id or (sl.id == s_id and tl.id == t_id):
                                    continue
                                if max(s_rs, t_rs) < min(s_re, t_re):
                                    add_usage(sl.id, container_name)
                                    add_usage(tl.id, container_name)
                                    add_edge(FieldFlowEdge(
                                        source_field_id=sl.id,
                                        target_field_id=tl.id,
                                        verb=verb,
                                        paragraph_name=container_name,
                                        location=loc,
                                        is_projected_from_group=True,
                                    ))

        for p in self.paragraphs:
            if p.section_parent and p.section_parent.strip().upper() != p.name.strip().upper():
                ref_label = f"{p.section_parent.strip()} > {p.name.strip()}"
            else:
                ref_label = p.name.strip()
            for root_stmt in p.statements:
                for stmt in root_stmt.walk_tree():
                    record_stmt(stmt, ref_label)

        for s in self.sections:
            for root_stmt in s.statements:
                for stmt in root_stmt.walk_tree():
                    record_stmt(stmt, s.name.strip())

        self._field_usage_index = usage
        self._incoming_flows = incoming
        self._outgoing_flows = outgoing
        self._assigned_literals = assigned_lits
        self._compared_literals = compared_lits

    @property
    def paragraphs_map(self) -> Dict[str, ParagraphNode]:
        """Dictionary index for fast paragraph lookup by name."""
        return self._paragraph_map

    def get_paragraph(self, name: str) -> Optional[ParagraphNode]:
        """Retrieve paragraph by name in O(1) time."""
        return self._paragraph_map.get(name.upper().strip())

    def get_next_paragraph(self, current: Union[str, ParagraphNode]) -> Optional[ParagraphNode]:
        """Returns the physically subsequent paragraph in source execution order."""
        curr_name = current.name if isinstance(current, ParagraphNode) else current
        curr_name = curr_name.upper().strip()
        for i, p in enumerate(self.paragraphs):
            if p.name.upper().strip() == curr_name:
                if i + 1 < len(self.paragraphs):
                    return self.paragraphs[i + 1]
                return None
        return None

    def get_field_usage_index(self) -> Dict[str, List[str]]:
        """Returns the precomputed field usage index in O(1) time."""
        return self._field_usage_index

    def _resolve_field_id(self, field_id_or_name: str) -> Optional[str]:
        if field_id_or_name in self._field_id_map:
            return field_id_or_name
        f = self.find_field(field_id_or_name)
        return f.id if f and f.id else None

    def get_field_references(self, field_id_or_name: str) -> List[ParagraphNode]:
        """Returns all ParagraphNode instances that reference the specified field in O(1) time."""
        para_names = self._field_usage_index.get(field_id_or_name, [])
        if not para_names:
            fid = self._resolve_field_id(field_id_or_name)
            if fid:
                para_names = self._field_usage_index.get(fid, [])
        paras: List[ParagraphNode] = []
        seen_names: Set[str] = set()
        for name in para_names:
            if name.startswith("SECTION:"):
                continue
            para_key = name.split(" > ", 1)[1].strip() if " > " in name else name.strip()
            p = self.get_paragraph(para_key)
            if p and p.name.upper() not in seen_names:
                seen_names.add(p.name.upper())
                paras.append(p)
        return paras

    def get_field_dataflow(self, field_id_or_name: str) -> FieldDataflowSummary:
        """Returns directed incoming and outgoing FieldFlowEdge records for a DataField."""
        fid = self._resolve_field_id(field_id_or_name) or field_id_or_name
        return FieldDataflowSummary(
            field_id=fid,
            incoming=list(self._incoming_flows.get(fid, [])),
            outgoing=list(self._outgoing_flows.get(fid, [])),
        )

    def get_memory_aliases(self, field_id_or_name: str) -> List[MemoryAliasMatch]:
        """Returns all Memory Alias matches in the same storage section or buffer."""
        fid = self._resolve_field_id(field_id_or_name) or field_id_or_name
        cached = self._memory_alias_index.get(fid)
        if cached is None:
            cached = self._compute_memory_aliases_for_field(fid)
            self._memory_alias_index[fid] = cached
        return list(cached)

    def get_storage_cluster_id(self, field_id: str) -> Optional[str]:
        """Returns the deterministic physical storage cluster ID for a DataField."""
        fid = self._resolve_field_id(field_id) or field_id
        return self._storage_cluster_map.get(fid)

    def get_field_value_domain(self, field_id_or_name: str) -> FieldValueDomain:
        """Returns observed initial, Condition-88, assigned, and compared literals for a DataField."""
        fid = self._resolve_field_id(field_id_or_name) or field_id_or_name
        field = self._field_id_map.get(fid)
        return FieldValueDomain(
            field_id=fid,
            initial_value=field.value if field else None,
            conditions_88=list(field.conditions_88) if field else [],
            assigned_literals=list(self._assigned_literals.get(fid, [])),
            compared_literals=list(self._compared_literals.get(fid, [])),
        )

    def get_db2_tables(self) -> List[Db2TableDeclaration]:
        """Returns DB2 table declarations extracted from DECLARE TABLE / DCLGEN blocks."""
        return list(self._db2_tables)

    def get_db2_accesses(self) -> List[Db2SqlAccess]:
        """Returns structured DB2 SQL operations and host-variable bindings."""
        return list(self._db2_accesses)

    def get_adabas_accesses(self) -> List[AdabasCallAccess]:
        """Returns decoded Adabas CALL accesses and Record/Value buffer bindings."""
        return list(self._adabas_accesses)

    def get_datastore_accesses(self) -> List[DataStoreAccess]:
        """Returns uniform DB2 and Adabas datastore read/write/filter accesses."""
        return list(self._datastore_accesses)

    def get_record_layouts(
        self,
        file_mappings: Optional[List[Any]] = None,
        hide_fillers: bool = False,
    ) -> List[Any]:
        """Deterministically extracts File Section and READ INTO / WRITE FROM record layouts."""
        from .records import extract_program_record_layouts

        return extract_program_record_layouts(
            self,
            file_mappings=file_mappings,
            hide_fillers=hide_fillers,
        )

    @property
    def file_controls(self) -> List[Any]:
        """Returns the file control entries declared in data dictionary."""
        return self.data_dictionary.file_controls if self.data_dictionary else []

    @property
    def file_control(self) -> List[Any]:
        """Alias for file_controls."""
        return self.file_controls

    def get_field_by_id(self, field_id: str) -> Optional[DataField]:
        """Retrieves a DataField by its canonical field ID in O(1) time."""
        return self._field_id_map.get(field_id)

    def iter_fields(self) -> List[DataField]:
        """Returns all indexed DataField entries across all DATA DIVISION sections."""
        return list(self._field_id_map.values())

    def find_fields(self, name: str) -> List[DataField]:
        """Find all field definitions matching the given simple name in O(1) time."""
        return self._field_name_map.get(name.upper().strip(), [])

    def find_field(self, name_or_path: str) -> Optional[DataField]:
        """
        Find a field using either a simple name or a qualified path.
        Supports:
          - Qualified path: "WS-CUSTOMER-RECORD.WS-CUST-ID"
          - COBOL qualification: "WS-CUST-ID OF WS-CUSTOMER-RECORD"
          - Simple name: "WS-CUST-ID" (returns first match)
        """
        clean_path = name_or_path.strip()

        if " OF " in clean_path.upper() or " IN " in clean_path.upper():
            parts = [p.strip() for p in _re.split(r"\s+(?:OF|IN)\s+", clean_path, flags=_re.IGNORECASE)]
            clean_path = ".".join(reversed(parts))

        target = clean_path.upper()

        if target in self._field_qualified_map:
            return self._field_qualified_map[target]

        if target in self._field_id_map:
            return self._field_id_map[target]

        simple_matches = self._field_name_map.get(target)
        if simple_matches:
            return simple_matches[0]

        target_suffix = "." + target
        for qname, field in self._field_qualified_map.items():
            if qname.endswith(target_suffix):
                return field

        return None

    def to_json(self, indent: int = 2) -> str:
        """Serializes the canonical IR into formatted JSON."""
        return self.model_dump_json(indent=indent, by_alias=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ProgramModel:
        return cls.model_validate(data)

    @classmethod
    def from_json(cls, json_str: str) -> ProgramModel:
        return cls.model_validate_json(json_str)
