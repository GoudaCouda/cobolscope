"""
Zero-Dependency Multi-Tab Excel (.xlsx) Workbook Writer for CobolScope.
Generates Office Open XML (.xlsx) workbooks with frozen headers, AutoFilter,
auto-sized column widths, and File Manager / Diff styling using only Python stdlib.
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from xml.sax.saxutils import escape as _xml_escape

_RE_ILLEGAL_XML_CHARS = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")
_RE_ILLEGAL_SHEET_CHARS = re.compile(r"[\\/*?:\[\]]")

# Style indices matching xl/styles.xml <cellXfs>
STYLE_DEFAULT = 0
STYLE_HEADER = 1
STYLE_GROUP = 2
STYLE_MONO = 3
STYLE_MUTED = 4
STYLE_REDEFINES = 5
STYLE_DIFF_WARN = 6
STYLE_DIFF_ADDED = 7
STYLE_DIFF_REMOVED = 8
STYLE_DIFF_REGROUP = 9
STYLE_NUM_MONO = 10
STYLE_REDEFINES_CHILD = 11
STYLE_MERGED_GROUP = 12
STYLE_ZEBRA = 13
STYLE_ZEBRA_MONO = 14
STYLE_ZEBRA_NUM = 15
STYLE_GROUP_LABEL = 16
STYLE_ROOT = 17
STYLE_RANGE_MUTED = 18
STYLE_RANGE_ZEBRA = 19
STYLE_LEN_BOLD = 20
STYLE_LEN_ZEBRA = 21


def _clean_xml_text(val: Any) -> str:
    if val is None:
        return ""
    return _RE_ILLEGAL_XML_CHARS.sub("", str(val))


def _col_letter(col_1based: int) -> str:
    res = ""
    n = col_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _unique_sheet_name(raw_name: str, used: Set[str]) -> str:
    cleaned = _RE_ILLEGAL_SHEET_CHARS.sub("_", raw_name).strip("'") or "Sheet"
    base = cleaned[:31]
    candidate = base
    idx = 2
    while candidate.lower() in used:
        suffix = f"_{idx}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        idx += 1
    used.add(candidate.lower())
    return candidate


def _get_attr(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _styles_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="10">
    <font><sz val="10"/><color rgb="FF1A202C"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF0F172A"/><name val="Calibri"/></font>
    <font><sz val="10"/><color rgb="FF1A202C"/><name val="Consolas"/></font>
    <font><i/><sz val="10"/><color rgb="FF64748B"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF3730A3"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF166534"/><name val="Calibri"/></font>
    <font><sz val="10"/><color rgb="FF64748B"/><name val="Consolas"/></font>
    <font><b/><sz val="10"/><color rgb="FF0F172A"/><name val="Consolas"/></font>
    <font><b/><sz val="9"/><color rgb="FF475569"/><name val="Calibri"/></font>
  </fonts>
  <fills count="13">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF1E293B"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF1F5F9"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF8FAFC"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFEEF2FF"/></patternFill></fill>
    <fill><patternFill patternFill patternType="solid"><fgColor rgb="FFE0E7FF"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFDCFCE7"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFF1F2"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFDBEAFE"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF8FAFC"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFAFCFF"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFE2E8F0"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border><left/><right/><top/><bottom style="thin"><color rgb="FFE2E8F0"/></bottom><diagonal/></border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="34">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="2" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="4" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="5" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="5" fillId="6" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
    <xf numFmtId="0" fontId="6" fillId="7" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
    <xf numFmtId="0" fontId="2" fillId="8" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
    <xf numFmtId="0" fontId="2" fillId="9" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <xf numFmtId="0" fontId="4" fillId="10" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="2" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="11" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="3" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="3" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <xf numFmtId="0" fontId="9" fillId="12" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
    <xf numFmtId="0" fontId="2" fillId="12" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="7" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <xf numFmtId="0" fontId="7" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <xf numFmtId="0" fontId="8" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <xf numFmtId="0" fontId="8" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="2"/></xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="4"/></xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="6"/></xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="8"/></xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="10"/></xf>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="12"/></xf>
    <xf numFmtId="0" fontId="3" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="2"/></xf>
    <xf numFmtId="0" fontId="3" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="4"/></xf>
    <xf numFmtId="0" fontId="3" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="6"/></xf>
    <xf numFmtId="0" fontId="3" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="8"/></xf>
    <xf numFmtId="0" fontId="3" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="10"/></xf>
    <xf numFmtId="0" fontId="3" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" indent="12"/></xf>
  </cellXfs>
</styleSheet>
"""


