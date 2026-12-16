//! A performed range can return to any reachable call site that invoked it.
//! Record continuations per range and resume them only after its end is reached.
//! Recursive invocations reuse that summary, including cycles without a base case.
use super::{goto_targets, terminal, Routine, StatementAsg, Symbols};
use serde::Serialize;
use std::collections::{BTreeSet, HashMap, HashSet};

#[derive(Serialize, Debug, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Reachability {
    Reachable,
    Unreachable,
    Unknown,
}

#[derive(Serialize, Ord, PartialOrd, PartialEq, Eq)]
pub struct Return {
    pub caller: usize,
    pub call_line: usize,
    pub call_column: usize,
    pub end: usize,
    pub resume_line: Option<usize>,
}

#[derive(Serialize, Default)]
pub struct Analysis {
    pub returns: BTreeSet<Return>,
    pub fallthrough: BTreeSet<(usize, usize)>,
    pub uncertain_lines: BTreeSet<usize>,
    #[serde(skip)]
    reached: HashSet<usize>,
}

impl Analysis {
    pub fn status(&self, index: usize, declarative: bool) -> Reachability {
        if self.reached.contains(&index) {
            Reachability::Reachable
        } else if declarative || !self.uncertain_lines.is_empty() {
            Reachability::Unknown
        } else {
            Reachability::Unreachable
        }
    }
}

type Pc = usize;
type Range = (usize, usize);
// Local chart destinations are zero-based instruction indices. The index
// immediately past the last instruction means normal completion of the routine.
#[derive(Serialize)]
pub struct Instruction {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub source_file: Option<String>,
    pub line: usize,
    pub column: usize,
    pub verb: String,
    pub branches: Vec<Branch<Option<usize>>>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub uncertain: bool,
}

#[derive(Serialize)]
pub struct Branch<T = Pc> {
    pub to: T,
    #[serde(skip_serializing_if = "String::is_empty")]
    pub via: String,
}

impl Branch {
    fn new(to: Pc, via: impl Into<String>) -> Self {
        Self {
            to,
            via: via.into(),
        }
    }
}

enum Op {
    End,
    Next(Vec<Branch>),
    // A looping call returns to its test, but the source continuation
    // displayed in the caller is after the entire PERFORM statement.
    Perform {
        range: Range,
        resume: Pc,
        continuation: Pc,
    },
}
struct Step {
    source_file: Option<String>,
    verb: String,
    owner: usize,
    line: usize,
    column: usize,
    op: Op,
    uncertain: bool,
}

struct Flow<'a> {
    primary: &'a str,
    rules: &'a crate::rules::EffectiveRules<'a>,
    steps: Vec<Step>,
    entries: Vec<Pc>,
    roots: Vec<Pc>,
}

