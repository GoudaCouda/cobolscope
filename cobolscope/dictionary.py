"""
Data Dictionary Generator for COBOL Programs.
Transforms Canonical IR DataDivision models into rich, business-analyst and
developer-grade data dictionaries across Markdown, HTML, CSV, and JSON formats.
"""

from __future__ import annotations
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
    extract_program_record_layouts,
    infer_logical_type,
)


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
            "start_line": self.start_line,
            "end_line": self.end_line,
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

    def _traverse_field(self, field: DataField, section: str, depth: int) -> None:
        if self.hide_fillers and field.is_filler:
            return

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
        )
        self.rows.append(row)

        for child in field.children:
            self._traverse_field(child, section, depth + 1)

    def _build_context(self) -> Dict[str, Any]:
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
            "fd_directions": self.fd_directions,
            "available_sections": available_sections,
            "available_types": available_types,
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
        return template.render(self._build_context())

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
            ])
        return output.getvalue()

    def to_record_layout_csv(
        self,
        direction: Optional[str] = None,
        include_raw_buffers: bool = False,
    ) -> str:
        """Renders horizontal (across-the-top) 1-based COBOL record layouts as RFC-4180 CSV."""
        dir_filter = direction.upper().strip() if direction else "ALL"
        selected = [
            rl
            for rl in self.record_layouts
            if (include_raw_buffers or not rl.is_raw_buffer)
            and (dir_filter == "ALL" or rl.direction.upper() == dir_filter)
        ]
        if not selected:
            return ""

        output = io.StringIO()
        writer = csv.writer(output, lineterminator="\n")

        def _fmt_pic_usage(slot: Any) -> str:
            if slot.pic:
                return f"{slot.pic} ({slot.usage})"
            return slot.usage

        def _fmt_notes(slot: Any) -> str:
            parts: List[str] = []
            if slot.is_filler:
                parts.append("FILLER")
            elif slot.logical_type:
                parts.append(slot.logical_type)
            if slot.occurs:
                parts.append(f"OCCURS {slot.occurs}")
            if slot.conditions_88:
                cond_str = "; ".join(
                    f"{c['name']}={','.join(c['values'])}"
                    for c in slot.conditions_88
                )
                parts.append(f"88: {cond_str}")
            return " | ".join(parts)

        for idx, rl in enumerate(selected):
            if idx > 0:
                writer.writerow([])
            src_label = (
                rl.layout_source
                if rl.layout_source == "FD_RECORD" or not rl.associated_fd_record
                else f"{rl.layout_source} (FD: {rl.associated_fd_record})"
            )
            meta = [
                "=== RECORD LAYOUT ===",
                f"Program: {rl.program_id}",
                f"Direction: {rl.direction}",
                f"File (FD): {rl.fd_name}",
                f"Record: {rl.record_name}",
                f"Source: {src_label}",
                f"Length: {rl.byte_length} bytes",
            ]
            if rl.length_mismatch and rl.fd_byte_length:
                meta.append(f"FD Length Mismatch: FD is {rl.fd_byte_length} bytes")
            if rl.dsns:
                meta.append(f"DSN: {'; '.join(rl.dsns)}")
            writer.writerow(meta)

            for track in rl.tracks:
                if not track.slots:
                    continue
                if track.track_kind != "PRIMARY":
                    writer.writerow([])
                    pos_label = (
                        f"Pos {track.start_pos}-{track.end_pos}"
                        if track.end_pos > track.start_pos
                        else f"Pos {track.start_pos}"
                    )
                    if track.track_kind == "REDEFINES":
                        writer.writerow([
                            "=== REDEFINES OVERLAY ===",
                            f"REDEFINES {track.redefines_target or ''}".strip(),
                            pos_label,
                        ])
                    else:
                        writer.writerow([
                            "=== OCCURS ELEMENT ===",
                            track.label,
                            pos_label,
                        ])

                writer.writerow(["Track", *(f"Pos {s.pos_range}" for s in track.slots)])
                writer.writerow(["Field Name", *(s.field_name for s in track.slots)])
                writer.writerow(["PIC / Usage", *(_fmt_pic_usage(s) for s in track.slots)])
                writer.writerow(["Length (Bytes)", *(s.byte_length for s in track.slots)])
                writer.writerow(["Type / Notes", *(_fmt_notes(s) for s in track.slots)])

        return output.getvalue()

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
) -> str:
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
        content = gen.to_markdown()
    elif fmt == "html":
        content = gen.to_html()
    elif fmt == "csv":
        content = gen.to_csv()
    elif fmt == "record_csv":
        content = gen.to_record_layout_csv()
    elif fmt == "json":
        content = gen.to_json()
    else:
        raise ValueError(f"Unknown format '{format}'. Supported: markdown, html, csv, record_csv, json")

    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")

    return content
