"""
cobolscope.subsystems.adabas
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Semantic extractor for mainframe Adabas direct calls:
  CALL 'ADABAS' USING CONTROL-BLOCK, FORMAT-BUFFER, RECORD-BUFFER [, SEARCH-BUFFER, VALUE-BUFFER, ISN-BUFFER]
- Decodes Control Block command codes (L1/L3/S1/A1/N1/E1/...) and File Number (FNR)
- Parses Format Buffer / Search Buffer specs ('AA,8,A,AB,4,P,2X,AC,6,A.')
- Projects running buffer offsets onto Record Buffer / Value Buffer COBOL DataField layouts
- Emits both AdabasCallAccess and uniform DataStoreAccess records.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from cobolscope.models.data import DataField
from cobolscope.models.program import ProgramModel
from cobolscope.models.statements import AnyStatementNode, CallStatementNode, MoveStatementNode, UsingParameterBinding
from cobolscope.models.subsystems import (
    AdabasCallAccess,
    DataStoreAccess,
    DataStoreFieldBinding,
)

_ADABAS_CALL_TARGETS = {"ADABAS", "ADAUSER", "ADALNK", "ADABAS8"}

_COMMAND_OP_MAP = {
    "L1": "READ", "L2": "READ", "L3": "READ", "L4": "READ", "L5": "READ",
    "L6": "READ", "L9": "READ",
    "S1": "SEARCH", "S2": "SEARCH", "S4": "SEARCH", "S5": "SEARCH", "S8": "SEARCH", "S9": "SEARCH",
    "A1": "UPDATE", "A4": "UPDATE",
    "N1": "INSERT", "N2": "INSERT",
    "E1": "DELETE", "E4": "DELETE",
    "OP": "CONTROL", "CL": "CONTROL", "ET": "CONTROL", "BT": "CONTROL",
    "RC": "CONTROL", "RE": "CONTROL", "HI": "CONTROL", "RI": "CONTROL",
    "C1": "CONTROL", "SP": "CONTROL",
}

_RE_QUOTED_LIT = re.compile(r"^(['\"])(.*)\1$")
_RE_FB_SKIP = re.compile(r"^(\d+)X$", re.IGNORECASE)
_RE_NUM_LIT = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_RE_ADABAS_FIELD = re.compile(r"^[A-Z][A-Z0-9](?:[0-9\-()NC]*)$")
_ZERO_FIGURATIVES = frozenset({"ZERO", "ZEROS", "ZEROES"})
_FIGURATIVE_CONSTANTS = _ZERO_FIGURATIVES | frozenset({
    "SPACES", "SPACE", "LOW-VALUES", "LOW-VALUE",
    "HIGH-VALUES", "HIGH-VALUE", "QUOTES", "QUOTE", "NULL", "NULLS",
})
_DYNAMIC_UNKNOWN = "\x00DYNAMIC"


def _unquote(val: Optional[str]) -> Optional[str]:
    if val is None:
        return None
    s = val.strip()
    m = _RE_QUOTED_LIT.match(s)
    if m:
        return m.group(2)
    return s


def _clean_literal_value(
    val: Optional[str],
    *,
    allow_zero_figurative: bool = False,
) -> Optional[str]:
    if val == _DYNAMIC_UNKNOWN:
        return None
    s = _unquote(val)
    if not s or not s.strip() or s == _DYNAMIC_UNKNOWN:
        return None
    up = s.upper().strip()
    if up in _ZERO_FIGURATIVES:
        return "0" if allow_zero_figurative else None
    if up in _FIGURATIVE_CONSTANTS:
        return None
    return s


def _collect_leaves_with_rel(root: DataField) -> List[Tuple[DataField, int]]:
    """Returns non-Level-66 leaves with 0-based byte offset relative to root."""
    if root.level == 66 or root.renames_from is not None:
        return []
    if not root.children:
        return [(root, 0)]

    leaves: List[Tuple[DataField, int]] = []
    origin = root.byte_offset

    def _walk(node: DataField) -> None:
        if node.level == 66 or node.renames_from is not None:
            return
        if not node.children:
            rel = node.byte_offset - origin if node.byte_offset >= origin else node.relative_offset
            leaves.append((node, max(rel, 0)))
            return
        for ch in node.children:
            _walk(ch)

    _walk(root)
    return leaves


def _resolve_field_value_text(
    field: Optional[DataField],
    last_moves: Dict[str, str],
    program: ProgramModel,
    *,
    allow_zero_figurative: bool = False,
) -> Optional[str]:
    if field is None:
        return None
    if field.id and field.id in last_moves:
        mv = last_moves[field.id]
        if mv == _DYNAMIC_UNKNOWN:
            return None
        return _clean_literal_value(mv, allow_zero_figurative=allow_zero_figurative)
    if field.value:
        return _clean_literal_value(field.value, allow_zero_figurative=allow_zero_figurative)
    if field.id:
        dom = program.get_field_value_domain(field.id)
        if dom.initial_value:
            cleaned = _clean_literal_value(dom.initial_value, allow_zero_figurative=allow_zero_figurative)
            if cleaned is not None:
                return cleaned
        for lit in reversed(dom.assigned_literals):
            cleaned = _clean_literal_value(lit, allow_zero_figurative=allow_zero_figurative)
            if cleaned is not None:
                return cleaned
    if field.children:
        parts: List[str] = []
        for leaf, _ in _collect_leaves_with_rel(field):
            if leaf.id and leaf.id in last_moves:
                mv = last_moves[leaf.id]
                if mv != _DYNAMIC_UNKNOWN:
                    cleaned = _clean_literal_value(mv, allow_zero_figurative=allow_zero_figurative)
                    if cleaned is not None:
                        parts.append(cleaned)
            elif leaf.value:
                cleaned = _clean_literal_value(leaf.value, allow_zero_figurative=allow_zero_figurative)
                if cleaned is not None:
                    parts.append(cleaned)
        joined = "".join(parts).strip()
        if joined:
            return joined
    return None


def _decode_control_block(
    cb_field: Optional[DataField],
    last_moves: Dict[str, str],
    program: ProgramModel,
) -> Tuple[Optional[str], Optional[int], Optional[str]]:
    """Extracts (command_code, file_number, response_code_field_id) from a COBOL Control Block group."""
    if cb_field is None:
        return None, None, None

    leaves = _collect_leaves_with_rel(cb_field)
    cmd_field: Optional[DataField] = None
    fnr_field: Optional[DataField] = None
    rsp_field: Optional[DataField] = None

    for leaf, _ in leaves:
        up_name = leaf.name.upper()
        if cmd_field is None and ("CMD" in up_name or "COMMAND" in up_name):
            cmd_field = leaf
        elif fnr_field is None and ("FNR" in up_name or "FILE-NO" in up_name or "FILE-NUM" in up_name or "FILE-ID" in up_name):
            fnr_field = leaf
        elif rsp_field is None and ("RSP" in up_name or "RESP" in up_name):
            rsp_field = leaf

    # Offset fallbacks for standard 80-byte Adabas Control Blocks when names are generic
    for leaf, rel in leaves:
        if cmd_field is None and rel == 2 and leaf.byte_length == 2:
            cmd_field = leaf
        elif fnr_field is None and rel in (6, 8) and leaf.byte_length in (2, 4):
            fnr_field = leaf
        elif rsp_field is None and rel in (8, 10) and leaf.byte_length in (2, 4) and leaf != fnr_field:
            rsp_field = leaf

    cmd_raw = _resolve_field_value_text(cmd_field, last_moves, program, allow_zero_figurative=False)
    cmd_code = cmd_raw.upper().strip()[:2] if cmd_raw else None

    fnr_val: Optional[int] = None
    fnr_raw = _resolve_field_value_text(fnr_field, last_moves, program, allow_zero_figurative=True)
    if fnr_raw:
        digits = re.search(r"\d+", fnr_raw)
        if digits:
            fnr_val = int(digits.group(0))

    return cmd_code, fnr_val, rsp_field.id if rsp_field else None


def _parse_adabas_format_buffer(buffer_text: str) -> List[Tuple[Optional[str], int, Optional[str]]]:
    """
    Parses Adabas Format / Search Buffer specs into (field_name_or_None, byte_length, fmt_code) steps.
    Literal insertions ('...') and skips (nX) advance the byte cursor with field_name = None.
    """
    if not buffer_text:
        return []
    text = buffer_text.strip()
    if text.upper() in _FIGURATIVE_CONSTANTS:
        return []

    # Split tokens on commas and stop at terminating '.' outside quotes
    tokens: List[str] = []
    buf: List[str] = []
    in_q = False
    q_ch = ""
    for ch in text:
        if in_q:
            buf.append(ch)
            if ch == q_ch:
                in_q = False
        elif ch in ("'", '"'):
            in_q = True
            q_ch = ch
            buf.append(ch)
        elif ch == ".":
            break
        elif ch == ",":
            tok = "".join(buf).strip()
            if tok:
                tokens.append(tok)
            buf = []
        else:
            buf.append(ch)
    last = "".join(buf).strip()
    if last:
        tokens.append(last)

    entries: List[Tuple[Optional[str], int, Optional[str]]] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        q_m = _RE_QUOTED_LIT.match(tok)
        if q_m:
            entries.append((None, len(q_m.group(2)), None))
            i += 1
            continue
        skip_m = _RE_FB_SKIP.match(tok)
        if skip_m:
            entries.append((None, int(skip_m.group(1)), None))
            i += 1
            continue

        # Handle split comma tokens like ['AA', '8', 'A'] -> field, numeric len, format code
        field_name = tok.upper().strip().removesuffix(".")
        length: int = 0
        fmt: Optional[str] = None
        if i + 1 < n and tokens[i + 1].isdigit():
            length = int(tokens[i + 1])
            i += 2
            if i < n and re.fullmatch(r"[A-Z]", tokens[i], re.IGNORECASE):
                fmt = tokens[i].upper()
                i += 1
        else:
            i += 1
        if (
            not field_name
            or field_name in _FIGURATIVE_CONSTANTS
            or not _RE_ADABAS_FIELD.fullmatch(field_name)
        ):
            continue
        entries.append((field_name, length, fmt))

    return entries


def _map_buffer_fields(
    buffer_entries: List[Tuple[Optional[str], int, Optional[str]]],
    target_buffer: Optional[DataField],
    direction: str,
    role: str,
) -> List[DataStoreFieldBinding]:
    """Projects Adabas Format/Search buffer offsets onto COBOL Record/Value buffer leaves."""
    if not buffer_entries or target_buffer is None:
        return []

    leaves = _collect_leaves_with_rel(target_buffer)
    bindings: List[DataStoreFieldBinding] = []
    cursor = 0

    for fname, seg_len, fmt in buffer_entries:
        if fname is None:
            cursor += max(seg_len, 0)
            continue

        seg_start = cursor
        if seg_len > 0:
            seg_end = seg_start + seg_len
            cursor = seg_end
            matched_leaves = [
                (leaf, rel) for leaf, rel in leaves
                if leaf.byte_length > 0 and max(seg_start, rel) < min(seg_end, rel + leaf.byte_length)
            ]
        else:
            # Length omitted in format buffer: match single leaf starting exactly at cursor
            matched_leaves = [
                (leaf, rel) for leaf, rel in leaves
                if rel == seg_start and leaf.byte_length > 0
            ][:1]
            if matched_leaves:
                cursor = seg_start + matched_leaves[0][0].byte_length

        type_spec = f"{seg_len},{fmt}" if (seg_len > 0 and fmt) else (str(seg_len) if seg_len > 0 else fmt)

        if not matched_leaves:
            bindings.append(DataStoreFieldBinding(
                store_field=fname,
                cobol_field_id=None,
                cobol_field_name="",
                direction=direction,  # type: ignore[arg-type]
                role=role,
                store_type_spec=type_spec,
                store_byte_length=seg_len if seg_len > 0 else None,
                relative_offset=seg_start,
                match_kind="UNBOUND_BUFFER_OFFSET",
                length_mismatch=False,
            ))
            continue

        for leaf, rel in matched_leaves:
            exact = seg_len > 0 and rel == seg_start and leaf.byte_length == seg_len
            len_mismatch = bool(len(matched_leaves) == 1 and seg_len > 0 and leaf.byte_length != seg_len)
            bindings.append(DataStoreFieldBinding(
                store_field=fname,
                cobol_field_id=leaf.id,
                cobol_field_name=leaf.name,
                direction=direction,  # type: ignore[arg-type]
                role=role,
                store_type_spec=type_spec,
                cobol_pic=leaf.pic,
                cobol_byte_length=leaf.byte_length,
                store_byte_length=seg_len if seg_len > 0 else None,
                relative_offset=seg_start,
                match_kind="EXACT_OFFSET_MATCH" if exact else "PARTIAL_OVERLAP_SLICE",
                length_mismatch=len_mismatch,
            ))

    return bindings


def _resolve_adabas_target(program: ProgramModel, call_stmt: CallStatementNode) -> Optional[str]:
    raw = (call_stmt.program or "").strip()
    is_quoted = len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"')
    cleaned = raw.strip("'\"").strip().upper()
    if cleaned in _ADABAS_CALL_TARGETS:
        return cleaned
    if not is_quoted and cleaned:
        field = program.find_field(cleaned)
        if field:
            dom = program.get_field_value_domain(field.id or field.name)
            for lit in [dom.initial_value, *dom.assigned_literals]:
                if lit:
                    cand = lit.strip("'\"").strip().upper()
                    if cand in _ADABAS_CALL_TARGETS:
                        return cand
    return None


def _resolve_arg_field(program: ProgramModel, arg: UsingParameterBinding) -> Optional[DataField]:
    if arg.field_id:
        f = program.get_field_by_id(arg.field_id)
        if f is not None:
            return f
    if arg.name:
        return program.find_field(arg.name)
    return None


def _resolve_call_args(program: ProgramModel, call_stmt: CallStatementNode) -> List[Optional[DataField]]:
    if call_stmt.call_arguments:
        return [_resolve_arg_field(program, a) for a in call_stmt.call_arguments]
    return [program.find_field(name.strip()) for name in call_stmt.using_parameters if name.strip()]


def extract_adabas_semantics(
    program: ProgramModel,
) -> Tuple[List[AdabasCallAccess], List[DataStoreAccess]]:
    """Extracts Adabas CALL semantics and uniform DataStoreAccess records from a ProgramModel."""
    adabas_accesses: List[AdabasCallAccess] = []
    datastore_accesses: List[DataStoreAccess] = []

    def _process_container(container_name: Optional[str], root_stmts: List[AnyStatementNode]) -> None:
        last_moves: Dict[str, str] = {}
        for root in root_stmts:
            for stmt in root.walk_tree():
                if isinstance(stmt, MoveStatementNode):
                    raw_val: Optional[str] = None
                    if stmt.literal_values:
                        raw_val = _unquote(stmt.literal_values[0])
                    else:
                        raw_from = (stmt.from_expr or "").strip()
                        from_up = raw_from.upper()
                        if (
                            _RE_QUOTED_LIT.match(raw_from)
                            or _RE_NUM_LIT.match(raw_from)
                            or from_up in _FIGURATIVE_CONSTANTS
                        ):
                            raw_val = _unquote(raw_from)
                        else:
                            src_field: Optional[DataField] = None
                            if stmt.source_field_ids:
                                src_field = program.get_field_by_id(stmt.source_field_ids[0])
                            if src_field is None and raw_from:
                                src_field = program.find_field(raw_from.split("(")[0].strip())
                            if src_field is not None and "(" not in raw_from:
                                raw_val = _resolve_field_value_text(
                                    src_field,
                                    last_moves,
                                    program,
                                    allow_zero_figurative=True,
                                )

                    target_ids = list(stmt.target_field_ids)
                    if not target_ids:
                        for tname in stmt.to_targets:
                            tf = program.find_field(tname.split("(")[0].strip())
                            if tf and tf.id:
                                target_ids.append(tf.id)
                    move_val = raw_val if raw_val is not None else _DYNAMIC_UNKNOWN
                    for tid in target_ids:
                        last_moves[tid] = move_val
                    continue

                if not isinstance(stmt, CallStatementNode):
                    continue
                target_name = _resolve_adabas_target(program, stmt)
                if target_name is None:
                    continue

                args = _resolve_call_args(program, stmt)
                cb_field = args[0] if len(args) > 0 else None
                fb_field = args[1] if len(args) > 1 else None
                rb_field = args[2] if len(args) > 2 else None
                sb_field = args[3] if len(args) > 3 else None
                vb_field = args[4] if len(args) > 4 else None

                cmd_code, fnr, rsp_fid = _decode_control_block(cb_field, last_moves, program)
                operation = _COMMAND_OP_MAP.get(cmd_code or "", "UNKNOWN")

                fb_text: Optional[str] = None
                sb_text: Optional[str] = None
                field_bindings: List[DataStoreFieldBinding] = []
                if operation != "CONTROL":
                    fb_text = _resolve_field_value_text(fb_field, last_moves, program)
                    sb_text = _resolve_field_value_text(sb_field, last_moves, program)
                    rb_dir = "COBOL_TO_STORE" if operation in ("INSERT", "UPDATE") else "STORE_TO_COBOL"
                    if fb_text:
                        fb_entries = _parse_adabas_format_buffer(fb_text)
                        field_bindings.extend(_map_buffer_fields(fb_entries, rb_field, rb_dir, "RECORD_BUFFER"))
                    if sb_text:
                        sb_entries = _parse_adabas_format_buffer(sb_text)
                        field_bindings.extend(_map_buffer_fields(sb_entries, vb_field, "FILTER", "VALUE_BUFFER"))

                call_acc = AdabasCallAccess(
                    program_id=program.program_id,
                    paragraph_name=container_name,
                    call_target=target_name,
                    command_code=cmd_code,
                    operation=operation,
                    file_number=fnr,
                    control_block_field_id=cb_field.id if cb_field else None,
                    format_buffer_text=fb_text,
                    record_buffer_field_id=rb_field.id if rb_field else None,
                    search_buffer_text=sb_text,
                    value_buffer_field_id=vb_field.id if vb_field else None,
                    response_code_field_id=rsp_fid,
                    field_bindings=field_bindings,
                    location=stmt.location,
                )
                adabas_accesses.append(call_acc)

                store_name = f"FNR:{fnr}" if fnr is not None else "FNR:UNKNOWN"
                datastore_accesses.append(DataStoreAccess(
                    store_type="ADABAS",
                    store_name=store_name,
                    store_key=f"ADABAS:{store_name}",
                    operation=operation,
                    program_id=program.program_id,
                    paragraph_name=container_name,
                    command_code=cmd_code,
                    field_bindings=field_bindings,
                    location=stmt.location,
                ))

    for sec in program.sections:
        _process_container(f"SECTION:{sec.name}", list(sec.statements))
    for para in program.paragraphs:
        _process_container(para.name, list(para.statements))

    return adabas_accesses, datastore_accesses
