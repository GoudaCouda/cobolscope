// cobol-rs owns role resolution and statement traversal. This module projects
// storage overlaps and groups direct access by navigable routine.
use cobol_rs::asg::{
    data_extractor::{DataFieldIr as Field, ExtractedDataDivision},
    procedure::ProcedureDivisionAsg,
    procedure_extractor::{resolved_blocks, Operation, ResolvedStatement},
};
use serde::Serialize;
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

pub struct Resolved {
    pub data: ExtractedDataDivision,
    pub by_field: Index,
    pub warnings: Vec<String>,
    pub by_routine: ByRoutine,
    // Only retained for reporting that needs a second traversal of the same resolved statements.
    pub file_statements: Vec<ResolvedStatement>,
}

pub fn resolve(
    program: &cobol_rs::ProgramAsg,
    include_roles: bool,
    include_records: bool,
) -> Resolved {
    let primary = std::path::Path::new(&program.source_map.primary_source_file)
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or_default();
    let data = cobol_rs::asg::data_extractor::extract_data_division(&program.data, primary);
    let mut by_routine = ByRoutine::new();
    let mut warnings = Vec::new();
    let mut file_statements = Vec::new();
    let by_field = build(
        &program.procedure,
        &data,
        &mut warnings,
        include_roles.then_some(&mut by_routine),
        (include_records && !data.file_section.is_empty()).then_some(&mut file_statements),
    );
    Resolved {
        data,
        by_field,
        warnings,
        by_routine,
        file_statements,
    }
}

fn build(
    procedure: &ProcedureDivisionAsg,
    data: &ExtractedDataDivision,
    warnings: &mut Vec<String>,
    mut routines: Option<&mut ByRoutine>,
    mut statements: Option<&mut Vec<ResolvedStatement>>,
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
    for block in resolved_blocks(procedure, data) {
        let label = routine_label(
            block.name.as_deref().unwrap_or("(procedure entry)"),
            block.section.as_deref(),
        );
        let mut used = HashSet::new();
        let mut access = routines.as_deref_mut().map(|map| {
            map.entry((
                block.location.source_file.unwrap_or_default(),
                block.location.start_line,
                label.to_ascii_uppercase(),
            ))
            .or_default()
        });
        for statement in block.statements {
            let sources = &statement.source_field_ids;
            let targets = &statement.target_field_ids;
            if let Some(roles) = &mut access {
                roles.source_field_ids.extend(sources.iter().cloned());
                roles.target_field_ids.extend(targets.iter().cloned());
            }
            for id in sources.iter().chain(targets) {
                if let Some(field) = fields.get(id.as_str()) {
                    used.insert(field.id.as_str());
                } else {
                    warnings.push(format!(
                        "{label}:{}: {} refers to unknown field ID {id}",
                        statement.location.start_line, statement.verb
                    ));
                }
            }
            if let Operation::Sql { hosts } = &statement.operation {
                for host in hosts {
                    if let Some(id) = &host.field_id {
                        if let Some(roles) = &mut access {
                            roles.sql_host_ids.insert(id.clone());
                        }
                        sql_refs.push((id.clone(), label.clone()));
                    } else {
                        warnings.push(format!(
                            "{label}:{}: unresolved or ambiguous SQL host :{}",
                            statement.location.start_line, host.name
                        ));
                    }
                }
            }
            if !matches!(statement.operation, Operation::Call) {
                for src in sources.iter().filter_map(|id| fields.get(id.as_str())) {
                    for dst in targets.iter().filter_map(|id| fields.get(id.as_str())) {
                        project(src, dst, statement.corresponding, &mut used);
                    }
                }
            }
            if let Some(list) = &mut statements {
                if matches!(
                    statement.operation,
                    Operation::Read { .. }
                        | Operation::Write { .. }
                        | Operation::Move { .. }
                        | Operation::Open(_)
                        | Operation::Delete { .. }
                ) {
                    list.push(statement);
                }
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
