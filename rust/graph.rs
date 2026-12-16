//! Keep syntactic transfers separate from executable paths through PERFORM ranges.
mod dot;
pub use dot::write_dot;
mod flow;
mod profile;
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
    pub analysis: flow::Analysis,
}

#[derive(Serialize)]
pub struct Node {
    pub id: String,
    pub name: String,
    pub label: String,
    pub section: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub source_file: Option<String>,
    pub start_line: usize,
    pub end_line: usize,
    pub is_entry: bool,
    pub is_declarative: bool,
    pub reachability: flow::Reachability,
    pub statement_count: usize,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub flow: Vec<flow::Instruction>,
    pub node_type: profile::Role,
    #[serde(skip_serializing_if = "std::collections::BTreeMap::is_empty")]
    pub io_summary: std::collections::BTreeMap<&'static str, usize>,
    #[serde(flatten)]
    pub access: crate::references::Access,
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
    file: Option<&'a str>,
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
            file: first.location.source_file.as_deref(),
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
                file: p.location.source_file.as_deref(),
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
                file: section.location.source_file.as_deref(),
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
                file: p.location.source_file.as_deref(),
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

struct Sites<'a> {
    profile: profile::Profile,
    source: String,
    count: usize,
    transfers: Vec<Transfer>,
    calls: Vec<Call>,
    rules: &'a crate::rules::EffectiveRules<'a>,
}

