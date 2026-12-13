"""
Data Dictionary Generator for COBOL Programs.
Transforms Canonical IR DataDivision models into rich, business-analyst and
developer-grade data dictionaries across Markdown, HTML, CSV, and JSON formats.
"""

from __future__ import annotations
import base64
import csv
import io
import json
from typing import List, Dict, Optional, Any
from pathlib import Path

import jinja2

from cobolscope.models import (
    ProgramModel,
    DataField,
    RecordLayout,
    RecordIoDiffSummary,
    compute_record_io_diffs,
    extract_program_record_layouts,
    fm_data_type,
    infer_logical_type,
    render_record_copybook,
)
from cobolscope.xlsx_writer import build_data_dictionary_xlsx


# ---------------------------------------------------------
# Flattened Row Model for Dictionary Exporters
# ---------------------------------------------------------

class DictionaryRow:
    def __init__(
        self,
        section: str,
        level: int,
        name: str,
        id: str,
        qualified_name: str,
        logical_type: str,
        pic: str,
        usage: str,
        byte_offset: int,
        relative_offset: int,
        byte_length: int,
        occurs_str: str,
        redefines: str,
        value: str,
        conditions_88: List[Dict[str, Any]],
        references: List[str],
        is_filler: bool,
        depth: int,
        element_byte_length: int = 0,
        start_line: int = 0,
        end_line: int = 0,
        start_pos: int = 1,
        end_pos: int = 1,
        fm_type: str = "AN",
        root_field_id: str = "",
        in_redefines: bool = False,
        is_redefines_root: bool = False,
        redefines_depth: int = 0,
        redefines_ancestors: Optional[List[str]] = None,
        has_children: bool = False,
        tree_guides: Optional[List[str]] = None,
        group_ancestors: Optional[List[str]] = None,
        child_count: int = 0,
        is_05_break: bool = False,
        source_file: str = "",
        is_from_copybook: bool = False,
        copy_line: int = 0,
    ):
        self.section = section
        self.level = level
        self.name = name
        self.id = id
        self.qualified_name = qualified_name
        self.logical_type = logical_type
        self.pic = pic
        self.usage = usage
        self.byte_offset = byte_offset
        self.relative_offset = relative_offset
        self.byte_length = byte_length
        self.element_byte_length = element_byte_length or byte_length
        self.occurs_str = occurs_str
        self.redefines = redefines
        self.value = value
        self.conditions_88 = conditions_88
        self.references = references
        self.is_filler = is_filler
        self.depth = depth
        self.start_line = start_line
        self.end_line = end_line
        self.start_pos = start_pos
        self.end_pos = end_pos
        self.fm_type = fm_type
        self.root_field_id = root_field_id
        self.in_redefines = in_redefines
        self.is_redefines_root = is_redefines_root
        self.redefines_depth = redefines_depth
        self.redefines_ancestors = list(redefines_ancestors or [])
        self.has_children = has_children
        self.tree_guides = list(tree_guides or [])
        self.group_ancestors = list(group_ancestors or [])
        self.child_count = child_count
        self.is_05_break = is_05_break
        self.source_file = source_file
        self.is_from_copybook = is_from_copybook
        self.copy_line = copy_line

    def to_dict(self) -> Dict[str, Any]:
        return {
            "section": self.section,
            "level": self.level,
            "name": self.name,
            "id": self.id,
            "qualified_name": self.qualified_name,
            "logical_type": self.logical_type,
            "pic": self.pic,
            "usage": self.usage,
            "byte_offset": self.byte_offset,
            "relative_offset": self.relative_offset,
            "byte_length": self.byte_length,
            "element_byte_length": self.element_byte_length,
            "occurs": self.occurs_str,
            "redefines": self.redefines,
            "initial_value": self.value,
            "conditions_88": self.conditions_88,
            "references": self.references,
            "is_filler": self.is_filler,
            "depth": self.depth,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "start_pos": self.start_pos,
            "end_pos": self.end_pos,
            "fm_type": self.fm_type,
            "root_field_id": self.root_field_id,
            "in_redefines": self.in_redefines,
            "is_redefines_root": self.is_redefines_root,
            "redefines_depth": self.redefines_depth,
            "redefines_ancestors": self.redefines_ancestors,
            "has_children": self.has_children,
            "tree_guides": self.tree_guides,
            "is_05_break": self.is_05_break,
            "child_count": self.child_count,
            "group_ancestors": self.group_ancestors,
            "occurs_str": self.occurs_str,
            "value": self.value,
            "source_file": self.source_file,
            "is_from_copybook": self.is_from_copybook,
            "copy_line": self.copy_line,
        }


