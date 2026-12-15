//! Structural procedure transfers. These are possible transitions, not a
//! reachability analysis: PERFORM returns depend on the active call stack.
use cobol_rs::{
    asg::{procedure::ProcedureDivisionAsg, statement_asg::StatementAsg, visitor::walk_statement},
    AsgVisitor, ProgramAsg,
};
use serde::Serialize;
use std::collections::HashMap;

#[derive(Serialize)]
pub struct Graph {
    pub program_id: String,
    pub nodes: Vec<Node>,
    pub edges: Vec<Edge>,
    pub unresolved: Vec<Transfer>,
}

#[derive(Serialize)]
pub struct Node {
    pub id: String,
    pub name: String,
    pub label: String,
    pub section: Option<String>,
    pub start_line: usize,
    pub end_line: usize,
    pub is_entry: bool,
    pub is_declarative: bool,
    pub statement_count: usize,
    pub calls: Vec<Call>,
    pub external_calls: Vec<String>,
    pub successors: Vec<String>,
    pub called_by: Vec<String>,
}

#[derive(Serialize)]
pub struct Call {
    pub line_number: usize,
    pub program: String,
    pub dynamic: bool,
}

#[derive(Serialize, Debug, PartialEq, Eq, Clone, Copy)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Kind {
    Perform,
    PerformThru,
    GoTo,
    Fallthrough,
}

#[derive(Serialize)]
pub struct Transfer {
    pub source: String,
    pub edge_type: Kind,
    pub line_number: usize,
    pub operand: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub thru: Option<String>,
}

#[derive(Serialize)]
pub struct Edge {
    #[serde(flatten)]
    pub transfer: Transfer,
    pub target: String,
}

struct Routine<'a> {
    name: &'a str,
    section: Option<&'a str>,
    start: usize,
    end: usize,
    body: &'a [StatementAsg],
    declarative: bool,
    alias: Option<&'a str>,
}

fn routines(proc: &ProcedureDivisionAsg) -> Vec<Routine<'_>> {
    let mut result = Vec::new();
    if let (Some(first), Some(last)) = (
        proc.top_level_statements.first(),
        proc.top_level_statements.last(),
    ) {
        result.push(Routine {
            name: "(procedure entry)",
            section: None,
            start: first.location.start_line,
            end: last.location.end_line,
            body: &proc.top_level_statements,
            declarative: false,
            alias: None,
        });
    }
    let mut sections: HashMap<&str, Vec<_>> = HashMap::new();
    for p in &proc.paragraphs {
        if let Some(section) = &p.section_parent {
            sections.entry(section).or_default().push(p);
        } else {
            result.push(Routine {
                name: &p.name,
                section: None,
                start: p.location.start_line,
                end: p.location.end_line,
                body: &p.statements,
                declarative: false,
                alias: None,
            });
        }
    }
    for section in &proc.sections {
        let children = sections.remove(section.name.as_str()).unwrap_or_default();
        let own_node = !section.statements.is_empty() || children.is_empty();
        if own_node {
            result.push(Routine {
                name: &section.name,
                section: Some(&section.name),
                start: section.location.start_line,
                end: section
                    .statements
                    .last()
                    .map_or(section.location.end_line, |s| s.location.end_line),
                body: &section.statements,
                declarative: section.is_declarative,
                alias: None,
            });
        }
        for (i, p) in children.into_iter().enumerate() {
            result.push(Routine {
                name: &p.name,
                section: Some(&section.name),
                start: p.location.start_line,
                end: p.location.end_line,
                body: &p.statements,
                declarative: section.is_declarative,
                alias: (!own_node && i == 0).then_some(section.name.as_str()),
            });
        }
    }
    result
}

#[derive(Default)]
struct Sites {
    source: String,
    count: usize,
    transfers: Vec<Transfer>,
    calls: Vec<Call>,
}

