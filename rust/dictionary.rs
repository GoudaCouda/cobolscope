mod export;
mod records;
use crate::references;
use cobol_rs::{asg::data_extractor::DataFieldIr as Field, ProgramAsg};
use serde::Serialize;
use std::{io::Write, path::Path};

#[derive(Serialize)]
pub(crate) struct Dictionary<'a> {
    program_id: &'a str,
    pub fields: Vec<Row<'a>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub xlsx_base64: Option<String>,
}

#[derive(Serialize)]
struct Condition<'a> {
    name: &'a str,
    values: &'a [String],
}

#[derive(Serialize)]
pub(crate) struct Row<'a> {
    section: &'a str,
    level: u8,
    name: &'a str,
    id: &'a str,
    qualified_name: &'a str,
    logical_type: &'a str,
    pic: &'a str,
    usage: &'a str,
    byte_offset: i64,
    relative_offset: i64,
    byte_length: i64,
    element_byte_length: i64,
    occurs: String,
    redefines: &'a str,
    conditions_88: Vec<Condition<'a>>,
    references: &'a [String],
    is_filler: bool,
    depth: usize,
    start_line: usize,
    end_line: usize,
    start_pos: i64,
    end_pos: i64,
    fm_type: &'static str,
    root_field_id: &'a str,
    in_redefines: bool,
    is_redefines_root: bool,
    redefines_depth: usize,
    has_children: bool,
    child_count: usize,
    parent_id: Option<&'a str>,
    value: &'a str,
    source_file: &'a str,
    is_from_copybook: bool,
    copy_line: Option<usize>,
}

fn occurs(field: &Field) -> String {
    let Some(max) = field.occurs_max.filter(|&n| n > 0) else {
        return String::new();
    };
    let mut result = match field.occurs_min {
        Some(min) if min > 0 && min != max => format!("{min} TO {max}"),
        _ => max.to_string(),
    };
    if let Some(name) = &field.depending_on {
        result.push_str(&format!(" (DEPENDING ON {name})"));
    }
    if !field.indexed_by.is_empty() {
        result.push_str(&format!(" [INDEXED BY {}]", field.indexed_by.join(", ")));
    }
    result
}

fn file_manager_type(field: &Field) -> &'static str {
    let usage = field.usage.replace('-', "_");
    let pic = field.pic.as_deref().unwrap_or_default();
    if matches!(usage.as_str(), "COMP_3" | "COMPUTATIONAL_3") || usage.contains("PACKED") {
        "PD"
    } else if matches!(
        usage.as_str(),
        "COMP_1" | "COMP_2" | "COMPUTATIONAL_1" | "COMPUTATIONAL_2"
    ) {
        "FP"
    } else if usage.contains("COMP") || usage.contains("BINARY") {
        "BI"
    } else if field.children.is_empty() && pic.contains('9') && !pic.contains(['X', 'A']) {
        "ZD"
    } else {
        "AN"
    }
}

struct Layout<'a> {
    dictionary: Dictionary<'a>,
    references: &'a references::Index,
    hide_fillers: bool,
    parents: Vec<&'a str>,
    overlay_depth: usize,
}

impl<'a> Layout<'a> {
    fn section(&mut self, section: &'a str, roots: &'a [Field]) {
        for root in roots {
            if self.hide_fillers && root.is_filler {
                continue;
            }
            self.visit(section, root, root);
        }
    }

    fn visit(&mut self, section: &'a str, root: &'a Field, field: &'a Field) {
        let index = self.dictionary.fields.len();
        let relative = if field.byte_offset >= root.byte_offset {
            field.byte_offset - root.byte_offset
        } else {
            field.relative_offset.max(0)
        };
        let location = &field.location;
        let path = Path::new(location.source_file.as_deref().unwrap_or_default());
        let source_file = path
            .file_name()
            .and_then(|s| s.to_str())
            .unwrap_or_default();
        let copy_line = location.include_line;
        let is_from_copybook = copy_line.is_some();
        let redefines = field.redefines.as_deref().unwrap_or_default();
        let overlay = !redefines.is_empty();
        let value = field.value.as_deref().unwrap_or_default();
        let occurs = occurs(field);
        self.dictionary.fields.push(Row {
            section,
            level: field.level,
            name: &field.name,
            id: &field.id,
            qualified_name: &field.qualified_name,
            logical_type: &field.logical_type,
            pic: field.pic.as_deref().unwrap_or_default(),
            usage: &field.usage,
            byte_offset: field.byte_offset,
            relative_offset: field.relative_offset,
            byte_length: field.byte_length,
            element_byte_length: field.element_byte_length,
            occurs,
            redefines,
            value,
            conditions_88: field
                .conditions88
                .iter()
                .map(|c| Condition {
                    name: c.name.as_deref().unwrap_or_default(),
                    values: &c.values,
                })
                .collect(),
            references: self
                .references
                .get(&field.id)
                .map(Vec::as_slice)
                .unwrap_or_default(),
            is_filler: field.is_filler,
            depth: self.parents.len(),
            start_line: location.start_line,
            end_line: location.end_line,
            start_pos: relative + 1,
            end_pos: relative + field.byte_length.max(1),
            fm_type: file_manager_type(field),
            root_field_id: &root.id,
            in_redefines: overlay || self.overlay_depth > 0,
            is_redefines_root: overlay,
            redefines_depth: self.overlay_depth + usize::from(overlay),
            has_children: !field.children.is_empty(),
            child_count: 0,
            parent_id: self.parents.last().copied(),
            source_file,
            is_from_copybook,
            copy_line,
        });
        if overlay {
            self.overlay_depth += 1;
        }
        self.parents.push(&field.id);
        for child in &field.children {
            if !self.hide_fillers || !child.is_filler {
                self.visit(section, root, child);
            }
        }
        self.parents.pop();
        if overlay {
            self.overlay_depth -= 1;
        }
        // The existing export counts all visible descendants.
        self.dictionary.fields[index].child_count = self.dictionary.fields.len() - index - 1;
    }
}

