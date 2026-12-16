// The public procedure extractor resolves COBOL symbols, but currently exposes
// statements as JSON values. Keep that API detail out of dictionary formatting.
use cobol_rs::asg::{
    data_extractor::{DataFieldIr as Field, ExtractedDataDivision},
    procedure::{ParagraphAsg, ProcedureDivisionAsg},
    procedure_extractor::extract_procedure_division,
};
use serde::Serialize;
use serde_json::Value;
use std::collections::{BTreeSet, HashMap, HashSet};

#[derive(Default, Serialize)]
pub struct Access {
    pub source_field_ids: BTreeSet<String>,
    pub target_field_ids: BTreeSet<String>,
    #[serde(skip_serializing_if = "BTreeSet::is_empty")]
    pub sql_host_ids: BTreeSet<String>,
}

pub type ByRoutine = HashMap<(String, usize, String), Access>;

pub fn routine_label(name: &str, section: Option<&str>) -> String {
    match section.map(str::trim) {
        Some(s) if !s.is_empty() && !s.eq_ignore_ascii_case(name) => format!("{s} > {name}"),
        _ => name.to_owned(),
    }
}
pub type Index = HashMap<String, Vec<String>>;
type Fields<'a> = HashMap<&'a str, &'a Field>;

fn register<'a>(fields: &mut Fields<'a>, roots: &'a [Field]) {
    for field in roots {
        fields.insert(&field.id, field);
        register(fields, &field.children);
    }
}

fn leaves<'a>(field: &'a Field, result: &mut Vec<&'a Field>) {
    if field.level == 66 || field.renames_from.is_some() {
        return;
    }
    if field.children.is_empty() {
        result.push(field);
    }
    for child in &field.children {
        leaves(child, result);
    }
}

fn project<'a>(from: &'a Field, to: &'a Field, corresponding: bool, used: &mut HashSet<&'a str>) {
    if from.children.is_empty() && to.children.is_empty() {
        return;
    }
    let (mut sources, mut targets) = (vec![], vec![]);
    leaves(from, &mut sources);
    leaves(to, &mut targets);
    for source in sources {
        let start = source.byte_offset - from.byte_offset;
        for target in &targets {
            let offset = target.byte_offset - to.byte_offset;
            let matched = if corresponding {
                source.name.eq_ignore_ascii_case(&target.name)
            } else {
                start.max(offset) < (start + source.byte_length).min(offset + target.byte_length)
            };
            if matched {
                used.insert(&source.id);
                used.insert(&target.id);
            }
        }
    }
}

pub(crate) fn ids(value: &Value) -> impl Iterator<Item = &str> {
    value
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
}

// Only identify host references in the parser's SQL payload. Do not infer
// table bindings or read/write direction from the presence of a host name.
fn sql_hosts(mut text: &str) -> Vec<&str> {
    let mut names = Vec::new();
    while let Some(ch) = text.chars().next() {
        text = &text[ch.len_utf8()..];
        match ch {
            '\'' | '"' => text = text.split_once(ch).map_or("", |(_, tail)| tail),
            '-' if text.starts_with('-') => {
                text = text.split_once('\n').map_or("", |(_, tail)| tail)
            }
            '/' if text.starts_with('*') => {
                text = text.split_once("*/").map_or("", |(_, tail)| tail)
            }
            ':' => {
                let end = text
                    .find(|c: char| !c.is_ascii_alphanumeric() && !"-_#@$.".contains(c))
                    .unwrap_or(text.len());
                if end != 0 {
                    names.push(&text[..end]);
                    text = &text[end..];
                }
            }
            _ => {}
        }
    }
    names
}

fn collect<'a>(
    node: &'a Value,
    fields: &Fields<'a>,
    used: &mut HashSet<&'a str>,
    hosts: &mut Vec<&'a str>,
    mut access: Option<&mut Access>,
) {
    match node {
        Value::Array(items) => {
            for item in items {
                collect(item, fields, used, hosts, access.as_deref_mut());
            }
        }
        Value::Object(object) => {
            if node["type"] == "EXEC_SQL" {
                if let Some(text) = node["rawPayload"].as_str() {
                    hosts.extend(sql_hosts(text));
                }
            }
            if let Some(roles) = &mut access {
                roles
                    .source_field_ids
                    .extend(ids(&node["sourceFieldIds"]).map(str::to_owned));
                roles
                    .target_field_ids
                    .extend(ids(&node["targetFieldIds"]).map(str::to_owned));
            }
            used.extend(ids(&node["sourceFieldIds"]));
            used.extend(ids(&node["targetFieldIds"]));
            if node["type"] != "CALL" {
                for source in ids(&node["sourceFieldIds"]).filter_map(|id| fields.get(id)) {
                    for target in ids(&node["targetFieldIds"]).filter_map(|id| fields.get(id)) {
                        project(source, target, node["isCorresponding"] == true, used);
                    }
                }
            }
            for value in object.values() {
                if value.is_array() || value.is_object() {
                    collect(value, fields, used, hosts, access.as_deref_mut());
                }
            }
        }
        _ => {}
    }
}

