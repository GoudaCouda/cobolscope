mod export;
mod records;
use crate::references;
use cobol_rs::{asg::data_extractor::DataFieldIr as Field, ProgramAsg};
use serde::Serialize;
use std::{collections::HashMap, io::Write, path::Path};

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
    initial_value: &'a str,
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
    redefines_ancestors: Vec<&'a str>,
    has_children: bool,
    tree_guides: Vec<&'static str>,
    is_05_break: bool,
    child_count: usize,
    group_ancestors: Vec<&'a str>,
    occurs_str: String,
    value: &'a str,
    source_file: &'a str,
    is_from_copybook: bool,
    copy_line: usize,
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

// Display hint only. Resolution and source locations belong to cobol-rs.
fn copy_lines(source: &str) -> HashMap<String, usize> {
    let mut lines = HashMap::new();
    for (i, line) in source.lines().enumerate() {
        if matches!(line.as_bytes().get(6), Some(b'*' | b'/'))
            || line.trim_start().starts_with("*>")
        {
            continue;
        }
        let mut words = line.split_ascii_whitespace();
        if words.any(|w| w.eq_ignore_ascii_case("COPY")) {
            if let Some(name) = words.next() {
                let stem = name
                    .trim_start_matches(['\'', '"'])
                    .split(['.', '\'', '"'])
                    .next()
                    .unwrap_or_default();
                lines.entry(stem.to_ascii_uppercase()).or_insert(i + 1);
            }
        }
    }
    lines
}

struct Layout<'a> {
    dictionary: Dictionary<'a>,
    references: &'a references::Index,
    primary: &'a str,
    copies: HashMap<String, usize>,
    hide_fillers: bool,
    parents: Vec<&'a str>,
    overlays: Vec<&'a str>,
    guides: Vec<&'static str>,
    seen_05: bool,
}

impl<'a> Layout<'a> {
    fn section(&mut self, section: &'a str, roots: &'a [Field]) {
        for root in roots {
            if self.hide_fillers && root.is_filler {
                continue;
            }
            self.seen_05 = false;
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
        let stem = path
            .file_stem()
            .and_then(|s| s.to_str())
            .unwrap_or_default();
        let is_from_copybook = !source_file.is_empty() && source_file != self.primary;
        let copy_line = if is_from_copybook {
            self.copies
                .get(&stem.to_ascii_uppercase())
                .copied()
                .unwrap_or_default()
        } else {
            0
        };
        let is_05 = field.level == 5 && !self.parents.is_empty();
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
            occurs_str: occurs.clone(),
            occurs,
            redefines,
            initial_value: value,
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
            in_redefines: overlay || !self.overlays.is_empty(),
            is_redefines_root: overlay,
            redefines_depth: self.overlays.len() + usize::from(overlay),
            redefines_ancestors: self.overlays.clone(),
            has_children: !field.children.is_empty(),
            tree_guides: self.guides.clone(),
            is_05_break: is_05 && self.seen_05,
            child_count: 0,
            group_ancestors: self.parents.clone(),
            source_file,
            is_from_copybook,
            copy_line,
        });
        self.seen_05 |= is_05;
        if overlay {
            self.overlays.push(&field.id);
        }
        self.parents.push(&field.id);
        let hide = self.hide_fillers;
        let mut children = field
            .children
            .iter()
            .filter(|c| !hide || !c.is_filler)
            .peekable();
        if let Some(last) = self.guides.last_mut() {
            *last = if *last == "tee" { "line" } else { "" };
        }
        while let Some(child) = children.next() {
            self.guides.push(if children.peek().is_some() {
                "tee"
            } else {
                "elbow"
            });
            self.visit(section, root, child);
            self.guides.pop();
        }
        self.parents.pop();
        if overlay {
            self.overlays.pop();
        }
        // The existing export counts all visible descendants.
        self.dictionary.fields[index].child_count = self.dictionary.fields.len() - index - 1;
    }
}

pub fn write(
    program: &ProgramAsg,
    source: &str,
    hide_fillers: bool,
    format: crate::DictionaryFormat,
    include_xlsx: bool,
    dirs: &[std::path::PathBuf],
    out: impl Write + Send,
) -> std::io::Result<()> {
    use crate::DictionaryFormat::*;
    if matches!(format, RecordCsv | Copybook) {
        return records::write(program, hide_fillers, matches!(format, Copybook), out);
    }
    let resolved = references::resolve(program, false, include_xlsx || matches!(format, Xlsx));
    with_dictionary(
        program,
        source,
        hide_fillers,
        include_xlsx,
        &resolved,
        |dict, ws_bytes| match format {
            RecordCsv | Copybook => unreachable!(),
            Xlsx => records::xlsx::write(out, program, &resolved, &dict.fields),
            Csv => export::csv(out, &dict.fields),
            Markdown => export::markdown(out, program, &dict.fields, ws_bytes),
            Json => Ok(serde_json::to_writer_pretty(out, dict)?),
            Html => crate::html::write(out, dict, program, source, ws_bytes, dirs),
        },
    )
}

pub fn with_dictionary(
    program: &ProgramAsg,
    source: &str,
    hide_fillers: bool,
    include_xlsx: bool,
    resolved: &references::Resolved<'_>,
    render: impl FnOnce(&Dictionary<'_>, i64) -> std::io::Result<()>,
) -> std::io::Result<()> {
    let data = &resolved.data;
    let mut layout = Layout {
        dictionary: Dictionary {
            program_id: &program.program_id,
            fields: Vec::new(),
            xlsx_base64: None,
        },
        primary: resolved.primary,
        copies: copy_lines(source),
        references: &resolved.by_field,
        hide_fillers,
        parents: vec![],
        overlays: vec![],
        guides: vec![],
        seen_05: false,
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
        records::xlsx::write(&mut bytes, program, resolved, &layout.dictionary.fields)?;
        layout.dictionary.xlsx_base64 = Some(STANDARD.encode(bytes));
    }
    render(&layout.dictionary, data.working_storage_bytes)
}