impl AsgVisitor for Sites<'_> {
    fn visit_statement(&mut self, stmt: &StatementAsg) {
        self.count += 1;
        self.profile.observe(stmt, self.rules);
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
                for target in goto_targets(stmt) {
                    add(Kind::GoTo, target);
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

fn goto_targets(stmt: &StatementAsg) -> impl Iterator<Item = &str> {
    let d = &stmt.details;
    d.target.as_deref().into_iter().chain(
        d.depending_on
            .as_deref()
            .into_iter()
            .flat_map(str::split_whitespace)
            .take_while(|s| !s.eq_ignore_ascii_case("DEPENDING"))
            .map(|target| target.trim_end_matches(',')),
    )
}

// Consecutive CICS blocks can share one ASG statement. Only inspect command
// positions so HANDLE ABEND and fields named RETURN do not terminate a path.
fn cics_commands(stmt: &StatementAsg) -> impl Iterator<Item = &str> {
    let mut words = stmt
        .details
        .raw_payload
        .as_deref()
        .unwrap_or_default()
        .split_whitespace();
    let mut start = true;
    std::iter::from_fn(move || {
        while let Some(word) = words.next() {
            if start
                && word.eq_ignore_ascii_case("EXEC")
                && words.next()?.eq_ignore_ascii_case("CICS")
            {
                start = false;
                return words.next();
            }
            start = word.eq_ignore_ascii_case("END-EXEC");
        }
        None
    })
}

fn literal_call_target(program: &str) -> Option<&str> {
    program
        .strip_prefix('\'')
        .and_then(|s| s.strip_suffix('\''))
        .or_else(|| program.strip_prefix('"').and_then(|s| s.strip_suffix('"')))
}

fn terminal(stmt: &StatementAsg, rules: &crate::rules::EffectiveRules<'_>) -> bool {
    let primitives = rules.primitives();
    let mut words = stmt.raw_text.split_whitespace().skip(1);
    match stmt.stmt_type.as_str() {
        "GOBACK" => primitives.goback,
        "STOP" => {
            primitives.stop_run && words.next().is_some_and(|w| w.eq_ignore_ascii_case("RUN"))
        }
        "EXIT" => {
            primitives.exit_program
                && words
                    .next()
                    .is_some_and(|w| w.eq_ignore_ascii_case("PROGRAM"))
        }
        "EXEC_CICS" => cics_commands(stmt).any(|w| {
            (primitives.exec_cics_return && w.eq_ignore_ascii_case("RETURN"))
                || (primitives.exec_cics_abend && w.eq_ignore_ascii_case("ABEND"))
        }),
        "CALL" => stmt
            .details
            .program
            .as_deref()
            .and_then(literal_call_target)
            .is_some_and(|m| rules.is_runtime_abend_module(m)),
        _ => false,
    }
}

fn falls_through(body: &[StatementAsg], rules: &crate::rules::EffectiveRules<'_>) -> bool {
    body.iter().all(|s| match s.stmt_type.as_str() {
        _ if terminal(s, rules) => false,
        "GO_TO" => s.details.depending_on.is_some(),
        "IF" => {
            falls_through(&s.details.then_statements, rules)
                || falls_through(&s.details.else_statements, rules)
        }
        "EVALUATE" => {
            falls_through(&s.details.when_other_statements, rules)
                || s.details
                    .when_branches
                    .iter()
                    .any(|branch| falls_through(&branch.statements, rules))
        }
        _ => true,
    })
}

struct Symbols {
    names: HashMap<String, Vec<usize>>,
    section_ends: HashMap<String, usize>,
}

impl Symbols {
    fn new(routines: &[Routine<'_>]) -> Self {
        let mut names = HashMap::<String, Vec<usize>>::new();
        let mut section_ends = HashMap::new();
        for (i, r) in routines.iter().enumerate() {
            for name in std::iter::once(r.name).chain(r.alias) {
                let indices = names.entry(name.to_ascii_uppercase()).or_default();
                if indices.last() != Some(&i) {
                    indices.push(i);
                }
            }
            if let Some(section) = r.section {
                section_ends.insert(section.to_ascii_uppercase(), i);
            }
        }
        Self {
            names,
            section_ends,
        }
    }

    fn resolve(&self, name: &str) -> Option<usize> {
        match self.names.get(&name.to_ascii_uppercase())?.as_slice() {
            [index] => Some(*index),
            _ => None,
        }
    }

    fn range(&self, name: &str, thru: Option<&str>) -> Option<(usize, usize)> {
        let start = self.resolve(name)?;
        let last = thru.unwrap_or(name);
        let target = self.resolve(last)?;
        let end = self
            .section_ends
            .get(&last.to_ascii_uppercase())
            .copied()
            .unwrap_or(target);
        (start <= end).then_some((start, end))
    }
}

#[cfg(test)]
pub fn build(program: &ProgramAsg) -> Graph {
    build_with_rules(program, None)
}

pub fn build_with_rules(program: &ProgramAsg, rules: Option<&crate::rules::Rules>) -> Graph {
    let resolved = crate::references::resolve(program, true, false);
    for warning in resolved.warnings {
        eprintln!("{}: {warning}", program.program_id);
    }
    with_access_and_rules(program, resolved.by_routine, rules)
}

pub fn with_access_and_rules(
    program: &ProgramAsg,
    mut access: crate::references::ByRoutine,
    rules: Option<&crate::rules::Rules>,
) -> Graph {
    let effective = crate::rules::EffectiveRules::for_program(rules, &program.program_id);
    let routines = routines(&program.procedure);
    let symbols = Symbols::new(&routines);
    let (analysis, charts) = flow::analyze(
        &routines,
        &symbols,
        &program.source_map.primary_source_file,
        &effective,
    );
    let mut nodes = Vec::new();
    let mut links = Vec::new();
    let mut unresolved = Vec::new();
    for (i, (r, flow)) in routines.iter().zip(charts).enumerate() {
        let mut sites = Sites {
            profile: profile::Profile::default(),
            source: format!("r{i}"),
            count: 0,
            transfers: Vec::new(),
            calls: Vec::new(),
            rules: &effective,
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
        let label = if symbols.resolve(&name).is_some() {
            name.clone()
        } else {
            format!("{} > {name}", r.section.unwrap_or_default())
        };
        let is_entry = i == 0 && !r.declarative;
        nodes.push(Node {
            id: sites.source.clone(),
            access: access
                .remove(&(
                    r.file.unwrap_or_default().to_owned(),
                    r.start,
                    crate::references::routine_label(&name, r.section).to_ascii_uppercase(),
                ))
                .unwrap_or_default(),
            name,
            label,
            section: r.section.map(str::to_owned),
            source_file: crate::source::copybook_name(
                &program.source_map.primary_source_file,
                r.file,
            ),
            start_line: r.start,
            end_line: r.end,
            is_entry,
            node_type: sites.profile.role(r, is_entry, sites.count, &effective),
            io_summary: sites.profile.operations,
            is_declarative: r.declarative,
            reachability: analysis.status(i, r.declarative),
            statement_count: sites.count,
            flow,

            calls: sites.calls,
            external_calls,
            successors: vec![],
            called_by: vec![],
        });
        for transfer in sites.transfers {
            match symbols.range(&transfer.operand, transfer.thru.as_deref()) {
                Some((j, _)) => links.push((i, j, transfer)),
                None => unresolved.push(transfer),
            }
        }
        if let Some(next) = routines.get(i + 1) {
            if !r.declarative
                && !next.declarative
                && !effective.is_terminal_routine(r.name)
                && falls_through(r.body, &effective)
            {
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
        analysis,
    }
}