def _build_sheet_xml(
    headers: Sequence[str],
    rows: Sequence[Tuple[Sequence[Any], Sequence[int]]],
    *,
    freeze_header: bool = True,
    autofilter: bool = True,
    outline_levels: Optional[Sequence[int]] = None,
    merge_cells: Optional[Sequence[str]] = None,
) -> str:
    col_count = len(headers)
    max_widths = [len(str(h)) for h in headers]
    for vals, _ in rows:
        for idx, val in enumerate(vals):
            if idx < col_count and val is not None:
                s = _clean_xml_text(val)
                if len(s) > max_widths[idx]:
                    max_widths[idx] = len(s)

    cols_xml = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{max(8, min(58, w + (12 if h == "Field Structure" else 3)))}" customWidth="1"/>'
        for i, (h, w) in enumerate(zip(headers, max_widths))
    )

    sheet_views = (
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>"
        if freeze_header
        else '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
    )

    row_xml_parts: List[str] = []
    # Header row
    hdr_cells = []
    for c_idx, h in enumerate(headers, 1):
        ref = f"{_col_letter(c_idx)}1"
        txt = _xml_escape(_clean_xml_text(h))
        hdr_cells.append(f'<c r="{ref}" t="inlineStr" s="{STYLE_HEADER}"><is><t>{txt}</t></is></c>')
    row_xml_parts.append(f'<row r="1" ht="22" customHeight="1">{"".join(hdr_cells)}</row>')

    # Data rows
    has_outline = bool(outline_levels and any(lvl > 0 for lvl in outline_levels))
    sheet_pr_xml = '<sheetPr><outlinePr summaryBelow="0"/></sheetPr>' if has_outline else ""

    for r_idx, (vals, styles) in enumerate(rows, 2):
        cells = []
        for c_idx, val in enumerate(vals, 1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            st = styles[c_idx - 1] if (c_idx - 1) < len(styles) else STYLE_DEFAULT
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                num_style = st if st != STYLE_DEFAULT else STYLE_NUM_MONO
                cells.append(f'<c r="{ref}" t="n" s="{num_style}"><v>{val}</v></c>')
            else:
                txt = _xml_escape(_clean_xml_text(val))
                cells.append(f'<c r="{ref}" t="inlineStr" s="{st}"><is><t xml:space="preserve">{txt}</t></is></c>')
        o_lvl = outline_levels[r_idx - 2] if (outline_levels and (r_idx - 2) < len(outline_levels)) else 0
        o_attr = f' outlineLevel="{o_lvl}"' if o_lvl > 0 else ""
        row_xml_parts.append(f'<row r="{r_idx}"{o_attr}>{"".join(cells)}</row>')

    last_col = _col_letter(max(col_count, 1))
    last_row = max(len(rows) + 1, 1)
    merges_xml = (
        f'<mergeCells count="{len(merge_cells)}">'
        + "".join(f'<mergeCell ref="{ref}"/>' for ref in merge_cells)
        + "</mergeCells>"
        if merge_cells
        else ""
    )
    af_xml = f'<autoFilter ref="A1:{last_col}{last_row}"/>' if autofilter and col_count > 0 else ""

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"{sheet_pr_xml}"
        f"{sheet_views}"
        f"<cols>{cols_xml}</cols>"
        f'<sheetData>{"".join(row_xml_parts)}</sheetData>'
        f"{merges_xml}"
        f"{af_xml}"
        "</worksheet>"
    )


def _get_primary_slots(rl: Any) -> List[Any]:
    tracks = _get_attr(rl, "tracks", []) or []
    for t in tracks:
        if _get_attr(t, "track_kind", "") == "PRIMARY":
            return list(_get_attr(t, "slots", []) or [])
    if tracks:
        return list(_get_attr(tracks[0], "slots", []) or [])
    return []