impl AsgVisitor for Sites {
    fn visit_statement(&mut self, stmt: &StatementAsg) {
        self.count += 1;
        let d = &stmt.details;
        let line_number = stmt.location.start_line;
        let mut add = |edge_type, target: &str| {
            self.transfers.push(Transfer {
                source: self.source.clone(),
                edge_type,
                line_number,
                operand: target.to_ascii_uppercase(),
                thru: d.thru.as_ref().map(|s| s.to_ascii_uppercase()),
            })
        };
        match stmt.stmt_type.as_str() {
            "PERFORM" if !d.is_inline => {
                if let Some(target) = &d.target {
                    add(
                        if d.thru.is_some() {
                            Kind::PerformThru
                        } else {
                            Kind::Perform
                        },
                        target,
                    );
                }
            }
            "GO_TO" => {
                if let Some(target) = &d.target {
                    add(Kind::GoTo, target);
                } else if let Some(dispatch) = &d.depending_on {
                    // cobol-rs supplies this operand as a single phrase.
                    for target in dispatch
                        .split_whitespace()
                        .take_while(|s| !s.eq_ignore_ascii_case("DEPENDING"))
                    {
                        add(Kind::GoTo, target.trim_end_matches(','));
                    }
                }
            }
            "CALL" => {
                if let Some(program) = &d.program {
                    let literal = program
                        .strip_prefix('\'')
                        .and_then(|s| s.strip_suffix('\''))
                        .or_else(|| program.strip_prefix('"').and_then(|s| s.strip_suffix('"')));
                    self.calls.push(Call {
                        line_number,
                        program: literal.unwrap_or(program).to_owned(),
                        dynamic: literal.is_none(),
                    });
                }
            }
            _ => {}
        }
    }
}

fn falls_through(body: &[StatementAsg]) -> bool {
    body.iter().all(|s| match s.stmt_type.as_str() {
        "GOBACK" => false,
        "STOP" => !s
            .raw_text
            .split_whitespace()
            .nth(1)
            .is_some_and(|v| v.eq_ignore_ascii_case("RUN")),
        "GO_TO" => s.details.depending_on.is_some(),
        "IF" => {
            falls_through(&s.details.then_statements) || falls_through(&s.details.else_statements)
        }
        "EVALUATE" => {
            falls_through(&s.details.when_other_statements)
                || s.details
                    .when_branches
                    .iter()
                    .any(|branch| falls_through(&branch.statements))
        }
        _ => true,
    })
}

pub fn build(program: &ProgramAsg) -> Graph {
    let routines = routines(&program.procedure);
    let mut names = HashMap::<String, Vec<usize>>::new();
    for (i, r) in routines.iter().enumerate() {
        for name in std::iter::once(r.name).chain(r.alias) {
            let indices = names.entry(name.to_ascii_uppercase()).or_default();
            if indices.last() != Some(&i) {
                indices.push(i);
            }
        }
    }
    let resolve = |name: &str| match names.get(name)?.as_slice() {
        [index] => Some(*index),
        _ => None,
    };
    let mut nodes = Vec::new();
    let mut links = Vec::new();
    let mut unresolved = Vec::new();
    for (i, r) in routines.iter().enumerate() {
        let mut sites = Sites {
            source: format!("r{i}"),
            ..Default::default()
        };
        for statement in r.body {
            walk_statement(statement, &mut sites);
        }
        let mut external_calls = Vec::new();
        for call in &sites.calls {
            if !call.dynamic && !external_calls.contains(&call.program) {
                external_calls.push(call.program.clone());
            }
        }
        let name = r.name.to_ascii_uppercase();
        let label = if resolve(&name).is_some() {
            name.clone()
        } else {
            format!("{} > {name}", r.section.unwrap_or_default())
        };
        nodes.push(Node {
            id: sites.source.clone(),
            name,
            label,
            section: r.section.map(str::to_owned),
            start_line: r.start,
            end_line: r.end,
            is_entry: i == 0 && !r.declarative,
            is_declarative: r.declarative,
            statement_count: sites.count,
            calls: sites.calls,
            external_calls,
            successors: vec![],
            called_by: vec![],
        });
        for transfer in sites.transfers {
            let target = resolve(&transfer.operand);
            let end = transfer.thru.as_deref().map_or(target, &resolve);
            match (target, end) {
                (Some(j), Some(k)) if j <= k => links.push((i, j, transfer)),
                _ => unresolved.push(transfer),
            }
        }
        if let Some(next) = routines.get(i + 1) {
            if !r.declarative && !next.declarative && falls_through(r.body) {
                links.push((
                    i,
                    i + 1,
                    Transfer {
                        source: sites.source,
                        edge_type: Kind::Fallthrough,
                        line_number: r.end,
                        operand: next.name.to_owned(),
                        thru: None,
                    },
                ));
            }
        }
    }
    let mut edges = Vec::new();
    for (from, to, transfer) in links {
        let (source, target) = (nodes[from].label.clone(), nodes[to].label.clone());
        if !nodes[from].successors.contains(&target) {
            nodes[from].successors.push(target);
        }
        if !nodes[to].called_by.contains(&source) {
            nodes[to].called_by.push(source);
        }
        edges.push(Edge {
            transfer,
            target: nodes[to].id.clone(),
        });
    }
    Graph {
        program_id: program.program_id.clone(),
        nodes,
        edges,
        unresolved,
    }
}
