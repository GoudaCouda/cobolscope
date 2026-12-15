// The public procedure extractor resolves COBOL symbols, but currently exposes
// statements as JSON values. Keep that API detail out of dictionary formatting.
use cobol_rs::asg::{
    data_extractor::{DataFieldIr as Field, ExtractedDataDivision},
    procedure::ProcedureDivisionAsg,
    procedure_extractor::extract_procedure_division,
};
use serde_json::Value;
use std::collections::{HashMap, HashSet};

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

fn ids(value: &Value) -> impl Iterator<Item = &str> {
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
) {
    match node {
        Value::Array(items) => {
            for item in items {
                collect(item, fields, used, hosts);
            }
        }
        Value::Object(object) => {
            if node["type"] == "EXEC_SQL" {
                if let Some(text) = node["rawPayload"].as_str() {
                    hosts.extend(sql_hosts(text));
                }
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
                    collect(value, fields, used, hosts);
                }
            }
        }
        _ => {}
    }
}

pub fn build(procedure: &ProcedureDivisionAsg, data: &ExtractedDataDivision) -> Index {
    let resolved = extract_procedure_division(procedure, data);
    let mut fields = Fields::new();
    for (_, _, roots) in &data.file_section {
        register(&mut fields, roots);
    }
    for roots in [&data.working_storage, &data.linkage, &data.local_storage] {
        register(&mut fields, roots);
    }

    let mut index = Index::new();
    let mut sql_refs = Vec::new();
    for block in resolved.paragraphs.iter().chain(&resolved.sections) {
        let name = block["name"].as_str().unwrap_or_default().trim();
        let label = match block["sectionParent"].as_str().map(str::trim) {
            Some(section) if !section.is_empty() && !section.eq_ignore_ascii_case(name) => {
                format!("{section} > {name}")
            }
            _ => name.to_owned(),
        };
        let mut used = HashSet::new();
        let mut hosts = Vec::new();
        collect(&block["statements"], &fields, &mut used, &mut hosts);
        for host in hosts {
            let chain: Vec<_> = host.rsplit('.').collect();
            if let Some(symbol) = data.symbol_table.resolve(&chain) {
                sql_refs.push((symbol.field_id, label.clone()));
            }
        }
        for id in used {
            let labels = index.entry(id.to_owned()).or_default();
            if !labels.contains(&label) {
                labels.push(label.clone());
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
