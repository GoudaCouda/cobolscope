"""
Deterministic Input/Output Record Layout Domain Models & Extractor.
Derives 1-based COBOL / SDSF / IBM File Manager record layouts from
File Section FD/SD entries and associated Working-Storage buffers
(READ ... INTO, WRITE/REWRITE ... FROM, and raw-buffer MOVE flows).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Set, Tuple

from pydantic import BaseModel, ConfigDict, Field

from .data import DataField, FileControlEntry, FileDescriptionEntry
from .pic import infer_logical_type
from .statements import (
    DeleteStatementNode,
    OpenStatementNode,
    ReadStatementNode,
    RewriteStatementNode,
    WriteStatementNode,
)

if TYPE_CHECKING:
    from .program import ProgramModel

RecordDirection = Literal["INPUT", "OUTPUT", "I-O", "UNKNOWN"]
RecordLayoutSource = Literal[
    "FD_RECORD",
    "READ_INTO",
    "WRITE_FROM",
    "REWRITE_FROM",
    "MOVE_FROM_FD",
    "MOVE_TO_FD",
]

_RE_ASSIGN_CLEAN = re.compile(r"^(?:(?:UT|DA|UR|SQ)-(?:S|D|I|R)-)?(.+)$", re.IGNORECASE)
_RE_TOKEN = re.compile(r"[A-Za-z0-9#@$_-]+")
_OPEN_MODIFIERS = {"REVERSED", "WITH", "NO", "REWIND", "LOCK"}
_DIRECTION_ORDER: Dict[str, int] = {
    "INPUT": 0,
    "I-O": 1,
    "OUTPUT": 2,
    "UNKNOWN": 3,
}


def _clean_assign_to(assign_to: Optional[str]) -> str:
    if not assign_to:
        return ""
    val = assign_to.strip().strip("'\"").strip().upper()
    m = _RE_ASSIGN_CLEAN.match(val)
    return m.group(1).strip() if m else val


def _format_pos_range(start_pos: int, end_pos: int, byte_length: int) -> str:
    if byte_length <= 0 or start_pos == end_pos:
        return str(start_pos)
    return f"{start_pos}-{end_pos}"


def _format_occurs(field: DataField) -> str:
    if not field.occurs_max:
        return ""
    if field.occurs_min and field.occurs_min != field.occurs_max:
        occurs_str = f"{field.occurs_min} TO {field.occurs_max}"
    else:
        occurs_str = str(field.occurs_max)
    if field.depending_on:
        occurs_str += f" (DEPENDING ON {field.depending_on})"
    if field.indexed_by:
        occurs_str += f" [INDEXED BY {', '.join(field.indexed_by)}]"
    return occurs_str


class RecordFieldSlot(BaseModel):
    """Single horizontal byte-span slot within a record layout track (1-based positions)."""

    model_config = ConfigDict(populate_by_name=True)

    field_id: str = ""
    field_name: str = ""
    qualified_name: str = ""
    level: int = 1
    start_pos: int = 1
    end_pos: int = 1
    byte_offset: int = 0
    byte_length: int = 0
    element_byte_length: int = 0
    pic: str = ""
    usage: str = "DISPLAY"
    logical_type: str = ""
    occurs: str = ""
    redefines: str = ""
    is_filler: bool = False
    start_line: int = 0
    end_line: int = 0
    conditions_88: List[Dict[str, Any]] = Field(default_factory=list)

    @property
    def pos_range(self) -> str:
        return _format_pos_range(self.start_pos, self.end_pos, self.byte_length)


class RecordLayoutTrack(BaseModel):
    """Horizontal track of non-overlapping field slots (PRIMARY, REDEFINES overlay, or OCCURS element)."""

    model_config = ConfigDict(populate_by_name=True)

    track_kind: Literal["PRIMARY", "REDEFINES", "OCCURS_ELEMENT"] = "PRIMARY"
    label: str = "Primary Layout"
    redefines_target: Optional[str] = None
    start_pos: int = 1
    end_pos: int = 0
    slots: List[RecordFieldSlot] = Field(default_factory=list)


class RecordLayout(BaseModel):
    """Complete deterministic record layout with I/O direction, provenance, and 1-based byte tracks."""

    model_config = ConfigDict(populate_by_name=True)

    program_id: str = ""
    fd_name: str = ""
    select_name: str = ""
    assign_to: str = ""
    record_name: str = ""
    record_field_id: str = ""
    direction: RecordDirection = "UNKNOWN"
    direction_sources: List[str] = Field(default_factory=list)
    layout_source: RecordLayoutSource = "FD_RECORD"
    associated_fd_record: Optional[str] = None
    is_raw_buffer: bool = False
    byte_length: int = 0
    fd_byte_length: Optional[int] = None
    length_mismatch: bool = False
    recording_mode: Optional[str] = None
    dd_names: List[str] = Field(default_factory=list)
    dsns: List[str] = Field(default_factory=list)
    tracks: List[RecordLayoutTrack] = Field(default_factory=list)


def _make_slot(field: DataField, origin_offset: int) -> RecordFieldSlot:
    rel_0 = (field.byte_offset - origin_offset) if field.byte_offset >= origin_offset else field.relative_offset
    rel_0 = max(rel_0, 0)
    length = max(field.byte_length, 0)
    start_pos = rel_0 + 1
    end_pos = rel_0 + length if length > 0 else start_pos
    c88_list = [{"name": c.name, "values": list(c.values)} for c in field.conditions_88]
    return RecordFieldSlot(
        field_id=field.id or "",
        field_name=field.name,
        qualified_name=field.qualified_name or field.name,
        level=field.level,
        start_pos=start_pos,
        end_pos=end_pos,
        byte_offset=rel_0,
        byte_length=length,
        element_byte_length=field.element_byte_length or length,
        pic=field.pic or "",
        usage=field.usage or "DISPLAY",
        logical_type=infer_logical_type(field),
        occurs=_format_occurs(field),
        redefines=field.redefines or "",
        is_filler=field.is_filler,
        start_line=field.location.start_line if field.location else 0,
        end_line=field.location.end_line if field.location else 0,
        conditions_88=c88_list,
    )


def _collect_slots(
    node: DataField,
    origin_offset: int,
    primary_slots: List[RecordFieldSlot],
    extra_tracks: List[RecordLayoutTrack],
    hide_fillers: bool,
    is_root: bool = False,
) -> None:
    if node.level == 66 or node.renames_from is not None:
        return
    if hide_fillers and node.is_filler:
        return

    if not is_root and node.redefines:
        overlay_slots: List[RecordFieldSlot] = []
        _collect_slots(
            node,
            origin_offset,
            overlay_slots,
            extra_tracks,
            hide_fillers=hide_fillers,
            is_root=True,
        )
        if overlay_slots:
            overlay_slots.sort(key=lambda s: (s.start_pos, s.end_pos))
            rel_0 = (node.byte_offset - origin_offset) if node.byte_offset >= origin_offset else node.relative_offset
            rel_0 = max(rel_0, 0)
            length = max(node.byte_length, 0)
            t_start = rel_0 + 1
            t_end = (rel_0 + length) if length > 0 else max((s.end_pos for s in overlay_slots), default=t_start)
            pos_label = _format_pos_range(t_start, t_end, length)
            extra_tracks.append(
                RecordLayoutTrack(
                    track_kind="REDEFINES",
                    label=f"REDEFINES {node.redefines} (Pos {pos_label})",
                    redefines_target=node.redefines,
                    start_pos=t_start,
                    end_pos=t_end,
                    slots=overlay_slots,
                )
            )
        return

    if not is_root and node.occurs_max and node.occurs_max > 1 and node.children:
        primary_slots.append(_make_slot(node, origin_offset))
        elem_slots: List[RecordFieldSlot] = []
        elem_origin = node.byte_offset
        for child in node.children:
            _collect_slots(
                child,
                elem_origin,
                elem_slots,
                extra_tracks,
                hide_fillers=hide_fillers,
                is_root=False,
            )
        if elem_slots:
            elem_slots.sort(key=lambda s: (s.start_pos, s.end_pos))
            elem_len = node.element_byte_length or (
                node.byte_length // node.occurs_max if node.occurs_max else node.byte_length
            )
            elem_end = max(elem_len, max((s.end_pos for s in elem_slots), default=1))
            extra_tracks.append(
                RecordLayoutTrack(
                    track_kind="OCCURS_ELEMENT",
                    label=f"OCCURS {node.name} Element ({node.occurs_max}x, Pos 1-{elem_end})",
                    start_pos=1,
                    end_pos=elem_end,
                    slots=elem_slots,
                )
            )
        return

    if not node.children:
        primary_slots.append(_make_slot(node, origin_offset))
        return

    for child in node.children:
        _collect_slots(
            child,
            origin_offset,
            primary_slots,
            extra_tracks,
            hide_fillers=hide_fillers,
            is_root=False,
        )


def _build_record_tracks(root: DataField, hide_fillers: bool = False) -> List[RecordLayoutTrack]:
    primary_slots: List[RecordFieldSlot] = []
    extra_tracks: List[RecordLayoutTrack] = []
    _collect_slots(
        root,
        root.byte_offset,
        primary_slots,
        extra_tracks,
        hide_fillers=hide_fillers,
        is_root=True,
    )
    primary_slots.sort(key=lambda s: (s.start_pos, s.end_pos))
    primary_end = max(
        max(root.byte_length, 0),
        max((s.end_pos for s in primary_slots), default=0),
    )
    tracks: List[RecordLayoutTrack] = []
    if primary_slots or not extra_tracks:
        tracks.append(
            RecordLayoutTrack(
                track_kind="PRIMARY",
                label="Primary Layout",
                start_pos=1,
                end_pos=primary_end,
                slots=primary_slots,
            )
        )
    tracks.extend(extra_tracks)
    return tracks


def _get_mapping_attr(mapping: Any, key: str, default: Any = None) -> Any:
    if isinstance(mapping, dict):
        return mapping.get(key, default)
    return getattr(mapping, key, default)


def _resolve_ws_field(
    program: ProgramModel,
    candidate_ids: List[str],
    expr_text: Optional[str],
    all_fd_ids: Set[str],
) -> Optional[DataField]:
    for fid in candidate_ids:
        if fid and fid not in all_fd_ids:
            f = program.get_field_by_id(fid)
            if f is not None:
                return f
    if expr_text:
        cleaned = expr_text.strip()
        f = program.find_field(cleaned)
        if f is not None and (not f.id or f.id not in all_fd_ids):
            return f
        tokens = _RE_TOKEN.findall(cleaned)
        if tokens:
            f = program.find_field(tokens[0])
            if f is not None and (not f.id or f.id not in all_fd_ids):
                return f
    return None


def extract_program_record_layouts(
    program: ProgramModel,
    file_mappings: Optional[List[Any]] = None,
    hide_fillers: bool = False,
) -> List[RecordLayout]:
    """
    Deterministically extracts Input/Output/I-O record layouts from a ProgramModel,
    combining File Section FDs, COBOL OPEN/READ/WRITE/REWRITE/DELETE statements,
    optional JCL file_mappings, and READ INTO / WRITE FROM / MOVE Working-Storage buffers.
    """
    dd = program.data_dictionary
    if not dd or not dd.file_section:
        return []

    fds: List[FileDescriptionEntry] = list(dd.file_section)
    fc_by_select: Dict[str, FileControlEntry] = {
        fc.select_name.upper().strip(): fc
        for fc in dd.file_controls
        if fc.select_name
    }

    handle_to_fd_idx: Dict[str, int] = {}
    rec_name_to_fd: Dict[str, Tuple[int, DataField]] = {}
    rec_id_to_fd: Dict[str, Tuple[int, DataField]] = {}
    all_fd_ids: Set[str] = set()

    def _index_fd_subtree(node: DataField, fd_idx: int, top_rec: DataField) -> None:
        if node.id:
            all_fd_ids.add(node.id)
            rec_id_to_fd[node.id] = (fd_idx, top_rec)
        for ch in node.children:
            _index_fd_subtree(ch, fd_idx, top_rec)

    for idx, fd in enumerate(fds):
        if fd.name:
            handle_to_fd_idx.setdefault(fd.name.upper().strip(), idx)
        if fd.select_name:
            handle_to_fd_idx.setdefault(fd.select_name.upper().strip(), idx)
        if fd.assign_to:
            cleaned = _clean_assign_to(fd.assign_to)
            if cleaned:
                handle_to_fd_idx.setdefault(cleaned, idx)
        sel_key = (fd.select_name or fd.name or "").upper().strip()
        fc = fc_by_select.get(sel_key)
        if fc:
            if fc.select_name:
                handle_to_fd_idx.setdefault(fc.select_name.upper().strip(), idx)
            if fc.assign_to:
                cleaned_fc = _clean_assign_to(fc.assign_to)
                if cleaned_fc:
                    handle_to_fd_idx.setdefault(cleaned_fc, idx)

        for rec in fd.records:
            if rec.name:
                rec_name_to_fd.setdefault(rec.name.upper().strip(), (idx, rec))
            _index_fd_subtree(rec, idx, rec)

    has_input: Dict[int, bool] = {i: False for i in range(len(fds))}
    has_output: Dict[int, bool] = {i: False for i in range(len(fds))}
    dir_sources: Dict[int, List[str]] = {i: [] for i in range(len(fds))}
    dd_names_by_fd: Dict[int, List[str]] = {i: [] for i in range(len(fds))}
    dsns_by_fd: Dict[int, List[str]] = {i: [] for i in range(len(fds))}
    ws_assocs: Dict[int, List[Tuple[DataField, RecordLayoutSource, Optional[DataField]]]] = {
        i: [] for i in range(len(fds))
    }

    def _add_prov(fd_idx: int, label: str) -> None:
        if label not in dir_sources[fd_idx]:
            dir_sources[fd_idx].append(label)

    # 1. Inspect Procedure Division I/O statements deterministically
    all_roots = []
    for p in program.paragraphs:
        all_roots.extend(p.statements)
    for s in program.sections:
        all_roots.extend(s.statements)

    for root_stmt in all_roots:
        for stmt in root_stmt.walk_tree():
            if isinstance(stmt, OpenStatementNode):
                text = (stmt.expression or stmt.raw_text or "").upper()
                tokens = _RE_TOKEN.findall(text)
                mode: Optional[str] = None
                for tok in tokens:
                    if tok == "OPEN":
                        continue
                    if tok in ("INPUT", "OUTPUT", "EXTEND", "I-O"):
                        mode = tok
                        continue
                    if tok in _OPEN_MODIFIERS:
                        continue
                    if mode and tok in handle_to_fd_idx:
                        fd_idx = handle_to_fd_idx[tok]
                        if mode == "INPUT":
                            has_input[fd_idx] = True
                        elif mode in ("OUTPUT", "EXTEND"):
                            has_output[fd_idx] = True
                        elif mode == "I-O":
                            has_input[fd_idx] = True
                            has_output[fd_idx] = True
                        _add_prov(fd_idx, f"OPEN {mode}")

            elif isinstance(stmt, ReadStatementNode):
                fd_idx: Optional[int] = None
                matched_rec: Optional[DataField] = None
                if stmt.file:
                    fd_idx = handle_to_fd_idx.get(stmt.file.upper().strip())
                if fd_idx is None:
                    for fid in (stmt.source_field_ids or []) + (stmt.target_field_ids or []):
                        if fid in rec_id_to_fd:
                            fd_idx, matched_rec = rec_id_to_fd[fid]
                            break
                if fd_idx is not None:
                    has_input[fd_idx] = True
                    _add_prov(fd_idx, "READ")
                    if matched_rec is None and fds[fd_idx].records:
                        matched_rec = fds[fd_idx].records[0]
                    if stmt.into:
                        ws_field = _resolve_ws_field(
                            program,
                            list(stmt.target_field_ids or []),
                            stmt.into,
                            all_fd_ids,
                        )
                        if ws_field is not None:
                            ws_assocs[fd_idx].append((ws_field, "READ_INTO", matched_rec))

            elif isinstance(stmt, (WriteStatementNode, RewriteStatementNode)):
                fd_idx = None
                matched_rec = None
                for fid in stmt.target_field_ids or []:
                    if fid in rec_id_to_fd:
                        fd_idx, matched_rec = rec_id_to_fd[fid]
                        break
                if fd_idx is None and stmt.record:
                    rec_key = stmt.record.upper().strip()
                    hit = rec_name_to_fd.get(rec_key)
                    if hit is None:
                        rec_tokens = _RE_TOKEN.findall(rec_key)
                        if rec_tokens:
                            hit = rec_name_to_fd.get(rec_tokens[0])
                    if hit is not None:
                        fd_idx, matched_rec = hit
                if fd_idx is not None:
                    if isinstance(stmt, RewriteStatementNode):
                        has_input[fd_idx] = True
                        has_output[fd_idx] = True
                        _add_prov(fd_idx, "REWRITE")
                        assoc_src: RecordLayoutSource = "REWRITE_FROM"
                    else:
                        has_output[fd_idx] = True
                        _add_prov(fd_idx, "WRITE")
                        assoc_src = "WRITE_FROM"
                    if stmt.from_expr:
                        ws_field = _resolve_ws_field(
                            program,
                            list(stmt.source_field_ids or []),
                            stmt.from_expr,
                            all_fd_ids,
                        )
                        if ws_field is not None:
                            ws_assocs[fd_idx].append((ws_field, assoc_src, matched_rec))

            elif isinstance(stmt, DeleteStatementNode):
                text = (stmt.expression or stmt.raw_text or "").upper()
                for tok in _RE_TOKEN.findall(text):
                    if tok in handle_to_fd_idx:
                        fd_idx = handle_to_fd_idx[tok]
                        has_input[fd_idx] = True
                        has_output[fd_idx] = True
                        _add_prov(fd_idx, "DELETE")

    # 2. Merge optional JCL file_mappings
    for mapping in file_mappings or []:
        fd_name = (_get_mapping_attr(mapping, "fd_name") or "").upper().strip()
        sel_name = (_get_mapping_attr(mapping, "select_name") or "").upper().strip()
        assign_clean = _clean_assign_to(_get_mapping_attr(mapping, "assign_to"))
        fd_idx = (
            handle_to_fd_idx.get(fd_name)
            if fd_name in handle_to_fd_idx
            else handle_to_fd_idx.get(sel_name)
            if sel_name in handle_to_fd_idx
            else handle_to_fd_idx.get(assign_clean)
        )
        if fd_idx is None:
            continue
        dd_name = _get_mapping_attr(mapping, "dd_name")
        if dd_name and dd_name not in dd_names_by_fd[fd_idx]:
            dd_names_by_fd[fd_idx].append(dd_name)
        dsn = _get_mapping_attr(mapping, "dsn")
        if dsn and dsn not in dsns_by_fd[fd_idx]:
            dsns_by_fd[fd_idx].append(dsn)
        raw_io = _get_mapping_attr(mapping, "io_type", "")
        io_val = (raw_io.value if hasattr(raw_io, "value") else str(raw_io)).upper().strip()
        if io_val == "INPUT":
            has_input[fd_idx] = True
            _add_prov(fd_idx, "JCL:INPUT")
        elif io_val == "OUTPUT":
            has_output[fd_idx] = True
            _add_prov(fd_idx, "JCL:OUTPUT")
        elif io_val in ("INOUT", "I-O"):
            has_input[fd_idx] = True
            has_output[fd_idx] = True
            _add_prov(fd_idx, "JCL:INOUT")

    # 3. Resolve direction per FD and apply MOVE fallback for opaque raw FD buffers
    fd_directions: Dict[int, RecordDirection] = {}
    for idx, fd in enumerate(fds):
        if has_input[idx] and has_output[idx]:
            fd_dir: RecordDirection = "I-O"
        elif has_input[idx]:
            fd_dir = "INPUT"
        elif has_output[idx]:
            fd_dir = "OUTPUT"
        else:
            fd_dir = "UNKNOWN"
        fd_directions[idx] = fd_dir

        for fd_rec in fd.records:
            if fd_rec.children or not fd_rec.id:
                continue
            already_has_io_assoc = any(
                assoc_rec is None or (assoc_rec.id == fd_rec.id or assoc_rec.name == fd_rec.name)
                for _, _, assoc_rec in ws_assocs[idx]
            )
            if already_has_io_assoc:
                continue
            df = program.get_field_dataflow(fd_rec.id)
            if fd_dir in ("OUTPUT", "I-O"):
                for edge in df.incoming:
                    if edge.verb != "MOVE" or edge.is_projected_from_group:
                        continue
                    src = program.get_field_by_id(edge.source_field_id)
                    if src is not None and (not src.id or src.id not in all_fd_ids) and src.children:
                        ws_assocs[idx].append((src, "MOVE_TO_FD", fd_rec))
            if fd_dir in ("INPUT", "I-O"):
                for edge in df.outgoing:
                    if edge.verb != "MOVE" or edge.is_projected_from_group:
                        continue
                    tgt = program.get_field_by_id(edge.target_field_id)
                    if tgt is not None and (not tgt.id or tgt.id not in all_fd_ids) and tgt.children:
                        ws_assocs[idx].append((tgt, "MOVE_FROM_FD", fd_rec))

    # 4. Assemble RecordLayout objects
    layouts_with_sort: List[Tuple[Tuple[int, int, int, int], RecordLayout]] = []
    for fd_idx, fd in enumerate(fds):
        fd_dir = fd_directions[fd_idx]
        sel_name = fd.select_name or ""
        assign_to = fd.assign_to or ""
        if not assign_to and sel_name.upper().strip() in fc_by_select:
            assign_to = fc_by_select[sel_name.upper().strip()].assign_to or ""

        # Deduplicate WS associations
        dedup_assocs: List[Tuple[DataField, RecordLayoutSource, Optional[DataField]]] = []
        seen_assoc_keys: Set[Tuple[str, str]] = set()
        for ws_field, src_kind, assoc_fd_rec in ws_assocs[fd_idx]:
            key = (ws_field.id or ws_field.qualified_name or ws_field.name, src_kind)
            if key in seen_assoc_keys:
                continue
            seen_assoc_keys.add(key)
            dedup_assocs.append((ws_field, src_kind, assoc_fd_rec))

        has_structured_assoc = any(bool(ws_f.children) for ws_f, _, _ in dedup_assocs)
        seq = 0

        for fd_rec in fd.records:
            is_raw = bool(not fd_rec.children and has_structured_assoc)
            tracks = _build_record_tracks(fd_rec, hide_fillers=hide_fillers)
            layouts_with_sort.append(
                (
                    (_DIRECTION_ORDER[fd_dir], fd_idx, 1 if is_raw else 0, seq),
                    RecordLayout(
                        program_id=program.program_id,
                        fd_name=fd.name,
                        select_name=sel_name,
                        assign_to=assign_to,
                        record_name=fd_rec.name,
                        record_field_id=fd_rec.id or "",
                        direction=fd_dir,
                        direction_sources=list(dir_sources[fd_idx]),
                        layout_source="FD_RECORD",
                        is_raw_buffer=is_raw,
                        byte_length=max(fd_rec.byte_length, 0),
                        recording_mode=fd.recording_mode,
                        dd_names=list(dd_names_by_fd[fd_idx]),
                        dsns=list(dsns_by_fd[fd_idx]),
                        tracks=tracks,
                    ),
                )
            )
            seq += 1

        for ws_field, src_kind, assoc_fd_rec in dedup_assocs:
            eff_dir = fd_dir
            if eff_dir == "UNKNOWN":
                if src_kind in ("READ_INTO", "MOVE_FROM_FD"):
                    eff_dir = "INPUT"
                elif src_kind in ("WRITE_FROM", "MOVE_TO_FD"):
                    eff_dir = "OUTPUT"
                elif src_kind == "REWRITE_FROM":
                    eff_dir = "I-O"
            fd_len = max(assoc_fd_rec.byte_length, 0) if assoc_fd_rec else None
            ws_len = max(ws_field.byte_length, 0)
            mismatch = bool(fd_len and ws_len and fd_len != ws_len)
            tracks = _build_record_tracks(ws_field, hide_fillers=hide_fillers)
            layouts_with_sort.append(
                (
                    (_DIRECTION_ORDER[eff_dir], fd_idx, 0, seq),
                    RecordLayout(
                        program_id=program.program_id,
                        fd_name=fd.name,
                        select_name=sel_name,
                        assign_to=assign_to,
                        record_name=ws_field.name,
                        record_field_id=ws_field.id or "",
                        direction=eff_dir,
                        direction_sources=list(dir_sources[fd_idx]),
                        layout_source=src_kind,
                        associated_fd_record=assoc_fd_rec.name if assoc_fd_rec else None,
                        is_raw_buffer=False,
                        byte_length=ws_len,
                        fd_byte_length=fd_len,
                        length_mismatch=mismatch,
                        recording_mode=fd.recording_mode,
                        dd_names=list(dd_names_by_fd[fd_idx]),
                        dsns=list(dsns_by_fd[fd_idx]),
                        tracks=tracks,
                    ),
                )
            )
            seq += 1

    layouts_with_sort.sort(key=lambda item: item[0])
    return [rl for _, rl in layouts_with_sort]