impl<'a> Flow<'a> {
    // Reserve a stable entry instruction for each routine before resolving jumps.
    fn compile(
        routines: &[Routine<'_>],
        symbols: &Symbols,
        primary: &'a str,
        rules: &'a crate::rules::EffectiveRules<'a>,
    ) -> Self {
        let mut flow = Self {
            primary,
            rules,
            steps: vec![],
            entries: vec![],
            roots: vec![],
        };
        for (i, r) in routines.iter().enumerate() {
            flow.entries.push(i);
            flow.steps.push(Step {
                source_file: None,
                verb: String::new(),
                owner: i,
                line: r.start,
                column: 0,
                op: Op::Next(vec![]),
                uncertain: false,
            });
            if i == 0 && !r.declarative {
                flow.roots.push(i);
            }
        }
        for (i, r) in routines.iter().enumerate() {
            let end = flow.steps.len();
            flow.steps.push(Step {
                source_file: None,
                verb: String::new(),
                owner: i,
                line: r.end,
                column: 0,
                op: Op::End,
                uncertain: false,
            });
            let first = flow.sequence(i, r.body, end, symbols);
            flow.steps[i].op = Op::Next(vec![Branch::new(first, "")]);
        }
        flow
    }

    fn sequence(
        &mut self,
        owner: usize,
        body: &[StatementAsg],
        mut next: Pc,
        symbols: &Symbols,
    ) -> Pc {
        for stmt in body.iter().rev() {
            let d = &stmt.details;
            let mut uncertain = stmt.stmt_type == "EXEC_CICS"
                && super::cics_commands(stmt)
                    .any(|w| w.eq_ignore_ascii_case("HANDLE") || w.eq_ignore_ascii_case("XCTL"));
            let op = match stmt.stmt_type.as_str() {
                _ if terminal(stmt, self.rules) => Op::Next(vec![]),
                "ENTRY" => {
                    self.roots.push(next);
                    Op::Next(vec![Branch::new(next, "")])
                }
                "GO_TO" => {
                    let mut branches = vec![];
                    for target in goto_targets(stmt) {
                        if let Some(index) = symbols.resolve(target) {
                            branches.push(Branch::new(self.entries[index], target));
                        } else {
                            uncertain = true;
                        }
                    }
                    if d.depending_on.is_some() {
                        branches.push(Branch::new(next, "out of range"));
                    }
                    uncertain |= branches.is_empty();
                    Op::Next(branches)
                }
                "PERFORM" => self.perform(owner, stmt, next, symbols).unwrap_or_else(|| {
                    uncertain = true;
                    Op::Next(vec![Branch::new(next, "if returns")])
                }),
                "IF" => Op::Next(vec![
                    Branch::new(
                        self.sequence(owner, &d.then_statements, next, symbols),
                        "true",
                    ),
                    Branch::new(
                        self.sequence(owner, &d.else_statements, next, symbols),
                        "false",
                    ),
                ]),
                "EVALUATE" => {
                    let mut branches = vec![Branch::new(
                        self.sequence(owner, &d.when_other_statements, next, symbols),
                        "otherwise",
                    )];
                    for arm in &d.when_branches {
                        branches.push(Branch::new(
                            self.sequence(owner, &arm.statements, next, symbols),
                            format!("when {}", arm.conditions.join(" / ")),
                        ));
                    }
                    Op::Next(branches)
                }
                _ => {
                    let mut branches = vec![Branch::new(next, "")];
                    for arm in &d.search_when_branches {
                        branches.push(Branch::new(
                            self.sequence(owner, &arm.statements, next, symbols),
                            format!("when {}", arm.condition.as_deref().unwrap_or("")),
                        ));
                    }
                    for (label, handler) in [
                        ("invalid key", &d.invalid_key_statements),
                        ("not invalid key", &d.not_invalid_key_statements),
                        ("on exception", &d.on_exception_statements),
                        ("not on exception", &d.not_on_exception_statements),
                        ("at end", &d.at_end_statements),
                        ("not at end", &d.not_at_end_statements),
                        ("on size error", &d.on_size_error_statements),
                        ("not on size error", &d.not_on_size_error_statements),
                        ("on overflow", &d.on_overflow_statements),
                        ("not on overflow", &d.not_on_overflow_statements),
                        ("aux nested", &d.aux_nested_statements),
                        ("nested", &d.nested_statements),
                    ] {
                        if !handler.is_empty() {
                            branches.push(Branch::new(
                                self.sequence(owner, handler, next, symbols),
                                label,
                            ));
                        }
                    }
                    let exit_program = stmt.stmt_type == "EXIT"
                        && stmt
                            .raw_text
                            .split_whitespace()
                            .nth(1)
                            .is_some_and(|w| w.eq_ignore_ascii_case("PROGRAM"));
                    uncertain |= stmt.stmt_type == "ALTER"
                        || (stmt.stmt_type == "EXIT"
                            && !exit_program
                            && stmt.raw_text.split_whitespace().count() > 1);
                    Op::Next(branches)
                }
            };
            next = self.emit(owner, stmt, &stmt.stmt_type, op, uncertain);
        }
        next
    }

    fn emit(
        &mut self,
        owner: usize,
        stmt: &StatementAsg,
        verb: &str,
        op: Op,
        uncertain: bool,
    ) -> Pc {
        let pc = self.steps.len();
        self.steps.push(Step {
            source_file: crate::source::copybook_name(
                self.primary,
                stmt.location.source_file.as_deref(),
            ),
            verb: verb.into(),
            owner,
            line: stmt.location.start_line,
            column: stmt.location.start_column,
            op,
            uncertain,
        });
        pc
    }

    // None means the range could not be resolved. A positive literal TIMES
    // must enter the body. Subsequent trips share a test without unrolling.
    fn perform(
        &mut self,
        owner: usize,
        stmt: &StatementAsg,
        next: Pc,
        symbols: &Symbols,
    ) -> Option<Op> {
        let d = &stmt.details;
        let times = d
            .times_expr
            .as_deref()
            .and_then(|s| s.split_whitespace().next()?.parse::<usize>().ok());
        if times == Some(0) {
            return Some(Op::Next(vec![Branch::new(next, "zero times")]));
        }
        let optional = d.perform_type.is_some() && times.is_none();
        let repeat = optional || times.is_some_and(|n| n > 1);
        let range = if d.is_inline {
            None
        } else {
            let range = symbols.range(d.target.as_deref()?, d.thru.as_deref())?;
            if !repeat {
                return Some(Op::Perform {
                    range,
                    resume: next,
                    continuation: next,
                });
            }
            Some(range)
        };
        let resume = if repeat {
            self.emit(owner, stmt, "REPEAT", Op::Next(vec![]), false)
        } else {
            next
        };
        let start = match range {
            Some(range) => self.emit(
                owner,
                stmt,
                "INVOKE RANGE",
                Op::Perform {
                    range,
                    resume,
                    continuation: next,
                },
                false,
            ),
            None => self.sequence(owner, &d.nested_statements, resume, symbols),
        };
        if repeat {
            self.steps[resume].op = Op::Next(vec![
                Branch::new(start, "repeat"),
                Branch::new(next, "done"),
            ]);
        }
        let mut paths = vec![Branch::new(start, "body")];
        if optional {
            paths.push(Branch::new(next, "skip"));
        }
        Some(Op::Next(paths))
    }

    fn solve(&self, routines: &[Routine<'_>]) -> Analysis {
        let mut analysis = Analysis::default();
        let mut seen = HashSet::new();
        let mut returned = HashSet::new();
        let mut waiting = HashMap::<Range, Vec<(Option<Range>, Pc)>>::new();
        let mut work: Vec<_> = self.roots.iter().map(|&pc| (None, pc)).collect();
        while let Some((context, pc)) = work.pop() {
            if !seen.insert((context, pc)) {
                continue;
            }
            let step = &self.steps[pc];
            let i = step.owner;
            analysis.reached.insert(i);
            if step.uncertain {
                analysis.uncertain_lines.insert(step.line);
            }
            match &step.op {
                Op::Next(branches) => {
                    for &Branch { to, .. } in branches {
                        if let Some((start, end)) = context {
                            if (start..=end).contains(&i)
                                && !(start..=end).contains(&self.steps[to].owner)
                            {
                                analysis.uncertain_lines.insert(step.line);
                            }
                        }
                        work.push((context, to));
                    }
                }
                Op::Perform {
                    range,
                    resume,
                    continuation,
                } => {
                    if returned.contains(range) {
                        let dest = &self.steps[*continuation];
                        analysis.returns.insert(Return {
                            caller: i,
                            call_line: step.line,
                            call_column: step.column,
                            end: range.1,
                            resume_line: (!matches!(dest.op, Op::End)).then_some(dest.line),
                        });
                        work.push((context, *resume));
                    } else {
                        waiting.entry(*range).or_default().push((context, pc));
                        work.push((Some(*range), self.entries[range.0]));
                    }
                }
                Op::End => {
                    if self.rules.is_terminal_routine(routines[i].name) {
                        continue;
                    }
                    if let Some(range) = context {
                        if i == range.1 {
                            if returned.insert(range) {
                                for caller in waiting.remove(&range).unwrap_or_default() {
                                    seen.remove(&caller);
                                    work.push(caller);
                                }
                            }
                            continue;
                        }
                    }
                    if routines.get(i + 1).is_some_and(|r| !r.declarative)
                        && !routines[i].declarative
                    {
                        analysis.fallthrough.insert((i, i + 1));
                        work.push((context, self.entries[i + 1]));
                    }
                }
            }
        }
        analysis
    }
}

pub(super) fn analyze(
    routines: &[Routine<'_>],
    symbols: &Symbols,
    primary: &str,
    rules: &crate::rules::EffectiveRules<'_>,
) -> (Analysis, Vec<Vec<Instruction>>) {
    let flow = Flow::compile(routines, symbols, primary, rules);
    let analysis = flow.solve(routines);
    // Compilation emits each routine contiguously, from its end towards its
    // entry. Reuse those same branches, discarding the solver's entry stubs.
    let mut charts: Vec<Vec<Instruction>> = (0..routines.len()).map(|_| Vec::new()).collect();
    for (pc, step) in flow
        .steps
        .into_iter()
        .enumerate()
        .skip(routines.len())
        .rev()
    {
        let chart = &mut charts[step.owner];
        let first = pc + chart.len();
        let branches = match step.op {
            Op::End => continue,
            Op::Next(paths) => paths,
            Op::Perform { resume, .. } => vec![Branch::new(resume, "if returns")],
        };
        // A jump to a routine entry leaves this chart, even for a self-jump.
        // Preserve its operand and use null instead of a local index.
        let branches = branches
            .into_iter()
            .map(|branch| Branch {
                to: (branch.to >= routines.len()).then(|| first - branch.to),
                via: branch.via,
            })
            .collect();
        chart.push(Instruction {
            line: step.line,
            column: step.column,
            source_file: step.source_file,
            verb: step.verb,
            branches,
            uncertain: step.uncertain,
        });
    }
    (analysis, charts)
}