pub struct Resolved<'a> {
    pub primary: &'a str,
    pub data: ExtractedDataDivision,
    pub by_field: Index,
    pub by_routine: ByRoutine,
    // Only retained for reporting that needs a second traversal of the same resolved statements.
    pub file_statements: Vec<Value>,
}

pub fn resolve(
    program: &cobol_rs::ProgramAsg,
    include_roles: bool,
    include_records: bool,
) -> Resolved<'_> {
    let primary = std::path::Path::new(&program.source_map.primary_source_file)
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or_default();
    let data = cobol_rs::asg::data_extractor::extract_data_division(&program.data, primary);
    let mut by_routine = ByRoutine::new();
    let mut file_statements = Vec::new();
    let by_field = build(
        &program.procedure,
        &data,
        include_roles.then_some(&mut by_routine),
        (include_records && !data.file_section.is_empty()).then_some(&mut file_statements),
    );
    Resolved {
        primary,
        data,
        by_field,
        by_routine,
        file_statements,
    }
}

pub(crate) fn blocks(
    procedure: &ProcedureDivisionAsg,
    data: &ExtractedDataDivision,
) -> impl Iterator<Item = Value> {
    let resolved = extract_procedure_division(procedure, data);
    // The public extractor only emits named blocks. Give the entry statements
    // their own paragraph without changing the program or cloning its other routines.
    let entry = procedure.top_level_statements.first().map(|stmt| {
        let wrapper = ProcedureDivisionAsg {
            paragraphs: vec![ParagraphAsg {
                name: "(procedure entry)".into(),
                location: stmt.location.clone(),
                section_parent: None,
                statements: procedure.top_level_statements.clone(),
            }],
            ..Default::default()
        };
        extract_procedure_division(&wrapper, data)
    });
    resolved
        .paragraphs
        .into_iter()
        .chain(resolved.sections)
        .chain(entry.into_iter().flat_map(|e| e.paragraphs))
}

fn build(
    procedure: &ProcedureDivisionAsg,
    data: &ExtractedDataDivision,
    mut routines: Option<&mut ByRoutine>,
    mut statements: Option<&mut Vec<Value>>,
) -> Index {
    let mut fields = Fields::new();
    for (_, _, roots) in &data.file_section {
        register(&mut fields, roots);
    }
    for roots in [&data.working_storage, &data.linkage, &data.local_storage] {
        register(&mut fields, roots);
    }

    let mut index = Index::new();
    let mut sql_refs = Vec::new();
    for mut block in blocks(procedure, data) {
        let name = block["name"].as_str().unwrap_or_default().trim();
        let label = routine_label(name, block["sectionParent"].as_str());
        let mut used = HashSet::new();
        let mut hosts = Vec::new();
        let line = block["location"]["startLine"].as_u64().unwrap_or_default() as usize;
        let mut access = routines.as_deref_mut().map(|map| {
            map.entry((
                block["location"]["sourceFile"]
                    .as_str()
                    .unwrap_or_default()
                    .to_owned(),
                line,
                label.to_ascii_uppercase(),
            ))
            .or_default()
        });
        collect(
            &block["statements"],
            &fields,
            &mut used,
            &mut hosts,
            access.as_deref_mut(),
        );
        for host in hosts {
            let chain: Vec<_> = host.rsplit('.').collect();
            if let Some(symbol) = data.symbol_table.resolve(&chain) {
                if let Some(roles) = &mut access {
                    roles.sql_host_ids.insert(symbol.field_id.clone());
                }
                sql_refs.push((symbol.field_id, label.clone()));
            }
        }
        for id in used {
            let labels = index.entry(id.to_owned()).or_default();
            if !labels.contains(&label) {
                labels.push(label.clone());
            }
        }
        if let Some(list) = &mut statements {
            if let Some(body) = block.get_mut("statements") {
                list.push(body.take());
            }
        }
    }
    // Preserve direct COBOL use order before adding subsystem uses.
    for (id, label) in sql_refs {
        let labels = index.entry(id).or_default();
        if !labels.contains(&label) {
            labels.push(label);
        }
    }
    index
}