# ---------------------------------------------------------
# Jinja2 Template Environment & Helpers
# ---------------------------------------------------------

def _create_jinja_env() -> jinja2.Environment:
    """Initializes a Jinja2 template environment with loaders and custom filters."""
    try:
        loader = jinja2.PackageLoader("cobolscope", "templates")
    except Exception:
        loader = jinja2.FileSystemLoader(str(Path(__file__).resolve().parent / "templates"))

    env = jinja2.Environment(
        loader=loader,
        autoescape=jinja2.select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )

    def format_bytes(val: Any) -> str:
        try:
            return f"{int(val):,} bytes"
        except (ValueError, TypeError):
            return f"{val} bytes"

    def format_md_pic_usage(r: DictionaryRow) -> str:
        pic_usage = f"`{r.pic}`" if r.pic else f"*{r.usage}*"
        if r.pic and r.usage != "DISPLAY":
            pic_usage += f"<br/>*{r.usage}*"
        return pic_usage

    def format_md_attributes(r: DictionaryRow) -> str:
        attrs = []
        if r.redefines:
            attrs.append(f"<mark>REDEFINES {r.redefines}</mark>")
        if r.occurs_str:
            attrs.append(f"**OCCURS:** {r.occurs_str}")
        if r.value:
            attrs.append(f"**Default:** `{r.value}`")
        for c in r.conditions_88:
            vals_str = ", ".join(f"'{v}'" if not v.startswith("'") else v for v in c["values"])
            attrs.append(f"• `88 {c['name']}`: {vals_str}")
        return "<br/>".join(attrs) if attrs else "—"

    def format_md_references(r: DictionaryRow) -> str:
        if not r.references:
            return "—"
        formatted = []
        for ref in r.references:
            if " > " in ref:
                sec, para = ref.split(" > ", 1)
                formatted.append(f"`{sec}`<br/><small>*{para}*</small>")
            else:
                formatted.append(f"`{ref}`")
        if len(formatted) <= 3:
            return "<br/>&nbsp;<br/>".join(formatted)
        return f"{'<br/>&nbsp;<br/>'.join(formatted[:2])}<br/>*( +{len(formatted)-2} more)*"

    env.filters["format_bytes"] = format_bytes
    env.filters["format_md_pic_usage"] = format_md_pic_usage
    env.filters["format_md_attributes"] = format_md_attributes
    env.filters["format_md_references"] = format_md_references

    return env


_jinja_env: Optional[jinja2.Environment] = None


def get_jinja_env() -> jinja2.Environment:
    """Returns the cached Jinja2 environment singleton."""
    global _jinja_env
    if _jinja_env is None:
        _jinja_env = _create_jinja_env()
    return _jinja_env


# ---------------------------------------------------------
# Data Dictionary Collector & Exporter
# ---------------------------------------------------------

