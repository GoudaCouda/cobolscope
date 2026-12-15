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
enum Op {
    End,
    Next(Vec<Pc>),
    Perform(Range, Pc),
}
struct Step {
    owner: usize,
    line: usize,
    column: usize,
    op: Op,
    uncertain: bool,
}

struct Flow {
    steps: Vec<Step>,
    entries: Vec<Pc>,
    roots: Vec<Pc>,
}

impl Flow {
    // Reserve a stable entry instruction for each routine before resolving jumps.
    fn compile(routines: &[Routine<'_>], symbols: &Symbols) -> Self {
        let mut flow = Self {
            steps: vec![],
            entries: vec![],
            roots: vec![],
        };
        for (i, r) in routines.iter().enumerate() {
            flow.entries.push(i);
            flow.steps.push(Step {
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
                owner: i,
                line: r.end,
                column: 0,
                op: Op::End,
                uncertain: false,
            });
            let first = flow.sequence(i, r.body, end, symbols);
            flow.steps[i].op = Op::Next(vec![first]);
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
                _ if terminal(stmt) => Op::Next(vec![]),
                "ENTRY" => {
                    self.roots.push(next);
                    Op::Next(vec![next])
                }
                "GO_TO" => {
                    let mut branches = vec![];
                    for target in goto_targets(stmt) {
                        if let Some(index) = symbols.resolve(target) {
                            branches.push(self.entries[index]);
                        } else {
                            uncertain = true;
                        }
                    }
                    if d.depending_on.is_some() {
                        branches.push(next);
                    }
                    uncertain |= branches.is_empty();
                    Op::Next(branches)
                }
                "PERFORM" => {
                    let times = d
                        .times_expr
                        .as_deref()
                        .and_then(|s| s.split_whitespace().next()?.parse::<usize>().ok());
                    let optional = d.perform_type.is_some() && times.is_none();
                    let start = if times == Some(0) {
                        next
                    } else if d.is_inline {
                        self.sequence(owner, &d.nested_statements, next, symbols)
                    } else if let Some(range) = d
                        .target
                        .as_deref()
                        .and_then(|name| symbols.range(name, d.thru.as_deref()))
                    {
                        let pc = self.steps.len();
                        self.steps.push(Step {
                            owner,
                            line: stmt.location.start_line,
                            column: stmt.location.start_column,
                            op: Op::Perform(range, next),
                            uncertain: false,
                        });
                        pc
                    } else {
                        uncertain = true;
                        next
                    };
                    if optional {
                        Op::Next(vec![start, next])
                    } else {
                        Op::Next(vec![start])
                    }
                }
                "IF" => Op::Next(vec![
                    self.sequence(owner, &d.then_statements, next, symbols),
                    self.sequence(owner, &d.else_statements, next, symbols),
                ]),
                "EVALUATE" => {
                    let mut branches =
                        vec![self.sequence(owner, &d.when_other_statements, next, symbols)];
                    for arm in &d.when_branches {
                        branches.push(self.sequence(owner, &arm.statements, next, symbols));
                    }
                    Op::Next(branches)
                }
                _ => {
                    let mut branches = vec![next];
                    for arm in &d.search_when_branches {
                        branches.push(self.sequence(owner, &arm.statements, next, symbols));
                    }
                    for handler in [
                        &d.invalid_key_statements,
                        &d.not_invalid_key_statements,
                        &d.on_exception_statements,
                        &d.not_on_exception_statements,
                        &d.at_end_statements,
                        &d.not_at_end_statements,
                        &d.on_size_error_statements,
                        &d.not_on_size_error_statements,
                        &d.on_overflow_statements,
                        &d.not_on_overflow_statements,
                        &d.aux_nested_statements,
                        &d.nested_statements,
                    ] {
                        if !handler.is_empty() {
                            branches.push(self.sequence(owner, handler, next, symbols));
                        }
                    }
                    uncertain |= stmt.stmt_type == "ALTER"
                        || (stmt.stmt_type == "EXIT"
                            && stmt.raw_text.split_whitespace().count() > 1);
                    Op::Next(branches)
                }
            };
            next = self.steps.len();
            self.steps.push(Step {
                owner,
                line: stmt.location.start_line,
                column: stmt.location.start_column,
                op,
                uncertain,
            });
        }
        next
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
                    for &to in branches {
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
                Op::Perform(range, resume) => {
                    if returned.contains(range) {
                        let dest = &self.steps[*resume];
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

pub(super) fn analyze(routines: &[Routine<'_>], symbols: &Symbols) -> Analysis {
    Flow::compile(routines, symbols).solve(routines)
}
