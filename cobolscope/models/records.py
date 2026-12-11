"""
Deterministic Input/Output Record Layout Domain Models & Extractor.
Derives 1-based COBOL / SDSF / IBM File Manager record layouts from
File Section FD/SD entries and associated Working-Storage buffers
(READ ... INTO, WRITE/REWRITE ... FROM, and raw-buffer MOVE flows).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, ConfigDict, Field

from .data import DataField, FileControlEntry, FileDescriptionEntry
from .pic import expand_pic_repetitions, infer_logical_type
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
_RE_NUMERIC_LIT = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_FIGURATIVE_CONSTANTS = {
    "SPACE", "SPACES", "ZERO", "ZEROS", "ZEROES",
    "HIGH-VALUE", "HIGH-VALUES", "LOW-VALUE", "LOW-VALUES",
    "QUOTE", "QUOTES", "NULL", "NULLS",
}
_OPEN_MODIFIERS = {"REVERSED", "WITH", "NO", "REWIND", "LOCK"}
_DIRECTION_ORDER: Dict[str, int] = {
    "INPUT": 0,
    "I-O": 1,
    "OUTPUT": 2,
    "UNKNOWN": 3,
}


def fm_data_type(field: DataField) -> str:
    """Maps a COBOL DataField to IBM File Manager type code (AN, ZD, PD, BI, FP)."""
    usage = (field.usage or "DISPLAY").upper()
    pic = (field.pic or "").upper()
    if "COMP-3" in usage or "PACKED" in usage:
        return "PD"
    if "COMP-1" in usage or "COMP-2" in usage:
        return "FP"
    if "COMP" in usage or "BINARY" in usage:
        return "BI"
    if field.children:
        return "AN"
    if pic and "9" in pic and "X" not in pic and "A" not in pic:
        return "ZD"
    return "AN"


def _format_cobol_literal(val: str, is_numeric: bool = False) -> str:
    raw = val.strip()
    if not raw:
        return "SPACES"
    up = raw.upper()
    if up in _FIGURATIVE_CONSTANTS or up.startswith("ALL "):
        return up
    if (
        (raw.startswith("'") and raw.endswith("'") and len(raw) >= 2)
        or (raw.startswith('"') and raw.endswith('"') and len(raw) >= 2)
        or re.match(r"^[XZN]['\"]", raw, re.IGNORECASE)
    ):
        return raw
    if is_numeric and _RE_NUMERIC_LIT.match(raw):
        return raw
    escaped = raw.replace("'", "''")
    return f"'{escaped}'"


def _wrap_cobol_statement(prefix: str, clauses: List[str], cont_indent: int = 15) -> List[str]:
    """Formats a fixed-format COBOL statement ensuring every line is <= 72 columns."""
    lines: List[str] = []
    cur = prefix
    cont_pad = " " * min(cont_indent, 35)
    for idx, clause in enumerate(clauses):
        is_last = idx == len(clauses) - 1
        piece = f"{clause}." if is_last else clause
        if len(cur) + 1 + len(piece) <= 72:
            cur = f"{cur} {piece}"
        else:
            lines.append(cur)
            cur = f"{cont_pad}{piece}"
    if is_last_empty := (not clauses):
        _ = is_last_empty
        cur = f"{cur}." if len(cur) < 72 else cur
    lines.append(cur)
    return lines


def render_record_copybook(
    root: DataField,
    *,
    redefine_siblings: Optional[List[DataField]] = None,
    program_id: str = "",
    fd_name: str = "",
    direction: str = "",
    byte_length: Optional[int] = None,
) -> str:
    """
    Renders a DataField hierarchy (and optional top-level REDEFINES siblings)
    as a fixed-format (cols 1-72) IBM File Manager-ready COBOL copybook (.cpy).
    """
    out_lines: List[str] = [
        "      * COBOLSCOPE COPYBOOK (IBM FILE MANAGER FORMAT)",
    ]
    if program_id:
        out_lines.append(f"      * PROGRAM : {program_id}"[:72])
    if fd_name:
        dir_suffix = f" ({direction})" if direction else ""
        out_lines.append(f"      * FILE    : {fd_name}{dir_suffix}"[:72])
    rec_len = byte_length if byte_length is not None else max(root.byte_length, 0)
    out_lines.append(f"      * RECORD  : {root.name} ({rec_len} BYTES)"[:72])
    out_lines.append("      * " + "-" * 64)

    def _emit_field(field: DataField, depth: int, level_shift: int, in_redefines: bool) -> None:
        if field.level == 66 or field.renames_from is not None:
            return
        if depth == 0:
            lvl = 1
            indent = "       "  # col 8 (Area A)
        else:
            raw_lvl = field.level - level_shift if field.level > level_shift else field.level
            lvl = max(2, min(49, raw_lvl if raw_lvl >= 2 else depth * 5))
            indent = "           " + ("    " * min(max(depth - 1, 0), 7))

        prefix = f"{indent}{lvl:02d}  {field.name}"
        clauses: List[str] = []
        now_in_redefines = in_redefines or bool(field.redefines)

        if field.redefines:
            clauses.append(f"REDEFINES {field.redefines}")
        if field.occurs_max:
            if field.occurs_min and field.occurs_min != field.occurs_max:
                occ = f"OCCURS {field.occurs_min} TO {field.occurs_max} TIMES"
            else:
                occ = f"OCCURS {field.occurs_max} TIMES"
            if field.depending_on:
                occ += f" DEPENDING ON {field.depending_on}"
            if field.indexed_by:
                occ += f" INDEXED BY {' '.join(field.indexed_by)}"
            clauses.append(occ)
        if field.pic:
            clauses.append(f"PIC {field.pic}")
        usage = (field.usage or "DISPLAY").upper().strip()
        if usage and usage != "DISPLAY":
            clauses.append(f"USAGE {usage}")
        if field.is_sign_separate:
            clauses.append("SIGN SEPARATE")
        if field.is_synchronized:
            clauses.append("SYNC")
        if field.is_justified:
            clauses.append("JUSTIFIED RIGHT")
        if field.is_blank_when_zero:
            clauses.append("BLANK WHEN ZERO")

        is_num = bool(field.pic and "9" in field.pic.upper() and "X" not in field.pic.upper() and "A" not in field.pic.upper())
        if field.value and not now_in_redefines:
            clauses.append(f"VALUE {_format_cobol_literal(field.value, is_numeric=is_num)}")

        cont_col = min(len(indent) + 4, 24)
        out_lines.extend(_wrap_cobol_statement(prefix, clauses, cont_indent=cont_col))

        for cond in field.conditions_88:
            c_indent = "           " + ("    " * min(max(depth, 0), 7))
            c_prefix = f"{c_indent}88  {cond.name}"
            val_items: List[str] = []
            if cond.value_intervals:
                for iv in cond.value_intervals:
                    v_from = _format_cobol_literal(iv.from_value, is_numeric=is_num)
                    if iv.thru_value:
                        v_thru = _format_cobol_literal(iv.thru_value, is_numeric=is_num)
                        val_items.append(f"{v_from} THRU {v_thru}")
                    else:
                        val_items.append(v_from)
            else:
                for v in cond.values:
                    val_items.append(_format_cobol_literal(v, is_numeric=is_num))
            if val_items:
                c_clauses = ["VALUE", *val_items]
                out_lines.extend(_wrap_cobol_statement(c_prefix, c_clauses, cont_indent=min(len(c_indent) + 4, 24)))

        for ch in field.children:
            _emit_field(ch, depth + 1, level_shift, now_in_redefines)

    root_shift = max(root.level - 1, 0)
    _emit_field(root, depth=0, level_shift=root_shift, in_redefines=bool(root.redefines))

    for sib in redefine_siblings or []:
        sib_shift = max(sib.level - 1, 0)
        _emit_field(sib, depth=0, level_shift=sib_shift, in_redefines=True)

    return "\n".join(out_lines) + "\n"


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
    fm_type: str = "AN"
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
    row_field_ids: List[str] = Field(default_factory=list)
    copybook_text: str = ""


DiffStatus = Literal[
    "UNCHANGED",
    "TYPE_CHANGED",
    "REGROUPED",
    "MOVED_OR_RESIZED",
    "ADDED",
    "REMOVED",
]


class RecordFieldDiff(BaseModel):
    """Single aligned field comparison row between an INPUT and OUTPUT record layout."""

    model_config = ConfigDict(populate_by_name=True)

    status: DiffStatus
    in_start: Optional[int] = None
    in_end: Optional[int] = None
    in_length: Optional[int] = None
    in_field_name: str = ""
    in_pic: str = ""
    in_usage: str = ""
    in_fm_type: str = ""
    out_start: Optional[int] = None
    out_end: Optional[int] = None
    out_length: Optional[int] = None
    out_field_name: str = ""
    out_pic: str = ""
    out_usage: str = ""
    out_fm_type: str = ""
    change_summary: str = ""


class RecordIoDiffSummary(BaseModel):
    """Deterministic field-level diff summary between paired INPUT and OUTPUT records."""

    model_config = ConfigDict(populate_by_name=True)

    program_id: str = ""
    input_fd: str = ""
    input_record: str = ""
    input_length: int = 0
    output_fd: str = ""
    output_record: str = ""
    output_length: int = 0
    total_rows: int = 0
    changed_count: int = 0
    unchanged_count: int = 0
    rows: List[RecordFieldDiff] = Field(default_factory=list)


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
        fm_type=fm_data_type(field),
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


def _build_record_tracks(
    root: DataField,
    hide_fillers: bool = False,
    redefine_siblings: Optional[Sequence[DataField]] = None,
) -> List[RecordLayoutTrack]:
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

    for sib in redefine_siblings or []:
        sib_slots: List[RecordFieldSlot] = []
        sib_extra: List[RecordLayoutTrack] = []
        _collect_slots(
            sib,
            sib.byte_offset,
            sib_slots,
            sib_extra,
            hide_fillers=hide_fillers,
            is_root=True,
        )
        if sib_slots:
            sib_slots.sort(key=lambda s: (s.start_pos, s.end_pos))
            sib_len = max(sib.byte_length, 0)
            sib_end = max(sib_len, max((s.end_pos for s in sib_slots), default=1))
            pos_label = _format_pos_range(1, sib_end, sib_len)
            tracks.append(
                RecordLayoutTrack(
                    track_kind="REDEFINES",
                    label=f"{sib.name} (REDEFINES {sib.redefines or root.name}, Pos {pos_label})",
                    redefines_target=sib.redefines or root.name,
                    start_pos=1,
                    end_pos=sib_end,
                    slots=sib_slots,
                )
            )
        tracks.extend(sib_extra)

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


def _collect_subtree_ids(root: DataField, extra_roots: Optional[List[DataField]] = None) -> List[str]:
    ids: List[str] = []
    seen: Set[str] = set()

    def _walk(f: DataField) -> None:
        if f.id and f.id not in seen:
            seen.add(f.id)
            ids.append(f.id)
        for ch in f.children:
            _walk(ch)

    _walk(root)
    for er in extra_roots or []:
        _walk(er)
    return ids


def _find_redefine_siblings(root: DataField, section_roots: List[DataField]) -> List[DataField]:
    root_name_up = (root.name or "").upper().strip()
    if not root_name_up:
        return []
    return [
        sib
        for sib in section_roots
        if sib is not root and sib.redefines and sib.redefines.upper().strip() == root_name_up
    ]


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
            redef_sibs = _find_redefine_siblings(fd_rec, fd.records)
            tracks = _build_record_tracks(fd_rec, hide_fillers=hide_fillers, redefine_siblings=redef_sibs)
            row_ids = _collect_subtree_ids(fd_rec, redef_sibs)
            cpy_text = render_record_copybook(
                fd_rec,
                redefine_siblings=redef_sibs,
                program_id=program.program_id,
                fd_name=fd.name,
                direction=fd_dir,
                byte_length=max(fd_rec.byte_length, 0),
            )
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
                        row_field_ids=row_ids,
                        copybook_text=cpy_text,
                    ),
                )
            )
            seq += 1

        all_non_fd_roots = (
            list(dd.working_storage_section)
            + list(dd.local_storage_section)
            + list(dd.linkage_section)
        )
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
            redef_sibs = _find_redefine_siblings(ws_field, all_non_fd_roots)
            tracks = _build_record_tracks(ws_field, hide_fillers=hide_fillers, redefine_siblings=redef_sibs)
            row_ids = _collect_subtree_ids(ws_field, redef_sibs)
            cpy_text = render_record_copybook(
                ws_field,
                redefine_siblings=redef_sibs,
                program_id=program.program_id,
                fd_name=fd.name,
                direction=eff_dir,
                byte_length=ws_len,
            )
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
                        row_field_ids=row_ids,
                        copybook_text=cpy_text,
                    ),
                )
            )
            seq += 1

    layouts_with_sort.sort(key=lambda item: item[0])
    return [rl for _, rl in layouts_with_sort]


def _norm_pic_for_diff(pic: str) -> str:
    if not pic:
        return ""
    compact = re.sub(r"\s+", "", pic).upper()
    return expand_pic_repetitions(compact)


def _diff_slot_lists(
    in_slots: Sequence[RecordFieldSlot],
    out_slots: Sequence[RecordFieldSlot],
) -> List[RecordFieldDiff]:
    in_sorted = sorted(in_slots, key=lambda s: (s.start_pos, s.end_pos))
    out_sorted = sorted(out_slots, key=lambda s: (s.start_pos, s.end_pos))
    diffs: List[RecordFieldDiff] = []
    i = 0
    j = 0
    n_in = len(in_sorted)
    n_out = len(out_sorted)

    while i < n_in and j < n_out:
        a = in_sorted[i]
        b = out_sorted[j]
        if a.start_pos == b.start_pos and a.end_pos == b.end_pos:
            same_pic = _norm_pic_for_diff(a.pic) == _norm_pic_for_diff(b.pic)
            same_usage = (a.usage or "DISPLAY").upper() == (b.usage or "DISPLAY").upper()
            same_fm = a.fm_type == b.fm_type
            if same_pic and same_usage and same_fm:
                status: DiffStatus = "UNCHANGED"
                summary = "Unchanged"
            else:
                status = "TYPE_CHANGED"
                in_desc = f"{a.pic or a.usage} ({a.fm_type})".strip()
                out_desc = f"{b.pic or b.usage} ({b.fm_type})".strip()
                summary = f"{in_desc} -> {out_desc}"
            diffs.append(
                RecordFieldDiff(
                    status=status,
                    in_start=a.start_pos,
                    in_end=a.end_pos,
                    in_length=a.byte_length,
                    in_field_name=a.field_name,
                    in_pic=a.pic,
                    in_usage=a.usage,
                    in_fm_type=a.fm_type,
                    out_start=b.start_pos,
                    out_end=b.end_pos,
                    out_length=b.byte_length,
                    out_field_name=b.field_name,
                    out_pic=b.pic,
                    out_usage=b.usage,
                    out_fm_type=b.fm_type,
                    change_summary=summary,
                )
            )
            i += 1
            j += 1
        elif a.end_pos < b.start_pos:
            diffs.append(
                RecordFieldDiff(
                    status="REMOVED",
                    in_start=a.start_pos,
                    in_end=a.end_pos,
                    in_length=a.byte_length,
                    in_field_name=a.field_name,
                    in_pic=a.pic,
                    in_usage=a.usage,
                    in_fm_type=a.fm_type,
                    change_summary=f"Removed ({a.byte_length}B at Pos {a.pos_range})",
                )
            )
            i += 1
        elif b.end_pos < a.start_pos:
            diffs.append(
                RecordFieldDiff(
                    status="ADDED",
                    out_start=b.start_pos,
                    out_end=b.end_pos,
                    out_length=b.byte_length,
                    out_field_name=b.field_name,
                    out_pic=b.pic,
                    out_usage=b.usage,
                    out_fm_type=b.fm_type,
                    change_summary=f"Added ({b.byte_length}B at Pos {b.pos_range})",
                )
            )
            j += 1
        else:
            in_grp: List[RecordFieldSlot] = [a]
            out_grp: List[RecordFieldSlot] = [b]
            c_end = max(a.end_pos, b.end_pos)
            i2 = i + 1
            j2 = j + 1
            while (i2 < n_in and in_sorted[i2].start_pos <= c_end) or (j2 < n_out and out_sorted[j2].start_pos <= c_end):
                progressed = False
                if i2 < n_in and in_sorted[i2].start_pos <= c_end and len(in_grp) < 25:
                    in_grp.append(in_sorted[i2])
                    c_end = max(c_end, in_sorted[i2].end_pos)
                    i2 += 1
                    progressed = True
                if j2 < n_out and out_sorted[j2].start_pos <= c_end and len(out_grp) < 25:
                    out_grp.append(out_sorted[j2])
                    c_end = max(c_end, out_sorted[j2].end_pos)
                    j2 += 1
                    progressed = True
                if not progressed:
                    break

            in_start = in_grp[0].start_pos
            in_end = max(x.end_pos for x in in_grp)
            out_start = out_grp[0].start_pos
            out_end = max(y.end_pos for y in out_grp)
            in_len = sum(x.byte_length for x in in_grp)
            out_len = sum(y.byte_length for y in out_grp)
            if in_start == out_start and in_end == out_end and (len(in_grp) > 1 or len(out_grp) > 1):
                status = "REGROUPED"
                summary = f"Regrouped ({len(in_grp)} in -> {len(out_grp)} out, Pos {in_start}-{in_end})"
            else:
                status = "MOVED_OR_RESIZED"
                summary = f"Pos {in_start}-{in_end} ({in_len}B) -> Pos {out_start}-{out_end} ({out_len}B)"

            diffs.append(
                RecordFieldDiff(
                    status=status,
                    in_start=in_start,
                    in_end=in_end,
                    in_length=in_len,
                    in_field_name=" + ".join(x.field_name for x in in_grp),
                    in_pic=" / ".join(x.pic or x.usage for x in in_grp),
                    in_usage=in_grp[0].usage if len(in_grp) == 1 else "MIXED",
                    in_fm_type=in_grp[0].fm_type if len(in_grp) == 1 else "AN",
                    out_start=out_start,
                    out_end=out_end,
                    out_length=out_len,
                    out_field_name=" + ".join(y.field_name for y in out_grp),
                    out_pic=" / ".join(y.pic or y.usage for y in out_grp),
                    out_usage=out_grp[0].usage if len(out_grp) == 1 else "MIXED",
                    out_fm_type=out_grp[0].fm_type if len(out_grp) == 1 else "AN",
                    change_summary=summary,
                )
            )
            i = i2
            j = j2

    while i < n_in:
        a = in_sorted[i]
        diffs.append(
            RecordFieldDiff(
                status="REMOVED",
                in_start=a.start_pos,
                in_end=a.end_pos,
                in_length=a.byte_length,
                in_field_name=a.field_name,
                in_pic=a.pic,
                in_usage=a.usage,
                in_fm_type=a.fm_type,
                change_summary=f"Removed ({a.byte_length}B at Pos {a.pos_range})",
            )
        )
        i += 1

    while j < n_out:
        b = out_sorted[j]
        diffs.append(
            RecordFieldDiff(
                status="ADDED",
                out_start=b.start_pos,
                out_end=b.end_pos,
                out_length=b.byte_length,
                out_field_name=b.field_name,
                out_pic=b.pic,
                out_usage=b.usage,
                out_fm_type=b.fm_type,
                change_summary=f"Added ({b.byte_length}B at Pos {b.pos_range})",
            )
        )
        j += 1

    return diffs


def compute_record_io_diffs(
    program: ProgramModel,
    record_layouts: Sequence[RecordLayout],
) -> List[RecordIoDiffSummary]:
    """
    Deterministically pairs compatible INPUT/I-O and OUTPUT/I-O data records
    and produces field-level byte/type diffs.
    """
    non_raw = [rl for rl in record_layouts if not rl.is_raw_buffer and rl.tracks]
    if len(non_raw) < 2:
        return []

    fd_counts: Dict[str, int] = {}
    for rl in non_raw:
        k = rl.fd_name.upper().strip()
        fd_counts[k] = fd_counts.get(k, 0) + 1

    def _is_report_fd(fd_name: str) -> bool:
        up = fd_name.upper().strip()
        if fd_counts.get(up, 0) >= 3:
            return True
        return any(kw in up for kw in ("REPORT", "PRINT", "RPT", "SYSOUT"))

    input_layouts = [rl for rl in non_raw if rl.direction in ("INPUT", "I-O")]
    all_outputs = [rl for rl in non_raw if rl.direction in ("OUTPUT", "I-O")]
    non_report_outputs = [rl for rl in all_outputs if not _is_report_fd(rl.fd_name)]
    output_candidates = non_report_outputs if non_report_outputs else all_outputs

    if not input_layouts or not output_candidates:
        return []

    summaries: List[RecordIoDiffSummary] = []
    for in_rl in input_layouts:
        in_ids = set(in_rl.row_field_ids)
        best_out: Optional[RecordLayout] = None
        best_score: Tuple[int, int, int] = (-1, -1, -1)

        for out_rl in output_candidates:
            if out_rl is in_rl or (out_rl.fd_name == in_rl.fd_name and out_rl.record_name == in_rl.record_name):
                continue
            out_ids = set(out_rl.row_field_ids)
            flow_hits = 0
            for fid in in_ids:
                df = program.get_field_dataflow(fid)
                if any(edge.target_field_id in out_ids for edge in df.outgoing):
                    flow_hits += 1
            len_exact = 1 if (in_rl.byte_length > 0 and in_rl.byte_length == out_rl.byte_length) else 0
            max_l = max(in_rl.byte_length, out_rl.byte_length, 1)
            min_l = min(in_rl.byte_length, out_rl.byte_length)
            ratio_ok = 1 if (min_l / max_l) >= 0.75 else 0
            sole_pair = len(input_layouts) == 1 and len(output_candidates) == 1
            if flow_hits == 0 and not len_exact and not ratio_ok and not sole_pair:
                continue
            score = (flow_hits, len_exact, ratio_ok)
            if score > best_score:
                best_score = score
                best_out = out_rl

        if best_out is None:
            continue

        diff_rows = _diff_slot_lists(in_rl.tracks[0].slots, best_out.tracks[0].slots)
        changed = sum(1 for r in diff_rows if r.status != "UNCHANGED")
        summaries.append(
            RecordIoDiffSummary(
                program_id=in_rl.program_id,
                input_fd=in_rl.fd_name,
                input_record=in_rl.record_name,
                input_length=in_rl.byte_length,
                output_fd=best_out.fd_name,
                output_record=best_out.record_name,
                output_length=best_out.byte_length,
                total_rows=len(diff_rows),
                changed_count=changed,
                unchanged_count=len(diff_rows) - changed,
                rows=diff_rows,
            )
        )

    return summaries