def build_data_dictionary_xlsx(
    program_id: str,
    rows: Sequence[Any],
    record_layouts: Sequence[Any],
    record_io_diffs: Sequence[Any],
) -> bytes:
    """Builds a formatted multi-tab .xlsx workbook for Overview, IO_Diff, Record Layouts, and Full_Dictionary."""
    used_names: Set[str] = set()
    sheets: List[Tuple[str, str]] = []

    rows_by_id: Dict[str, Any] = {}
    for r in rows:
        fid = _get_attr(r, "id", "")
        if fid:
            rows_by_id[fid] = r

    # Group non-raw record layouts into tabs
    non_raw = [rl for rl in record_layouts if not _get_attr(rl, "is_raw_buffer", False)]
    by_fd_dir: Dict[Tuple[str, str], List[Any]] = {}
    for rl in non_raw:
        key = (_get_attr(rl, "direction", "UNKNOWN"), _get_attr(rl, "fd_name", ""))
        by_fd_dir.setdefault(key, []).append(rl)

    record_tabs: List[Tuple[str, bool, List[Any]]] = []
    rl_tab_map: Dict[Tuple[str, str, str], str] = {}
    dir_prefix = {"INPUT": "IN", "OUTPUT": "OUT", "I-O": "IO", "UNKNOWN": "FD"}

    for (direction, fd_name), group in by_fd_dir.items():
        pfx = dir_prefix.get(direction, "FD")
        if len(group) > 3:
            tab_name = _unique_sheet_name(f"{pfx}_{fd_name}", used_names)
            record_tabs.append((tab_name, True, group))
            for rl in group:
                rl_tab_map[(direction, fd_name, _get_attr(rl, "record_name", ""))] = tab_name
        else:
            for rl in group:
                rec_name = _get_attr(rl, "record_name", "") or fd_name
                tab_name = _unique_sheet_name(f"{pfx}_{rec_name}", used_names)
                record_tabs.append((tab_name, False, [rl]))
                rl_tab_map[(direction, fd_name, rec_name)] = tab_name

    # Reserve Overview, IO_Diff, Redefines_Overlays, Full_Dictionary names cleanly
    overview_name = _unique_sheet_name("Overview", used_names)
    diff_name = _unique_sheet_name("IO_Diff", used_names) if record_io_diffs else None
    has_redefines_tracks = any(
        _get_attr(t, "track_kind", "") == "REDEFINES"
        for rl in non_raw
        for t in (_get_attr(rl, "tracks", []) or [])
    )
    redef_sheet_name = _unique_sheet_name("Redefines_Overlays", used_names) if has_redefines_tracks else None
    full_dict_name = _unique_sheet_name("Full_Dictionary", used_names)

    # 1. Overview Tab
    ov_headers = ["Program", "Direction", "File (FD)", "Record Name", "Source", "Length (Bytes)", "FD Mismatch", "DSN", "Worksheet Tab"]
    ov_rows: List[Tuple[Sequence[Any], Sequence[int]]] = []
    for rl in non_raw:
        direction = _get_attr(rl, "direction", "UNKNOWN")
        fd_name = _get_attr(rl, "fd_name", "")
        rec_name = _get_attr(rl, "record_name", "")
        src = _get_attr(rl, "layout_source", "FD_RECORD")
        assoc = _get_attr(rl, "associated_fd_record", None)
        src_lbl = f"{src} (FD: {assoc})" if assoc and src != "FD_RECORD" else src
        mismatch = (
            f"FD={_get_attr(rl, 'fd_byte_length', '')}B"
            if _get_attr(rl, "length_mismatch", False)
            else ""
        )
        dsns = "; ".join(_get_attr(rl, "dsns", []) or [])
        tab_ref = rl_tab_map.get((direction, fd_name, rec_name), "")
        dir_style = (
            STYLE_DIFF_ADDED
            if direction == "INPUT"
            else STYLE_DIFF_REGROUP
            if direction == "OUTPUT"
            else STYLE_DIFF_WARN
            if direction == "I-O"
            else STYLE_MUTED
        )
        ov_rows.append((
            [program_id, direction, fd_name, rec_name, src_lbl, _get_attr(rl, "byte_length", 0), mismatch, dsns, tab_ref],
            [STYLE_MONO, dir_style, STYLE_MONO, STYLE_GROUP, STYLE_DEFAULT, STYLE_NUM_MONO, STYLE_DIFF_REMOVED if mismatch else STYLE_DEFAULT, STYLE_MONO, STYLE_MONO],
        ))
    if not ov_rows:
        ov_rows.append(([program_id, "—", "No File Section records", "—", "—", len(rows), "", "", full_dict_name], [STYLE_DEFAULT] * 9))
    sheets.append((overview_name, _build_sheet_xml(ov_headers, ov_rows)))

    # 2. IO_Diff Tab
    if diff_name and record_io_diffs:
        diff_headers = [
            "Input Record", "Output Record", "Status",
            "In Pos", "In Len", "Input Field", "Input PIC", "In Type",
            "Out Pos", "Out Len", "Output Field", "Output PIC", "Out Type",
            "Change Summary",
        ]
        diff_rows_xml: List[Tuple[Sequence[Any], Sequence[int]]] = []
        status_style_map = {
            "UNCHANGED": STYLE_MUTED,
            "TYPE_CHANGED": STYLE_DIFF_WARN,
            "MOVED_OR_RESIZED": STYLE_DIFF_WARN,
            "ADDED": STYLE_DIFF_ADDED,
            "REMOVED": STYLE_DIFF_REMOVED,
            "REGROUPED": STYLE_DIFF_REGROUP,
        }
        for summary in record_io_diffs:
            in_rec = _get_attr(summary, "input_record", "")
            out_rec = _get_attr(summary, "output_record", "")
            for d in _get_attr(summary, "rows", []) or []:
                st = _get_attr(d, "status", "UNCHANGED")
                st_style = status_style_map.get(st, STYLE_DEFAULT)
                in_s = _get_attr(d, "in_start", None)
                in_e = _get_attr(d, "in_end", None)
                in_pos = f"{in_s}-{in_e}" if (in_s is not None and in_e is not None and in_e > in_s) else (str(in_s) if in_s is not None else "")
                out_s = _get_attr(d, "out_start", None)
                out_e = _get_attr(d, "out_end", None)
                out_pos = f"{out_s}-{out_e}" if (out_s is not None and out_e is not None and out_e > out_s) else (str(out_s) if out_s is not None else "")
                row_base = STYLE_MUTED if st == "UNCHANGED" else STYLE_DEFAULT
                diff_rows_xml.append((
                    [
                        in_rec,
                        out_rec,
                        st,
                        in_pos,
                        _get_attr(d, "in_length", "") if _get_attr(d, "in_length", None) is not None else "",
                        _get_attr(d, "in_field_name", ""),
                        _get_attr(d, "in_pic", ""),
                        _get_attr(d, "in_fm_type", ""),
                        out_pos,
                        _get_attr(d, "out_length", "") if _get_attr(d, "out_length", None) is not None else "",
                        _get_attr(d, "out_field_name", ""),
                        _get_attr(d, "out_pic", ""),
                        _get_attr(d, "out_fm_type", ""),
                        _get_attr(d, "change_summary", ""),
                    ],
                    [
                        STYLE_MONO, STYLE_MONO, st_style,
                        STYLE_MONO, STYLE_NUM_MONO, STYLE_MONO, STYLE_MONO, row_base,
                        STYLE_MONO, STYLE_NUM_MONO, STYLE_MONO, STYLE_MONO, row_base,
                        row_base,
                    ],
                ))
        sheets.append((diff_name, _build_sheet_xml(diff_headers, diff_rows_xml)))

    # 3. Record Layout Tabs (v5 Tree Hierarchy + Combined Range + Tinted Group Rows + Collapsible Outline)
    for tab_name, is_grouped, grp_layouts in record_tabs:
        rec_headers = (["Record"] if is_grouped else []) + [
            "Lvl", "Field Structure", "Range", "Len", "Type",
            "Picture", "Usage", "Occurs", "Initial Value", "Level 88 Conditions", "Where-Used",
        ]
        rec_rows_xml: List[Tuple[Sequence[Any], Sequence[int]]] = []
        rec_outlines: List[int] = []

        for rl in grp_layouts:
            rec_name = _get_attr(rl, "record_name", "")
            field_ids = _get_attr(rl, "row_field_ids", []) or []
            tree_rows = [
                rows_by_id[fid]
                for fid in field_ids
                if fid in rows_by_id and not _get_attr(rows_by_id[fid], "in_redefines", False)
            ]
            if tree_rows:
                min_depth = min(_get_attr(mr, "depth", 0) for mr in tree_rows)
                rel_depths = [max(_get_attr(mr, "depth", 0) - min_depth, 0) for mr in tree_rows]
                for mr, rel_d in zip(tree_rows, rel_depths):
                    lvl = _get_attr(mr, "level", 1)
                    name = _get_attr(mr, "name", "")
                    pic = _get_attr(mr, "pic", "")
                    b_len = _get_attr(mr, "byte_length", 0)
                    s_pos = _get_attr(mr, "start_pos", 1)
                    e_pos = _get_attr(mr, "end_pos", s_pos)
                    range_txt = f"{s_pos}-{e_pos}" if e_pos > s_pos else str(s_pos)
                    is_group = bool(_get_attr(mr, "has_children", False)) or (not pic and b_len > 0)
                    is_filler = bool(_get_attr(mr, "is_filler", False))
                    fm_t = "GROUP" if is_group else _get_attr(mr, "fm_type", "AN")
                    usage = _get_attr(mr, "usage", "DISPLAY")
                    occurs = _get_attr(mr, "occurs", "") if isinstance(mr, dict) else _get_attr(mr, "occurs_str", "")
                    init_v = _get_attr(mr, "initial_value", "") if isinstance(mr, dict) else _get_attr(mr, "value", "")
                    conds = "; ".join(
                        f"{_get_attr(c, 'name', '')}={','.join(_get_attr(c, 'values', []) or [])}"
                        for c in (_get_attr(mr, "conditions_88", []) or [])
                    )
                    refs = "; ".join(_get_attr(mr, "references", []) or [])

                    is_zebra = (len(rec_rows_xml) % 2) == 1
                    row_st = STYLE_MUTED if (is_filler and not is_group) else (STYLE_ZEBRA if is_zebra else STYLE_DEFAULT)
                    name_st = STYLE_MUTED if (is_filler and not is_group) else (STYLE_ZEBRA_MONO if is_zebra else STYLE_MONO)
                    struct_st = ((28 if is_zebra else 22) + min(rel_d, 6) - 1) if (rel_d > 0 and not (is_filler and not is_group)) else name_st
                    range_st = STYLE_RANGE_ZEBRA if is_zebra else STYLE_RANGE_MUTED
                    len_st = STYLE_LEN_ZEBRA if is_zebra else STYLE_LEN_BOLD
                    type_st = STYLE_GROUP_LABEL if is_group else row_st

                    vals = ([rec_name] if is_grouped else []) + [
                        f"{lvl:02d}", name, range_txt, b_len, fm_t,
                        pic, usage, occurs, init_v, conds, refs,
                    ]
                    styles = ([STYLE_MONO] if is_grouped else []) + [
                        row_st, struct_st, range_st, len_st, type_st,
                        name_st, row_st, row_st, row_st, row_st, row_st,
                    ]
                    rec_rows_xml.append((vals, styles))
                    rec_outlines.append(min(rel_d, 7))
            else:
                slots = _get_primary_slots(rl)
                for leaf_idx, slot in enumerate(slots):
                    lvl = _get_attr(slot, "level", 1)
                    name = _get_attr(slot, "field_name", "")
                    s_pos = _get_attr(slot, "start_pos", 1)
                    e_pos = _get_attr(slot, "end_pos", s_pos)
                    b_len = _get_attr(slot, "byte_length", 0)
                    range_txt = f"{s_pos}-{e_pos}" if e_pos > s_pos else str(s_pos)
                    is_filler = bool(_get_attr(slot, "is_filler", False))
                    is_zebra = (leaf_idx % 2) == 1
                    row_st = STYLE_MUTED if is_filler else (STYLE_ZEBRA if is_zebra else STYLE_DEFAULT)
                    name_st = STYLE_MUTED if is_filler else (STYLE_ZEBRA_MONO if is_zebra else STYLE_MONO)
                    vals = ([rec_name] if is_grouped else []) + [
                        f"{lvl:02d}", name, range_txt, b_len, _get_attr(slot, "fm_type", "AN"),
                        _get_attr(slot, "pic", ""), _get_attr(slot, "usage", "DISPLAY"),
                        _get_attr(slot, "occurs", ""), "", "", "",
                    ]
                    styles = ([STYLE_MONO] if is_grouped else []) + [
                        row_st, name_st, STYLE_RANGE_ZEBRA if is_zebra else STYLE_RANGE_MUTED,
                        STYLE_LEN_ZEBRA if is_zebra else STYLE_LEN_BOLD, row_st,
                        name_st, row_st, row_st, row_st, row_st, row_st,
                    ]
                    rec_rows_xml.append((vals, styles))
                    rec_outlines.append(0)

        sheets.append((tab_name, _build_sheet_xml(rec_headers, rec_rows_xml, outline_levels=rec_outlines)))

    # 3b. Optional Redefines_Overlays Tab (with Slack Bytes detection)
    if redef_sheet_name:
        redef_headers = [
            "Direction", "File (FD)", "Record", "Overlay Target", "Target Span",
            "Lvl", "Field Structure", "Range", "Len", "Type",
            "Picture", "Usage", "Level 88 Conditions",
        ]
        redef_rows_xml: List[Tuple[Sequence[Any], Sequence[int]]] = []
        for rl in non_raw:
            direction = _get_attr(rl, "direction", "UNKNOWN")
            fd_name = _get_attr(rl, "fd_name", "")
            rec_name = _get_attr(rl, "record_name", "")
            rec_len = _get_attr(rl, "byte_length", 0)
            for trk in (_get_attr(rl, "tracks", []) or []):
                if _get_attr(trk, "track_kind", "") != "REDEFINES":
                    continue
                target_lbl = _get_attr(trk, "redefines_target", "") or _get_attr(trk, "label", "")
                t_start = _get_attr(trk, "start_pos", 1)
                t_end = _get_attr(trk, "end_pos", t_start)
                span_lbl = f"{t_start}-{t_end}" if t_end > t_start else str(t_start)
                trk_slots = _get_attr(trk, "slots", []) or []
                max_slot_end = max((_get_attr(s, "end_pos", 0) for s in trk_slots), default=0)
                for idx, slot in enumerate(trk_slots):
                    fid = _get_attr(slot, "field_id", "")
                    mr = rows_by_id.get(fid)
                    lvl = _get_attr(slot, "level", 1)
                    name = _get_attr(slot, "field_name", "")
                    fm_t = _get_attr(slot, "fm_type", "AN")
                    s_pos = _get_attr(slot, "start_pos", 1)
                    e_pos = _get_attr(slot, "end_pos", s_pos)
                    b_len = _get_attr(slot, "byte_length", 0)
                    range_txt = f"{s_pos}-{e_pos}" if e_pos > s_pos else str(s_pos)
                    pic = _get_attr(slot, "pic", "")
                    usage = _get_attr(slot, "usage", "DISPLAY")
                    is_filler = bool(_get_attr(slot, "is_filler", False))
                    is_zebra = (idx % 2) == 1
                    conds_src = _get_attr(slot, "conditions_88", None) or (_get_attr(mr, "conditions_88", []) if mr else [])
                    conds = "; ".join(
                        f"{_get_attr(c, 'name', '')}={','.join(_get_attr(c, 'values', []) or [])}"
                        for c in (conds_src or [])
                    )
                    st_base = STYLE_MUTED if is_filler else (STYLE_ZEBRA if is_zebra else STYLE_DEFAULT)
                    name_st = STYLE_MUTED if is_filler else (STYLE_ZEBRA_MONO if is_zebra else STYLE_MONO)
                    redef_rows_xml.append((
                        [
                            direction, fd_name, rec_name, target_lbl, span_lbl,
                            f"{lvl:02d}", name, range_txt, b_len, fm_t, pic, usage, conds,
                        ],
                        [
                            STYLE_MONO, STYLE_MONO, STYLE_MONO, STYLE_REDEFINES, STYLE_MONO,
                            st_base, name_st, STYLE_RANGE_ZEBRA if is_zebra else STYLE_RANGE_MUTED,
                            STYLE_LEN_ZEBRA if is_zebra else STYLE_LEN_BOLD, st_base,
                            name_st, st_base, st_base,
                        ],
                    ))
                # Flag trailing slack bytes if overlay stops short of target end
                expected_end = t_end if t_end > 0 else rec_len
                if max_slot_end > 0 and expected_end > max_slot_end:
                    slack_start = max_slot_end + 1
                    slack_len = expected_end - max_slot_end
                    redef_rows_xml.append((
                        [
                            direction, fd_name, rec_name, target_lbl, span_lbl,
                            "—", "TRAILING SLACK BYTES (unmapped)", f"{slack_start}-{expected_end}",
                            slack_len, "SLACK", f"{slack_len}B slack", "—", "",
                        ],
                        [STYLE_DIFF_REMOVED] * 13,
                    ))
        sheets.append((redef_sheet_name, _build_sheet_xml(redef_headers, redef_rows_xml)))

    # 4. Full_Dictionary Tab
    full_headers = [
        "Section", "Level", "Field Name", "FM Type", "Start Pos", "End Pos", "Byte Length",
        "PIC", "USAGE", "Logical Type", "Occurs", "Redefines", "Initial Value", "Level 88 Conditions", "Where-Used", "Is Filler",
    ]
    full_rows_xml: List[Tuple[Sequence[Any], Sequence[int]]] = []
    full_outlines: List[int] = []
    for r in rows:
        lvl = _get_attr(r, "level", 1)
        depth = _get_attr(r, "depth", 0)
        name = _get_attr(r, "name", "")
        pic = _get_attr(r, "pic", "")
        b_len = _get_attr(r, "byte_length", 0)
        redef = _get_attr(r, "redefines", "")
        is_filler = bool(_get_attr(r, "is_filler", False))
        in_redef = bool(_get_attr(r, "in_redefines", False))
        redef_anc = _get_attr(r, "redefines_ancestors", []) or []
        o_lvl = min(len(redef_anc), 7)
        occurs = _get_attr(r, "occurs", "") if isinstance(r, dict) else _get_attr(r, "occurs_str", "")
        init_v = _get_attr(r, "initial_value", "") if isinstance(r, dict) else _get_attr(r, "value", "")
        conds = "; ".join(
            f"{_get_attr(c, 'name', '')}={','.join(_get_attr(c, 'values', []) or [])}"
            for c in (_get_attr(r, "conditions_88", []) or [])
        )
        refs = "; ".join(_get_attr(r, "references", []) or [])
        base_st = (
            STYLE_REDEFINES if redef
            else STYLE_MUTED if is_filler
            else STYLE_REDEFINES_CHILD if in_redef
            else STYLE_GROUP if (lvl == 1 or not pic)
            else STYLE_DEFAULT
        )
        full_rows_xml.append((
            [
                _get_attr(r, "section", ""), f"{lvl:02d}", f"{'  ' * depth}{name}",
                _get_attr(r, "fm_type", "AN"), _get_attr(r, "start_pos", 1), _get_attr(r, "end_pos", 1),
                b_len, pic, _get_attr(r, "usage", "DISPLAY"), _get_attr(r, "logical_type", ""),
                occurs, redef, init_v, conds, refs, "True" if is_filler else "False",
            ],
            [
                base_st, STYLE_MONO, STYLE_MONO, base_st,
                STYLE_NUM_MONO, STYLE_NUM_MONO, STYLE_NUM_MONO,
                STYLE_MONO, base_st, base_st, base_st, STYLE_REDEFINES if redef else base_st,
                base_st, base_st, base_st, base_st,
            ],
        ))
        full_outlines.append(o_lvl)
    sheets.append((full_dict_name, _build_sheet_xml(full_headers, full_rows_xml, outline_levels=full_outlines)))

    # Assemble OOXML ZIP package
    overrides = "\n".join(
        f'  <Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="xml" ContentType="application/xml"/>\n'
        '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
        '  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>\n'
        f"{overrides}\n"
        "</Types>\n"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>\n'
        "</Relationships>\n"
    )
    sheet_entries = "\n".join(
        f'    <sheet name="{_xml_escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
        for i, (name, _) in enumerate(sheets, 1)
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
        f"  <sheets>\n{sheet_entries}\n  </sheets>\n"
        "</workbook>\n"
    )
    wb_rel_entries = "\n".join(
        f'  <Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    styles_rid = f"rId{len(sheets) + 1}"
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        f"{wb_rel_entries}\n"
        f'  <Relationship Id="{styles_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>\n'
        "</Relationships>\n"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels.encode("utf-8"))
        zf.writestr("xl/styles.xml", _styles_xml().encode("utf-8"))
        for i, (_, xml_body) in enumerate(sheets, 1):
            zf.writestr(f"xl/worksheets/sheet{i}.xml", xml_body.encode("utf-8"))

    return buf.getvalue()