class DataDictionaryGenerator:
    """Generates comprehensive multi-format data dictionaries from a ProgramModel."""

    def __init__(
        self,
        program: ProgramModel,
        hide_fillers: bool = False,
        source_code: Optional[str] = None,
        file_mappings: Optional[List[Any]] = None,
    ):
        self.program = program
        self.hide_fillers = hide_fillers
        self.file_mappings = file_mappings or []
        if source_code is not None:
            self.source_code = source_code
        else:
            self.source_code = getattr(program, "source_code", None)
            if not self.source_code and hasattr(program, "get_source_text"):
                self.source_code = program.get_source_text()
        self.usage_index = program.get_field_usage_index()
        self._main_source_names: set[str] = set()
        prog_src = getattr(program, "source_file", "") or ""
        if prog_src:
            p_src = Path(prog_src)
            self._main_source_names.add(p_src.name.lower())
            self._main_source_names.add(p_src.stem.lower())
        if getattr(program, "program_id", ""):
            self._main_source_names.add(program.program_id.lower())
        self._copy_line_map: Dict[str, int] = self._index_copy_lines(self.source_code or "")
        self.rows: List[DictionaryRow] = []
        self._collect_rows()
        self.record_layouts: List[RecordLayout] = extract_program_record_layouts(
            program,
            file_mappings=self.file_mappings,
            hide_fillers=hide_fillers,
        )
        self.fd_directions: Dict[str, str] = {}
        for rl in self.record_layouts:
            sec_key = f"FILE: {rl.fd_name}"
            if sec_key not in self.fd_directions:
                self.fd_directions[sec_key] = rl.direction
        self.record_io_diffs: List[RecordIoDiffSummary] = compute_record_io_diffs(
            program,
            self.record_layouts,
        )
        self.root_copybooks: Dict[str, str] = self._build_root_copybooks()

    @staticmethod
    def _index_copy_lines(source_code: str) -> Dict[str, int]:
        import re

        copy_re = re.compile(r"\bCOPY\s+['\"]?([A-Za-z0-9_-]+)['\"]?", re.IGNORECASE)
        mapping: Dict[str, int] = {}
        for idx, line in enumerate(source_code.splitlines(), start=1):
            if (len(line) >= 7 and line[6] in ("*", "/")) or line.lstrip().startswith("*>"):
                continue
            m = copy_re.search(line)
            if m:
                key = m.group(1).upper()
                if key not in mapping:
                    mapping[key] = idx
        return mapping

    def _collect_rows(self) -> None:
        dd = self.program.data_dictionary

        # 1. FILE SECTION
        for fd in dd.file_section:
            sec_name = f"FILE: {fd.name}"
            for rec in fd.records:
                self._traverse_field(rec, sec_name, depth=0)

        # 2. WORKING-STORAGE SECTION
        for field in dd.working_storage_section:
            self._traverse_field(field, "WORKING-STORAGE", depth=0)

        # 3. LINKAGE SECTION
        for field in dd.linkage_section:
            self._traverse_field(field, "LINKAGE", depth=0)

        # 4. LOCAL-STORAGE SECTION
        for field in dd.local_storage_section:
            self._traverse_field(field, "LOCAL-STORAGE", depth=0)

        self._compute_tree_metadata()

    def _compute_tree_metadata(self) -> None:
        n = len(self.rows)
        seen_05_in_root: Dict[str, bool] = {}
        parent_stack: List[DictionaryRow] = []

        for i, row in enumerate(self.rows):
            while parent_stack and (
                parent_stack[-1].section != row.section or parent_stack[-1].depth >= row.depth
            ):
                parent_stack.pop()

            row.group_ancestors = [p.id for p in parent_stack if p.id]
            for p in parent_stack:
                p.child_count += 1

            root_key = row.root_field_id or f"{row.section}:{row.depth}"
            if row.depth == 0:
                seen_05_in_root[root_key] = False
            elif row.level == 5:
                if seen_05_in_root.get(root_key, False):
                    row.is_05_break = True
                seen_05_in_root[root_key] = True

            guides: List[str] = []
            if row.depth > 0:
                for lvl in range(1, row.depth + 1):
                    if lvl == row.depth:
                        is_last = True
                        for j in range(i + 1, n):
                            nxt = self.rows[j]
                            if nxt.section != row.section or nxt.depth < lvl:
                                break
                            if nxt.depth == lvl:
                                is_last = False
                                break
                        guides.append("elbow" if is_last else "tee")
                    else:
                        has_more = False
                        for j in range(i + 1, n):
                            nxt = self.rows[j]
                            if nxt.section != row.section or nxt.depth < lvl:
                                break
                            if nxt.depth == lvl:
                                has_more = True
                                break
                        guides.append("line" if has_more else "")
            row.tree_guides = guides
            parent_stack.append(row)

    def _build_root_copybooks(self) -> Dict[str, str]:
        copybooks: Dict[str, str] = {}
        for rl in self.record_layouts:
            if rl.record_field_id and rl.copybook_text:
                copybooks.setdefault(rl.record_field_id, rl.copybook_text)

        dd = self.program.data_dictionary
        if not dd:
            return copybooks

        def _index_roots(roots: List[DataField], fd_name: str = "") -> None:
            for f in roots:
                if not f.id or f.id in copybooks:
                    continue
                name_up = (f.name or "").upper().strip()
                sibs = [
                    s
                    for s in roots
                    if s is not f and s.redefines and s.redefines.upper().strip() == name_up
                ]
                copybooks[f.id] = render_record_copybook(
                    f,
                    redefine_siblings=sibs,
                    program_id=self.program.program_id,
                    fd_name=fd_name,
                    byte_length=max(f.byte_length, 0),
                )

        for fd in dd.file_section:
            _index_roots(fd.records, fd_name=fd.name)
        _index_roots(dd.working_storage_section)
        _index_roots(dd.linkage_section)
        _index_roots(dd.local_storage_section)
        return copybooks

    def _traverse_field(
        self,
        field: DataField,
        section: str,
        depth: int,
        root_offset: Optional[int] = None,
        root_field_id: str = "",
        redef_ancestors: Optional[List[str]] = None,
    ) -> None:
        if self.hide_fillers and field.is_filler:
            return

        if depth == 0 or root_offset is None:
            root_offset = field.byte_offset
            root_field_id = field.id or ""

        cur_ancestors = list(redef_ancestors or [])
        is_redef_root = bool(field.redefines)
        in_redef = is_redef_root or bool(cur_ancestors)
        redef_depth = len(cur_ancestors) + (1 if is_redef_root else 0)
        child_ancestors = cur_ancestors + ([field.id] if (is_redef_root and field.id) else [])

        rel_0 = (field.byte_offset - root_offset) if field.byte_offset >= root_offset else field.relative_offset
        rel_0 = max(rel_0, 0)
        b_len = max(field.byte_length, 0)
        start_pos = rel_0 + 1
        end_pos = rel_0 + b_len if b_len > 0 else start_pos

        occurs_str = ""
        if field.occurs_max:
            if field.occurs_min and field.occurs_min != field.occurs_max:
                occurs_str = f"{field.occurs_min} TO {field.occurs_max}"
            else:
                occurs_str = str(field.occurs_max)
            if field.depending_on:
                occurs_str += f" (DEPENDING ON {field.depending_on})"
            if field.indexed_by:
                occurs_str += f" [INDEXED BY {', '.join(field.indexed_by)}]"

        c88_list = [{"name": c.name, "values": c.values} for c in field.conditions_88]

        # References
        refs = self.usage_index.get(field.id or "", [])
        clean_refs = list(dict.fromkeys(r for r in refs if not r.startswith("SECTION:")))

        start_line = field.location.start_line if field.location else 0
        end_line = field.location.end_line if field.location else 0
        raw_src_file = field.location.source_file if field.location else ""
        src_name = Path(raw_src_file).name if raw_src_file else ""
        src_stem = Path(raw_src_file).stem.lower() if raw_src_file else ""
        is_from_copybook = bool(
            src_name
            and src_name.lower() not in self._main_source_names
            and src_stem not in self._main_source_names
        )
        copy_line = self._copy_line_map.get(src_stem.upper(), 0) if is_from_copybook else 0

        row = DictionaryRow(
            section=section,
            level=field.level,
            name=field.name,
            id=field.id or "",
            qualified_name=field.qualified_name or field.name,
            logical_type=infer_logical_type(field),
            pic=field.pic or "",
            usage=field.usage or "DISPLAY",
            byte_offset=field.byte_offset,
            relative_offset=field.relative_offset,
            byte_length=field.byte_length,
            element_byte_length=field.element_byte_length,
            occurs_str=occurs_str,
            redefines=field.redefines or "",
            value=field.value or "",
            conditions_88=c88_list,
            references=clean_refs,
            is_filler=field.is_filler,
            depth=depth,
            start_line=start_line,
            end_line=end_line,
            start_pos=start_pos,
            end_pos=end_pos,
            fm_type=fm_data_type(field),
            root_field_id=root_field_id,
            in_redefines=in_redef,
            is_redefines_root=is_redef_root,
            redefines_depth=redef_depth,
            redefines_ancestors=cur_ancestors,
            has_children=bool(field.children),
            source_file=src_name,
            is_from_copybook=is_from_copybook,
            copy_line=copy_line,
        )
        self.rows.append(row)

        for child in field.children:
            self._traverse_field(
                child,
                section,
                depth + 1,
                root_offset=root_offset,
                root_field_id=root_field_id,
                redef_ancestors=child_ancestors,
            )

    def _build_context(self, include_xlsx: bool = False) -> Dict[str, Any]:
        """Assembles data context for Jinja2 template rendering."""
        total_fields = len(self.rows)
        total_88s = sum(len(r.conditions_88) for r in self.rows)
        total_redefines = sum(1 for r in self.rows if r.redefines)
        ws_bytes = self.program.data_dictionary.working_storage_bytes or sum(
            r.byte_length
            for r in self.rows
            if r.section == "WORKING-STORAGE" and r.level == 1 and not r.redefines
        )

        sections: Dict[str, List[DictionaryRow]] = {}
        for r in self.rows:
            sections.setdefault(r.section, []).append(r)

        available_sections = list(sections.keys())
        available_types = sorted({r.logical_type for r in self.rows if r.logical_type})

        fd_counts: Dict[str, int] = {}
        for rl in self.record_layouts:
            if not rl.is_raw_buffer:
                k = rl.fd_name.upper().strip()
                fd_counts[k] = fd_counts.get(k, 0) + 1

        def _is_report_fd(fd_name: str) -> bool:
            up = fd_name.upper().strip()
            if fd_counts.get(up, 0) >= 3:
                return True
            return any(kw in up for kw in ("REPORT", "PRINT", "RPT", "SYSOUT"))

        record_filter_groups: Dict[str, List[Dict[str, Any]]] = {
            "input_records": [],
            "output_records": [],
            "io_records": [],
            "report_records": [],
            "other_records": [],
        }
        covered_fd_sections: set[str] = set()
        for idx, rl in enumerate(self.record_layouts):
            if rl.is_raw_buffer:
                continue
            covered_fd_sections.add(f"FILE: {rl.fd_name}")
            entry = {
                "index": idx,
                "record_name": rl.record_name,
                "fd_name": rl.fd_name,
                "byte_length": rl.byte_length,
                "direction": rl.direction,
            }
            if rl.direction == "INPUT":
                record_filter_groups["input_records"].append(entry)
            elif rl.direction == "I-O":
                record_filter_groups["io_records"].append(entry)
            elif rl.direction == "OUTPUT":
                if _is_report_fd(rl.fd_name):
                    record_filter_groups["report_records"].append(entry)
                else:
                    record_filter_groups["output_records"].append(entry)
            else:
                record_filter_groups["other_records"].append(entry)

        friendly_sec_names = {
            "WORKING-STORAGE": "Working Storage",
            "LINKAGE": "Linkage",
            "LOCAL-STORAGE": "Local Storage",
        }
        memory_sections = [
            {"value": sec, "label": friendly_sec_names.get(sec, sec)}
            for sec in available_sections
            if sec not in covered_fd_sections
        ]

        para_locs = {}
        for p in getattr(self.program, "paragraphs", []):
            if p.location:
                para_locs[p.name.upper().strip()] = {
                    "start_line": p.location.start_line,
                    "end_line": p.location.end_line,
                }

        return {
            "program": self.program,
            "source_code": self.source_code or "",
            "paragraph_locations": para_locs,
            "summary": {
                "total_fields": total_fields,
                "total_88s": total_88s,
                "total_redefines": total_redefines,
                "ws_bytes": ws_bytes,
            },
            "file_controls": self.program.data_dictionary.file_controls if hasattr(self.program.data_dictionary, 'file_controls') else [],
            "file_mappings": self.file_mappings,
            "sections": sections,
            "rows": self.rows,
            "dictionary_rows": [r.to_dict() for r in self.rows],
            "record_layouts": [rl.model_dump(mode="json") for rl in self.record_layouts],
            "record_io_diffs": [d.model_dump(mode="json") for d in self.record_io_diffs],
            "root_copybooks": self.root_copybooks,
            "xlsx_base64": base64.b64encode(self.to_xlsx_bytes()).decode("ascii") if include_xlsx else "",
            "fd_directions": self.fd_directions,
            "record_filter_groups": record_filter_groups,
            "memory_sections": memory_sections,
            "available_sections": available_sections,
            "available_types": available_types,
        }

    def to_portal_dict(self, include_xlsx: bool = True) -> Dict[str, Any]:
        """Returns a JSON-serializable payload for native Portal Data Dictionary mounting."""
        ctx = self._build_context(include_xlsx=include_xlsx)
        return {
            "program_id": self.program.program_id,
            "paragraph_locations": ctx["paragraph_locations"],
            "summary": ctx["summary"],
            "dictionary_rows": ctx["dictionary_rows"],
            "record_layouts": ctx["record_layouts"],
            "record_io_diffs": ctx["record_io_diffs"],
            "root_copybooks": ctx["root_copybooks"],
            "xlsx_base64": ctx["xlsx_base64"],
            "fd_directions": ctx["fd_directions"],
            "record_filter_groups": ctx["record_filter_groups"],
            "memory_sections": ctx["memory_sections"],
            "available_sections": ctx["available_sections"],
            "available_types": ctx["available_types"],
        }

    def to_markdown(self) -> str:
        """Renders GitHub Flavored Markdown documentation via Jinja2."""
        env = get_jinja_env()
        template = env.get_template("data_dictionary.md.j2")
        return template.render(self._build_context())

    def to_html(self) -> str:
        """Renders an interactive, searchable standalone HTML data dictionary via Jinja2."""
        env = get_jinja_env()
        template = env.get_template("data_dictionary.html.j2")
        return template.render(self._build_context(include_xlsx=True))

    def to_csv(self) -> str:
        """Renders flat CSV table suitable for spreadsheet import."""
        output = io.StringIO()
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow([
            "Section",
            "Level",
            "Field Name",
            "Field ID",
            "Qualified Path",
            "Logical Type",
            "PIC",
            "USAGE",
            "Byte Offset",
            "Relative Offset",
            "Byte Length",
            "Occurs",
            "Redefines",
            "Initial Value",
            "Level 88 Conditions",
            "Referencing Paragraphs",
            "Is Filler",
            "Start Pos",
            "End Pos",
            "FM Type",
        ])

        for r in self.rows:
            conds_str = "; ".join(f"{c['name']} = {','.join(c['values'])}" for c in r.conditions_88)
            refs_str = "; ".join(r.references)
            writer.writerow([
                r.section,
                r.level,
                r.name,
                r.id,
                r.qualified_name,
                r.logical_type,
                r.pic,
                r.usage,
                r.byte_offset,
                r.relative_offset,
                r.byte_length,
                r.occurs_str,
                r.redefines,
                r.value,
                conds_str,
                refs_str,
                r.is_filler,
                r.start_pos,
                r.end_pos,
                r.fm_type,
            ])
        return output.getvalue()

    def to_record_layout_csv(
        self,
        direction: Optional[str] = None,
        include_raw_buffers: bool = False,
    ) -> str:
        """Renders clean, flat vertical IBM File Manager Template CSV for Input/Output records."""
        dir_filter = direction.upper().strip() if direction else "ALL"
        selected = [
            rl
            for rl in self.record_layouts
            if (include_raw_buffers or not rl.is_raw_buffer)
            and (dir_filter == "ALL" or rl.direction.upper() == dir_filter)
        ]
        if not selected:
            return ""

        rows_by_id = {r.id: r for r in self.rows if r.id}
        output = io.StringIO()
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow([
            "Direction",
            "File (FD)",
            "Record",
            "Source",
            "Ref",
            "Level",
            "Field Name",
            "Type",
            "Start",
            "End",
            "Length",
            "Picture",
            "Usage",
            "Redefines",
            "Occurs",
            "Level 88 Conditions",
            "DSN",
        ])

        for rl in selected:
            src_label = (
                rl.layout_source
                if rl.layout_source == "FD_RECORD" or not rl.associated_fd_record
                else f"{rl.layout_source} (FD: {rl.associated_fd_record})"
            )
            dsn_str = "; ".join(rl.dsns)
            matched = [rows_by_id[fid] for fid in rl.row_field_ids if fid in rows_by_id]
            if matched:
                min_depth = min(r.depth for r in matched)
                for ref_idx, r in enumerate(matched, 1):
                    indent = "  " * max(r.depth - min_depth, 0)
                    conds_str = "; ".join(f"{c['name']}={','.join(c['values'])}" for c in r.conditions_88)
                    writer.writerow([
                        rl.direction,
                        rl.fd_name,
                        rl.record_name,
                        src_label,
                        ref_idx,
                        f"{r.level:02d}",
                        f"{indent}{r.name}",
                        r.fm_type,
                        r.start_pos,
                        r.end_pos,
                        r.byte_length,
                        r.pic,
                        r.usage,
                        r.redefines,
                        r.occurs_str,
                        conds_str,
                        dsn_str,
                    ])
            else:
                ref_idx = 0
                for track in rl.tracks:
                    for s in track.slots:
                        ref_idx += 1
                        conds_str = "; ".join(f"{c['name']}={','.join(c['values'])}" for c in s.conditions_88)
                        writer.writerow([
                            rl.direction,
                            rl.fd_name,
                            rl.record_name,
                            src_label,
                            ref_idx,
                            f"{s.level:02d}",
                            s.field_name,
                            s.fm_type,
                            s.start_pos,
                            s.end_pos,
                            s.byte_length,
                            s.pic,
                            s.usage,
                            s.redefines,
                            s.occurs,
                            conds_str,
                            dsn_str,
                        ])

        return output.getvalue()

    def to_copybook(
        self,
        record_name: Optional[str] = None,
        direction: Optional[str] = None,
    ) -> str:
        """Renders IBM File Manager-ready fixed-format COBOL copybook (.cpy) for record(s)."""
        if record_name:
            target_up = record_name.upper().strip()
            for rl in self.record_layouts:
                if rl.record_name.upper().strip() == target_up and rl.copybook_text:
                    return rl.copybook_text
            f = self.program.find_field(record_name)
            if f is not None:
                if f.id and f.id in self.root_copybooks:
                    return self.root_copybooks[f.id]
                return render_record_copybook(f, program_id=self.program.program_id)
            return ""

        dir_filter = direction.upper().strip() if direction else "ALL"
        selected = [
            rl
            for rl in self.record_layouts
            if not rl.is_raw_buffer
            and rl.copybook_text
            and (dir_filter == "ALL" or rl.direction.upper() == dir_filter)
        ]
        return "\n".join(rl.copybook_text.rstrip("\n") for rl in selected) + ("\n" if selected else "")

    def to_xlsx_bytes(self) -> bytes:
        """Renders a formatted multi-tab Excel (.xlsx) workbook."""
        return build_data_dictionary_xlsx(
            program_id=self.program.program_id,
            rows=self.rows,
            record_layouts=self.record_layouts,
            record_io_diffs=self.record_io_diffs,
        )

    def to_json(self, indent: int = 2) -> str:
        """Renders structured JSON representation."""
        data = {
            "program_id": self.program.program_id,
            "fields": [r.to_dict() for r in self.rows],
        }
        return json.dumps(data, indent=indent)