#[cfg(test)]
pub fn write(
    program: &ProgramAsg,
    source: &str,
    hide_fillers: bool,
    format: crate::DictionaryFormat,
    include_xlsx: bool,
    dirs: &[std::path::PathBuf],
    out: impl Write + Send,
) -> std::io::Result<()> {
    write_with_jobs(
        program,
        source,
        hide_fillers,
        format,
        include_xlsx,
        dirs,
        &[],
        out,
    )
}

#[allow(clippy::too_many_arguments)]
pub fn write_with_jobs(
    program: &ProgramAsg,
    source: &str,
    hide_fillers: bool,
    format: crate::DictionaryFormat,
    include_xlsx: bool,
    dirs: &[std::path::PathBuf],
    jobs: &[crate::jcl::JclJob],
    out: impl Write + Send,
) -> std::io::Result<()> {
    use crate::DictionaryFormat::*;
    if matches!(format, RecordCsv | Copybook) {
        return records::write(program, hide_fillers, matches!(format, Copybook), jobs, out);
    }
    let mut resolved = references::resolve(program, false, include_xlsx || matches!(format, Xlsx));
    let mut warnings = std::mem::take(&mut resolved.warnings);
    let result = with_dictionary_and_jobs(
        program,
        hide_fillers,
        include_xlsx,
        &resolved,
        jobs,
        &mut warnings,
        |dict, ws_bytes, warnings| match format {
            RecordCsv | Copybook => unreachable!(),
            Xlsx => records::xlsx::write(out, program, &resolved, &dict.fields, jobs, warnings),
            Csv => export::csv(out, &dict.fields),
            Markdown => export::markdown(out, program, &dict.fields, ws_bytes),
            Json => Ok(serde_json::to_writer_pretty(out, dict)?),
            Html => crate::html::write(out, dict, program, source, ws_bytes, dirs),
        },
    );
    for warning in warnings {
        eprintln!("{}: {warning}", program.program_id);
    }
    result
}

pub fn with_dictionary_and_jobs(
    program: &ProgramAsg,
    hide_fillers: bool,
    include_xlsx: bool,
    resolved: &references::Resolved,
    jobs: &[crate::jcl::JclJob],
    warnings: &mut Vec<String>,
    render: impl FnOnce(&Dictionary<'_>, i64, &mut Vec<String>) -> std::io::Result<()>,
) -> std::io::Result<()> {
    let data = &resolved.data;
    let mut layout = Layout {
        dictionary: Dictionary {
            program_id: &program.program_id,
            fields: Vec::new(),
            xlsx_base64: None,
        },
        references: &resolved.by_field,
        hide_fillers,
        parents: vec![],
        overlay_depth: 0,
    };
    let sections: Vec<_> = data
        .file_section
        .iter()
        .map(|(name, _, _)| format!("FILE: {name}"))
        .collect();
    for (section, (_, _, roots)) in sections.iter().zip(&data.file_section) {
        layout.section(section, roots);
    }
    layout.section("WORKING-STORAGE", &data.working_storage);
    layout.section("LINKAGE", &data.linkage);
    layout.section("LOCAL-STORAGE", &data.local_storage);
    if include_xlsx {
        use base64::{engine::general_purpose::STANDARD, Engine};
        let mut bytes = Vec::new();
        records::xlsx::write(
            &mut bytes,
            program,
            resolved,
            &layout.dictionary.fields,
            jobs,
            warnings,
        )?;
        layout.dictionary.xlsx_base64 = Some(STANDARD.encode(bytes));
    }
    render(&layout.dictionary, data.working_storage_bytes, warnings)
}