# ---------------------------------------------------------
# Convenience Pipeline Functions
# ---------------------------------------------------------

def generate_data_dictionary(
    source_or_model: ProgramModel | str | Path,
    format: str = "markdown",
    hide_fillers: bool = False,
    output_path: Optional[str | Path] = None,
    source_code: Optional[str] = None,
    file_mappings: Optional[List[Any]] = None,
) -> str | bytes:
    """
    High-level entry point to generate a data dictionary in any format.
    Accepts a ProgramModel, COBOL source file path, or JSON file path.
    """
    if isinstance(source_or_model, ProgramModel):
        model = source_or_model
    else:
        path = Path(source_or_model)
        if path.suffix.lower() == ".json":
            model = ProgramModel.from_json(path.read_text(encoding="utf-8"))
        else:
            from cobolscope.parser import parse
            data = parse(str(path))
            model = ProgramModel.from_dict(data)

    gen = DataDictionaryGenerator(
        model,
        hide_fillers=hide_fillers,
        source_code=source_code,
        file_mappings=file_mappings,
    )
    fmt = format.lower().strip()

    if fmt in ("md", "markdown"):
        content: str | bytes = gen.to_markdown()
    elif fmt == "html":
        content = gen.to_html()
    elif fmt == "csv":
        content = gen.to_csv()
    elif fmt == "record_csv":
        content = gen.to_record_layout_csv()
    elif fmt in ("copybook", "cpy"):
        content = gen.to_copybook()
    elif fmt == "xlsx":
        content = gen.to_xlsx_bytes()
    elif fmt == "json":
        content = gen.to_json()
    else:
        raise ValueError(f"Unknown format '{format}'. Supported: markdown, html, csv, record_csv, copybook, xlsx, json")

    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            out.write_bytes(content)
        else:
            out.write_text(content, encoding="utf-8")

    return content
