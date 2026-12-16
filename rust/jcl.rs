use regex::Regex;
use serde::Serialize;
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet, HashMap, HashSet},
    fs, io,
    path::{Path, PathBuf},
    sync::LazyLock,
};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum DatasetIoType {
    Input,
    Output,
    Inout,
    Scratch,
    Delete,
    Temporary,
    Inline,
    Sysout,
    Dummy,
}

#[derive(Debug, Clone, Serialize)]
pub struct JclDdStatement {
    pub dd_name: String,
    pub dsn: Option<String>,
    pub base_dsn: Option<String>,
    pub gdg_generation: Option<String>,
    pub disp: Vec<String>,
    pub io_type: DatasetIoType,
    pub is_temporary: bool,
    pub unit: Option<String>,
    pub space: Option<String>,
    pub sysout: Option<String>,
    pub sysin_data: Option<String>,
    pub is_concatenation: bool,
}

impl JclDdStatement {
    /// Resolves true dataflow direction (INPUT, OUTPUT, INOUT) even when
    /// `io_type` is marked as TEMPORARY or DELETE.
    pub fn effective_direction(&self) -> DatasetIoType {
        let status = self.disp.first().map(|s| s.trim()).unwrap_or("");
        if self.is_temporary || self.io_type == DatasetIoType::Temporary {
            return match status {
                "OLD" | "SHR" => DatasetIoType::Input,
                "MOD" => DatasetIoType::Inout,
                "NEW" | "" => DatasetIoType::Output,
                _ => DatasetIoType::Input,
            };
        }
        self.io_type
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct JclStep {
    pub name: String,
    pub step_type: String,
    pub target: String,
    pub proc_name: Option<String>,
    pub actual_program: Option<String>,
    pub db2_plan: Option<String>,
    pub parm: Option<String>,
    pub cond: Option<String>,
    pub steplib: Vec<String>,
    pub comments: Vec<String>,
    pub dd_statements: Vec<JclDdStatement>,
}

impl JclStep {
    pub fn dd(&self, name: &str) -> Option<&JclDdStatement> {
        let target = name.trim();
        self.dd_statements
            .iter()
            .find(|dd| dd.dd_name.trim().eq_ignore_ascii_case(target))
    }

    pub fn effective_program(&self) -> Option<&str> {
        if let Some(actual) = self.actual_program.as_deref() {
            if !actual.is_empty() {
                return Some(actual);
            }
        }
        if self.step_type == "PGM" && !self.target.is_empty() {
            Some(&self.target)
        } else {
            None
        }
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct JclJob {
    pub job_name: String,
    pub job_card: BTreeMap<String, String>,
    pub joblib: Vec<String>,
    pub comments: Vec<String>,
    pub steps: Vec<JclStep>,
    pub source_file: String,
}

impl JclJob {
    pub fn programs_executed(&self) -> Vec<String> {
        let mut seen = BTreeSet::new();
        for step in &self.steps {
            if let Some(pgm) = step.effective_program() {
                seen.insert(pgm.to_ascii_uppercase());
            }
        }
        seen.into_iter().collect()
    }

    /// Cytoscape graph elements matching `JclPipelineView.ts` and `jcl_graph.py`.
    pub fn cytoscape_elements(&self) -> Vec<Value> {
        let mut producers: HashMap<String, usize> = HashMap::new();
        let mut consumers: HashMap<String, usize> = HashMap::new();
        for step in &self.steps {
            for dd in &step.dd_statements {
                let Some(dsn) = dd.dsn.as_deref() else {
                    continue;
                };
                if dsn.eq_ignore_ascii_case("NULLFILE") || dd.io_type == DatasetIoType::Scratch {
                    continue;
                }
                let clean = dsn.trim().to_ascii_uppercase();
                match dd.effective_direction() {
                    DatasetIoType::Output | DatasetIoType::Inout => {
                        *producers.entry(clean).or_default() += 1;
                    }
                    DatasetIoType::Input => {
                        *consumers.entry(clean).or_default() += 1;
                    }
                    _ => {}
                }
            }
        }
        let handoffs: HashSet<String> = producers
            .keys()
            .filter(|dsn| consumers.contains_key(*dsn))
            .cloned()
            .collect();

        let mut elements = Vec::new();
        let mut seen_ids: HashSet<String> = HashSet::new();
        let mut prev_step_id: Option<String> = None;
        let mut rendered_dsns: HashMap<String, String> = HashMap::new();

        for (idx, step) in self.steps.iter().enumerate() {
            let step_id = unique_cytoscape_id(
                &mut seen_ids,
                format!("step_{}_{}", self.job_name, step.name),
            );
            let mut label_lines = vec![step.name.clone()];
            if let Some(actual) = step.actual_program.as_deref() {
                label_lines.push(format!(
                    "{}: {} \u{2192} {actual}",
                    step.step_type, step.target
                ));
            } else {
                label_lines.push(format!("{}: {}", step.step_type, step.target));
            }
            if let Some(cond) = step.cond.as_deref() {
                label_lines.push(format!("COND={cond}"));
            }
            let effective_target = step
                .effective_program()
                .map(str::to_owned)
                .unwrap_or_else(|| step.target.clone());
            let step_class = if step.step_type == "PGM" {
                "jcl-step-node jcl-step-pgm"
            } else {
                "jcl-step-node jcl-step-proc"
            };
            elements.push(json!({
                "data": {
                    "id": step_id,
                    "label": label_lines.join("\n"),
                    "step_name": step.name,
                    "step_type": step.step_type,
                    "target": effective_target,
                    "actual_program": step.actual_program.as_deref().unwrap_or(""),
                    "db2_plan": step.db2_plan.as_deref().unwrap_or(""),
                    "parm": step.parm.as_deref().unwrap_or(""),
                    "cond": step.cond.as_deref().unwrap_or(""),
                    "step_order": idx + 1,
                    "type": "step",
                    "node_type": "step",
                },
                "classes": step_class,
            }));

            if let Some(prev) = &prev_step_id {
                let edge_label = step
                    .cond
                    .as_deref()
                    .map(|c| format!("COND: {c}"))
                    .unwrap_or_default();
                let flow_id =
                    unique_cytoscape_id(&mut seen_ids, format!("flow_{prev}_to_{step_id}"));
                elements.push(json!({
                    "data": {
                        "id": flow_id,
                        "source": prev,
                        "target": step_id,
                        "label": edge_label,
                        "cond": step.cond.as_deref().unwrap_or(""),
                        "type": "step_flow",
                        "is_step_flow": true,
                    },
                    "classes": "jcl-step-flow",
                }));
            }
            prev_step_id = Some(step_id.clone());

            for dd in &step.dd_statements {
                let Some(dsn) = dd.dsn.as_deref() else {
                    continue;
                };
                if dsn.eq_ignore_ascii_case("NULLFILE") || dd.io_type == DatasetIoType::Scratch {
                    continue;
                }
                let clean = dsn.trim().to_ascii_uppercase();
                if !handoffs.contains(&clean) {
                    continue;
                }
                let is_temp = clean.starts_with("&&") || dd.is_temporary;
                let dsn_id = if let Some(existing) = rendered_dsns.get(&clean) {
                    existing.clone()
                } else {
                    let dsn_id = unique_cytoscape_id(
                        &mut seen_ids,
                        format!("dsn_{}", clean.replace(['.', '&'], "_")),
                    );
                    rendered_dsns.insert(clean.clone(), dsn_id.clone());
                    let mut dsn_label = clean.clone();
                    if clean.len() > 28 && clean.contains('.') {
                        let parts: Vec<&str> = clean.split('.').collect();
                        let mid = parts.len() / 2;
                        dsn_label =
                            format!("{}.\n{}", parts[..mid].join("."), parts[mid..].join("."));
                    }
                    let mut data = json!({
                        "id": dsn_id,
                        "label": dsn_label,
                        "full_dsn": clean,
                        "dsn": clean,
                        "disp": dd.disp.join(", "),
                        "is_handoff": true,
                        "producer_count": producers.get(&clean).copied().unwrap_or(0),
                        "consumer_count": consumers.get(&clean).copied().unwrap_or(0),
                        "type": "dataset",
                        "node_type": "dataset",
                    });
                    if is_temp {
                        data["is_temp"] = json!(true);
                    }
                    elements.push(json!({
                        "data": data,
                        "classes": if is_temp { "jcl-dataset-node jcl-dsn-temp" } else { "jcl-dataset-node jcl-dsn-handoff" },
                    }));
                    dsn_id
                };

                match dd.effective_direction() {
                    DatasetIoType::Output | DatasetIoType::Inout => {
                        let edge_id = unique_cytoscape_id(
                            &mut seen_ids,
                            format!("write_{step_id}_{dsn_id}_{}", dd.dd_name),
                        );
                        elements.push(json!({
                            "data": {
                                "id": edge_id,
                                "source": step_id,
                                "target": dsn_id,
                                "label": "",
                                "dd_name": dd.dd_name,
                                "type": "data_write",
                                "is_data_flow": true,
                                "is_temp": is_temp,
                            },
                            "classes": if is_temp { "jcl-data-edge-write jcl-data-edge-temp" } else { "jcl-data-edge-write" },
                        }));
                    }
                    DatasetIoType::Input => {
                        let edge_id = unique_cytoscape_id(
                            &mut seen_ids,
                            format!("read_{dsn_id}_{step_id}_{}", dd.dd_name),
                        );
                        elements.push(json!({
                            "data": {
                                "id": edge_id,
                                "source": dsn_id,
                                "target": step_id,
                                "label": "",
                                "dd_name": dd.dd_name,
                                "type": "data_read",
                                "is_data_flow": true,
                                "is_temp": is_temp,
                            },
                            "classes": if is_temp { "jcl-data-edge-read jcl-data-edge-temp" } else { "jcl-data-edge-read" },
                        }));
                    }
                    _ => {}
                }
            }
        }
        elements
    }

    pub fn unit_payload(&self, source: &str) -> Value {
        let steps: Vec<Value> = self
            .steps
            .iter()
            .map(|s| {
                let target = s
                    .effective_program()
                    .map(str::to_owned)
                    .unwrap_or_else(|| s.target.clone());
                let dds: Vec<Value> = s
                    .dd_statements
                    .iter()
                    .map(|dd| {
                        json!({
                            "ddname": dd.dd_name,
                            "dsn": dd.dsn,
                            "disp": dd.disp,
                            "is_sysin": dd.sysin_data.is_some() || dd.io_type == DatasetIoType::Inline,
                        })
                    })
                    .collect();
                json!({
                    "step_name": s.name,
                    "target": target,
                    "step_type": s.step_type,
                    "dd_statements": dds,
                })
            })
            .collect();
        json!({
            "unit_type": "job",
            "job_name": self.job_name,
            "source": source,
            "programs_executed": self.programs_executed(),
            "jcl_graph": self.cytoscape_elements(),
            "jcl_model": {
                "job_name": self.job_name,
                "steps": steps,
            },
        })
    }
}

fn unique_cytoscape_id(seen: &mut HashSet<String>, base: String) -> String {
    if seen.insert(base.clone()) {
        return base;
    }
    let mut suffix = 2usize;
    loop {
        let candidate = format!("{base}_{suffix}");
        if seen.insert(candidate.clone()) {
            return candidate;
        }
        suffix += 1;
    }
}

pub fn is_jcl_file(path: &Path) -> bool {
    path.is_file()
        && path
            .extension()
            .and_then(|s| s.to_str())
            .is_some_and(|ext| ext.eq_ignore_ascii_case("jcl") || ext.eq_ignore_ascii_case("job"))
}

pub fn discover(dir: &Path, files: &mut Vec<PathBuf>) -> io::Result<()> {
    for entry in fs::read_dir(dir)? {
        let entry = entry?;
        let kind = entry.file_type()?;
        let path = entry.path();
        if kind.is_dir() {
            discover(&path, files)?;
        } else if kind.is_file()
            && path
                .extension()
                .and_then(|s| s.to_str())
                .is_some_and(|ext| {
                    ext.eq_ignore_ascii_case("jcl") || ext.eq_ignore_ascii_case("job")
                })
        {
            files.push(path);
        }
    }
    Ok(())
}

fn canonical_path_key(path: &Path) -> PathBuf {
    fs::canonicalize(path)
        .or_else(|_| std::path::absolute(path))
        .unwrap_or_else(|_| path.to_path_buf())
}

pub fn collect_jobs(paths: &[PathBuf]) -> io::Result<Vec<(PathBuf, String, JclJob)>> {
    let mut files = Vec::new();
    for p in paths {
        if p.is_dir() {
            discover(p, &mut files)?;
        } else if p.is_file() {
            files.push(p.clone());
        } else {
            return Err(io::Error::new(
                io::ErrorKind::NotFound,
                format!("JCL path not found: {}", p.display()),
            ));
        }
    }
    let mut keyed: Vec<(PathBuf, PathBuf)> = files
        .into_iter()
        .map(|file| (canonical_path_key(&file), file))
        .collect();
    keyed.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
    keyed.dedup_by(|a, b| a.0 == b.0);
    let mut jobs = Vec::with_capacity(keyed.len());
    for (_, file) in keyed {
        let bytes = fs::read(&file)?;
        let source = String::from_utf8_lossy(&bytes).into_owned();
        let filename = file
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("UNKNOWN.jcl");
        let job = parse_str(&source, filename);
        jobs.push((file, source, job));
    }
    Ok(jobs)
}

pub fn program_dsns(program: &cobol_rs::ProgramAsg, jobs: &[JclJob]) -> HashMap<String, String> {
    let mut dsns: HashMap<String, Vec<String>> = HashMap::new();
    let target = program.program_id.trim();
    if target.is_empty() || jobs.is_empty() || program.environment.file_controls.is_empty() {
        return HashMap::new();
    }
    let assign_to_select: Vec<(String, String)> = program
        .environment
        .file_controls
        .iter()
        .filter_map(|fc| {
            let assign = fc.assign_to.as_deref().map(clean_assign_to)?;
            if assign.is_empty() {
                None
            } else {
                Some((assign, fc.select_name.trim().to_ascii_uppercase()))
            }
        })
        .collect();
    if assign_to_select.is_empty() {
        return HashMap::new();
    }
    for job in jobs {
        for step in &job.steps {
            if !step
                .effective_program()
                .is_some_and(|p| p.eq_ignore_ascii_case(target))
            {
                continue;
            }
            let mut last_named_dd = String::new();
            for dd in &step.dd_statements {
                let raw_dd = dd.dd_name.trim();
                if !dd.is_concatenation && !raw_dd.eq_ignore_ascii_case("CONCAT") {
                    last_named_dd = raw_dd.to_ascii_uppercase();
                }
                if last_named_dd.is_empty()
                    || matches!(
                        dd.io_type,
                        DatasetIoType::Dummy
                            | DatasetIoType::Scratch
                            | DatasetIoType::Inline
                            | DatasetIoType::Sysout
                    )
                {
                    continue;
                }
                let Some(dsn) = dd.dsn.as_deref() else {
                    continue;
                };
                if dsn.eq_ignore_ascii_case("NULLFILE") {
                    continue;
                }
                for (assign, select_name) in &assign_to_select {
                    if last_named_dd.eq_ignore_ascii_case(assign) {
                        let list = dsns.entry(select_name.clone()).or_default();
                        if !list.iter().any(|existing| existing == dsn) {
                            list.push(dsn.to_owned());
                        }
                    }
                }
            }
        }
    }
    dsns.into_iter().map(|(k, v)| (k, v.join("; "))).collect()
}

pub fn program_invocations(jobs: &[JclJob]) -> HashMap<String, Vec<(String, String)>> {
    let mut map: HashMap<String, Vec<(String, String)>> = HashMap::new();
    for job in jobs {
        for step in &job.steps {
            if let Some(pgm) = step.effective_program() {
                map.entry(pgm.to_ascii_uppercase())
                    .or_default()
                    .push((job.job_name.clone(), step.name.clone()));
            }
        }
    }
    map
}

pub fn clean_assign_to(assign_to: &str) -> String {
    let val = assign_to
        .trim()
        .trim_matches(['\'', '"'])
        .trim()
        .to_ascii_uppercase();
    for prefix in [
        "UT-S-", "UT-D-", "UT-I-", "UT-R-", "DA-S-", "DA-D-", "DA-I-", "DA-R-", "UR-S-", "UR-D-",
        "UR-I-", "UR-R-", "SQ-S-", "SQ-D-", "SQ-I-", "SQ-R-",
    ] {
        if let Some(rest) = val.strip_prefix(prefix) {
            return rest.to_owned();
        }
    }
    val
}

pub fn split_gdg_dsn(dsn: Option<&str>) -> (Option<String>, Option<String>) {
    static RE_GDG: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^(.+?)\(([+-][0-9]+|[+-]?0)\)$").unwrap());
    let Some(raw) = dsn else {
        return (None, None);
    };
    let clean = raw.trim().to_ascii_uppercase();
    if clean.is_empty() {
        return (None, None);
    }
    if let Some(caps) = RE_GDG.captures(&clean) {
        return (
            Some(caps[1].trim().to_owned()),
            Some(caps[2].trim().to_owned()),
        );
    }
    (Some(clean), None)
}

pub fn parse_file(path: &Path) -> io::Result<JclJob> {
    let bytes = fs::read(path)?;
    let text = String::from_utf8_lossy(&bytes);
    let filename = path
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or("UNKNOWN.jcl");
    Ok(parse_str(&text, filename))
}

pub fn parse_str(source_text: &str, filename: &str) -> JclJob {
    let lines: Vec<&str> = source_text.lines().collect();
    let logical = preprocess_logical_statements(&lines);
    build_job_model(logical, filename, lines.len())
}

const JCL_VERBS: &[&str] = &[
    "JOB", "EXEC", "DD", "PROC", "PEND", "SET", "JCLLIB", "INCLUDE", "IF", "THEN", "ELSE", "ENDIF",
    "CNTL", "ENDCNTL", "OUTPUT",
];

const EXEC_RESERVED_KEYWORDS: &[&str] = &[
    "PGM",
    "PROGRAM",
    "PROC",
    "PROCEDURE",
    "PARM",
    "COND",
    "REGION",
    "TIME",
    "ACCT",
    "DYNAMNBR",
    "ADDRSPC",
    "PERFORM",
    "RD",
    "RLSTMOUT",
];

#[derive(Clone)]
struct LogicalStmt {
    name: String,
    operation: String,
    operands_raw: String,
    start_line: usize,
    comments: Vec<String>,
    inline_data: Option<String>,
    proc_name: Option<String>,
}

impl LogicalStmt {
    fn clone_with(
        &self,
        name: Option<String>,
        operands_raw: Option<String>,
        proc_name: Option<String>,
    ) -> Self {
        Self {
            name: name.unwrap_or_else(|| self.name.clone()),
            operation: self.operation.clone(),
            operands_raw: operands_raw.unwrap_or_else(|| self.operands_raw.clone()),
            start_line: self.start_line,
            comments: self.comments.clone(),
            inline_data: self.inline_data.clone(),
            proc_name: proc_name.or_else(|| self.proc_name.clone()),
        }
    }
}

fn extract_card_operands_and_comment(
    text: &str,
    in_open_quote: bool,
    open_quote_char: Option<char>,
) -> (String, String, bool, Option<char>) {
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let mut in_quote = in_open_quote;
    let mut quote_char = open_quote_char;
    let mut paren_depth: usize = 0;
    let mut operand_chars = Vec::new();
    let mut comment_chars = Vec::new();
    let mut is_in_comment = false;

    let mut i = 0;
    while i < n {
        let ch = chars[i];
        if is_in_comment {
            comment_chars.push(ch);
            i += 1;
            continue;
        }
        if in_quote {
            operand_chars.push(ch);
            if Some(ch) == quote_char {
                if i + 1 < n && chars[i + 1] == ch {
                    operand_chars.push(chars[i + 1]);
                    i += 1;
                } else {
                    in_quote = false;
                    quote_char = None;
                }
            }
        } else if ch == '\'' || ch == '"' {
            in_quote = true;
            quote_char = Some(ch);
            operand_chars.push(ch);
        } else if ch == '(' {
            paren_depth += 1;
            operand_chars.push(ch);
        } else if ch == ')' {
            paren_depth = paren_depth.saturating_sub(1);
            operand_chars.push(ch);
        } else if ch.is_whitespace() && paren_depth == 0 {
            let prev_non_space = operand_chars
                .iter()
                .rev()
                .find(|c| !c.is_whitespace())
                .copied();
            let next_non_space = chars[i + 1..].iter().find(|c| !c.is_whitespace()).copied();
            if prev_non_space == Some('=') || next_non_space == Some('=') {
                operand_chars.push(ch);
            } else {
                is_in_comment = true;
            }
        } else {
            operand_chars.push(ch);
        }
        i += 1;
    }

    let operands: String = operand_chars.into_iter().collect();
    let inline_comment: String = comment_chars.into_iter().collect();
    (
        operands.trim().to_owned(),
        inline_comment.trim().to_owned(),
        in_quote,
        quote_char,
    )
}

fn split_first_ws(text: &str) -> (&str, &str) {
    let trimmed = text.trim_start();
    match trimmed.find(char::is_whitespace) {
        Some(idx) => (&trimmed[..idx], trimmed[idx..].trim_start()),
        None => (trimmed, ""),
    }
}

fn preprocess_logical_statements(lines: &[&str]) -> Vec<LogicalStmt> {
    let mut logical_stmts = Vec::new();
    let mut pending_comments: Vec<String> = Vec::new();
    let mut active_stmt: Option<LogicalStmt> = None;
    let mut in_open_quote = false;
    let mut open_quote_char = None;

    let n = lines.len();
    let mut i = 0;
    while i < n {
        let raw_line = lines[i];
        let line_num = i + 1;
        let clean_line = raw_line.trim_end();
        if clean_line.is_empty() {
            i += 1;
            continue;
        }
        if let Some(after_comment) = clean_line.strip_prefix("//*") {
            let cm = after_comment.trim();
            if !cm.is_empty() {
                pending_comments.push(cm.to_owned());
                if let Some(stmt) = &mut active_stmt {
                    stmt.comments.push(cm.to_owned());
                }
            }
            i += 1;
            continue;
        }
        if clean_line.starts_with("/*") {
            if let Some(stmt) = active_stmt.take() {
                logical_stmts.push(stmt);
            }
            in_open_quote = false;
            open_quote_char = None;
            i += 1;
            continue;
        }
        let Some(content) = clean_line.strip_prefix("//") else {
            i += 1;
            continue;
        };

        let is_continuation = if let Some(stmt) = &active_stmt {
            if in_open_quote || stmt.operands_raw.ends_with(',') {
                true
            } else if content.starts_with(char::is_whitespace) {
                let (first_word, _) = split_first_ws(content);
                let upper = first_word.to_ascii_uppercase();
                !JCL_VERBS.contains(&upper.as_str())
            } else {
                false
            }
        } else {
            false
        };

        if is_continuation {
            if let Some(stmt) = &mut active_stmt {
                let was_in_open_quote = in_open_quote;
                let cont_text = content.trim();
                let (cont_ops, cont_comm, next_in_q, next_qc) =
                    extract_card_operands_and_comment(cont_text, in_open_quote, open_quote_char);
                in_open_quote = next_in_q;
                open_quote_char = next_qc;
                if was_in_open_quote && !stmt.operands_raw.ends_with(' ') {
                    stmt.operands_raw.push(' ');
                }
                stmt.operands_raw.push_str(&cont_ops);
                if !cont_comm.is_empty() {
                    stmt.comments.push(cont_comm);
                }
                i += 1;
                continue;
            }
        }

        if let Some(stmt) = active_stmt.take() {
            logical_stmts.push(stmt);
        }

        let (name, rest) = if !content.is_empty() && !content.starts_with(char::is_whitespace) {
            split_first_ws(content)
        } else {
            ("", content.trim())
        };
        let (op_word, rest_operands) = split_first_ws(rest);
        let operation = op_word.to_ascii_uppercase();
        let (ops, inline_comm, next_in_q, next_qc) =
            extract_card_operands_and_comment(rest_operands, false, None);
        in_open_quote = next_in_q;
        open_quote_char = next_qc;

        let mut comments = std::mem::take(&mut pending_comments);
        if !inline_comm.is_empty() {
            comments.push(inline_comm);
        }
        let mut stmt = LogicalStmt {
            name: name.trim().to_owned(),
            operation: operation.clone(),
            operands_raw: ops.clone(),
            start_line: line_num,
            comments,
            inline_data: None,
            proc_name: None,
        };

        if operation == "DD" && (ops.starts_with('*') || ops.starts_with("DATA")) {
            let mut inline_lines = Vec::new();
            i += 1;
            while i < n {
                let dl = lines[i];
                if dl.starts_with("/*") || dl.starts_with("//") {
                    i -= 1;
                    break;
                }
                inline_lines.push(dl);
                i += 1;
            }
            stmt.inline_data = Some(inline_lines.join("\n"));
            logical_stmts.push(stmt);
            in_open_quote = false;
            open_quote_char = None;
        } else {
            active_stmt = Some(stmt);
        }
        i += 1;
    }

    if let Some(stmt) = active_stmt {
        logical_stmts.push(stmt);
    }
    logical_stmts
}

fn split_operands(operand_str: &str) -> Vec<String> {
    let chars: Vec<char> = operand_str.chars().collect();
    let n = chars.len();
    let mut tokens = Vec::new();
    let mut current = Vec::new();
    let mut in_quote = false;
    let mut quote_char = None;
    let mut paren_depth: usize = 0;

    let mut i = 0;
    while i < n {
        let ch = chars[i];
        if in_quote {
            current.push(ch);
            if Some(ch) == quote_char {
                if i + 1 < n && chars[i + 1] == ch {
                    current.push(chars[i + 1]);
                    i += 1;
                } else {
                    in_quote = false;
                    quote_char = None;
                }
            }
        } else if ch == '\'' || ch == '"' {
            in_quote = true;
            quote_char = Some(ch);
            current.push(ch);
        } else if ch == '(' {
            paren_depth += 1;
            current.push(ch);
        } else if ch == ')' {
            paren_depth = paren_depth.saturating_sub(1);
            current.push(ch);
        } else if ch == ',' && paren_depth == 0 {
            let tok: String = current.drain(..).collect();
            let trimmed = tok.trim();
            if !trimmed.is_empty() {
                tokens.push(trimmed.to_owned());
            }
        } else {
            current.push(ch);
        }
        i += 1;
    }
    let tok: String = current.into_iter().collect();
    let trimmed = tok.trim();
    if !trimmed.is_empty() {
        tokens.push(trimmed.to_owned());
    }
    tokens
}

fn parse_key_value(token: &str) -> (String, String) {
    if let Some(idx) = token.find('=') {
        let k = token[..idx].trim().to_ascii_uppercase();
        let mut v = token[idx + 1..].trim().to_owned();
        if v.len() >= 2
            && ((v.starts_with('\'') && v.ends_with('\''))
                || (v.starts_with('"') && v.ends_with('"')))
        {
            v = v[1..v.len() - 1].to_owned();
        }
        v = v.replace("''", "'");
        (k, v)
    } else {
        (token.trim().to_ascii_uppercase(), String::new())
    }
}

fn substitute_symbols(text: &str, symbols: &HashMap<String, String>) -> String {
    if text.is_empty() || symbols.is_empty() || !text.contains('&') {
        return text.to_owned();
    }
    let bytes = text.as_bytes();
    let n = bytes.len();
    let mut out = String::with_capacity(n);
    let mut i = 0;
    while i < n {
        if bytes[i] == b'&' && (i == 0 || bytes[i - 1] != b'&') {
            let start = i + 1;
            let mut end = start;
            while end < n {
                let b = bytes[end];
                if b.is_ascii_alphanumeric() || matches!(b, b'#' | b'@' | b'$') {
                    end += 1;
                } else {
                    break;
                }
            }
            if end > start {
                let sym = text[start..end].to_ascii_uppercase();
                let consumed = if end < n && bytes[end] == b'.' {
                    end + 1
                } else {
                    end
                };
                if let Some(val) = symbols.get(&sym) {
                    out.push_str(val);
                    i = consumed;
                    continue;
                }
            }
        }
        let ch = text[i..].chars().next().unwrap();
        out.push(ch);
        i += ch.len_utf8();
    }
    out
}

fn parse_symbol_assignments(
    operands_raw: &str,
    current_symbols: &HashMap<String, String>,
    ignore_keys: &[&str],
) -> HashMap<String, String> {
    let mut parsed = HashMap::new();
    for tok in split_operands(operands_raw) {
        if !tok.contains('=') {
            continue;
        }
        let (k, v) = parse_key_value(&tok);
        let sym = k.trim_start_matches('&').to_ascii_uppercase();
        if sym.is_empty() || ignore_keys.contains(&sym.as_str()) {
            continue;
        }
        parsed.insert(sym, substitute_symbols(&v, current_symbols));
    }
    parsed
}

fn prepare_execution_stream(logical_stmts: Vec<LogicalStmt>) -> Vec<LogicalStmt> {
    let mut instream_procs: HashMap<String, (String, Vec<LogicalStmt>)> = HashMap::new();
    let mut outer_stmts = Vec::new();
    let mut in_proc = false;
    let mut current_proc_name = String::new();
    let mut current_proc_operands = String::new();
    let mut current_proc_body = Vec::new();

    for stmt in logical_stmts {
        if in_proc {
            if stmt.operation == "PEND" {
                if !current_proc_name.is_empty() {
                    instream_procs.insert(
                        std::mem::take(&mut current_proc_name),
                        (
                            std::mem::take(&mut current_proc_operands),
                            std::mem::take(&mut current_proc_body),
                        ),
                    );
                }
                in_proc = false;
            } else {
                current_proc_body.push(stmt);
            }
            continue;
        }
        if stmt.operation == "PROC" && !stmt.name.is_empty() {
            in_proc = true;
            current_proc_name = stmt.name.trim().to_ascii_uppercase();
            current_proc_operands = stmt.operands_raw;
            current_proc_body.clear();
            continue;
        }
        outer_stmts.push(stmt);
    }
    if in_proc && !current_proc_name.is_empty() {
        instream_procs.insert(
            current_proc_name,
            (current_proc_operands, current_proc_body),
        );
    }

    let mut expanded = Vec::new();
    let mut active_symbols: HashMap<String, String> = HashMap::new();
    let total = outer_stmts.len();
    let mut idx = 0;

    while idx < total {
        let stmt = &outer_stmts[idx];
        match stmt.operation.as_str() {
            "SET" => {
                let updates = parse_symbol_assignments(&stmt.operands_raw, &active_symbols, &[]);
                active_symbols.extend(updates);
                idx += 1;
            }
            "EXEC" => {
                let resolved_ops = substitute_symbols(&stmt.operands_raw, &active_symbols);
                let mut step_type = "PGM";
                let mut target = String::new();
                for tok in split_operands(&resolved_ops) {
                    let (k, v) = parse_key_value(&tok);
                    if k == "PGM" || k == "PROGRAM" {
                        step_type = "PGM";
                        target = v.to_ascii_uppercase();
                    } else if k == "PROC" || k == "PROCEDURE" {
                        step_type = "PROC";
                        target = v.to_ascii_uppercase();
                    } else if target.is_empty() && !tok.contains('=') && !k.starts_with('&') {
                        step_type = "PROC";
                        target = k.to_ascii_uppercase();
                    }
                }
                if step_type == "PROC" {
                    if let Some((proc_defaults_raw, proc_body)) = instream_procs.get(&target) {
                        let proc_defaults =
                            parse_symbol_assignments(proc_defaults_raw, &active_symbols, &[]);
                        let exec_overrides = parse_symbol_assignments(
                            &resolved_ops,
                            &active_symbols,
                            EXEC_RESERVED_KEYWORDS,
                        );
                        let mut proc_symbols = active_symbols.clone();
                        proc_symbols.extend(proc_defaults);
                        proc_symbols.extend(exec_overrides);

                        type OvKey = (Option<String>, String);
                        let mut override_order: Vec<OvKey> = Vec::new();
                        let mut override_groups: HashMap<OvKey, Vec<LogicalStmt>> = HashMap::new();
                        let mut last_override_key: Option<OvKey> = None;
                        let mut j = idx + 1;
                        while j < total && outer_stmts[j].operation == "DD" {
                            let ov_stmt = &outer_stmts[j];
                            if !ov_stmt.name.is_empty() {
                                let raw_name = ov_stmt.name.trim().to_ascii_uppercase();
                                let key = if let Some((pstep, dname)) = raw_name.split_once('.') {
                                    (Some(pstep.trim().to_owned()), dname.trim().to_owned())
                                } else {
                                    (None, raw_name)
                                };
                                let dd_name = key.1.clone();
                                if !override_groups.contains_key(&key) {
                                    override_order.push(key.clone());
                                }
                                override_groups.insert(
                                    key.clone(),
                                    vec![ov_stmt.clone_with(
                                        Some(dd_name),
                                        Some(substitute_symbols(
                                            &ov_stmt.operands_raw,
                                            &proc_symbols,
                                        )),
                                        None,
                                    )],
                                );
                                last_override_key = Some(key);
                            } else if let Some(key) = &last_override_key {
                                if let Some(group) = override_groups.get_mut(key) {
                                    group.push(ov_stmt.clone_with(
                                        Some(String::new()),
                                        Some(substitute_symbols(
                                            &ov_stmt.operands_raw,
                                            &proc_symbols,
                                        )),
                                        None,
                                    ));
                                }
                            }
                            j += 1;
                        }

                        let mut proc_steps: Vec<(LogicalStmt, Vec<Vec<LogicalStmt>>)> = Vec::new();
                        let mut cur_exec: Option<LogicalStmt> = None;
                        let mut cur_dds: Vec<Vec<LogicalStmt>> = Vec::new();
                        for p_stmt in proc_body {
                            if p_stmt.operation == "EXEC" {
                                if let Some(exec) = cur_exec.replace(p_stmt.clone()) {
                                    proc_steps.push((exec, std::mem::take(&mut cur_dds)));
                                }
                            } else if p_stmt.operation == "DD" && cur_exec.is_some() {
                                if !p_stmt.name.is_empty() || cur_dds.is_empty() {
                                    cur_dds.push(vec![p_stmt.clone()]);
                                } else if let Some(last) = cur_dds.last_mut() {
                                    last.push(p_stmt.clone());
                                }
                            }
                        }
                        if let Some(exec) = cur_exec {
                            proc_steps.push((exec, cur_dds));
                        }

                        let mut consumed: HashSet<OvKey> = HashSet::new();
                        let invoke_step = stmt.name.trim().to_ascii_uppercase();
                        for (p_idx, (p_exec, p_dd_groups)) in proc_steps.into_iter().enumerate() {
                            let step_num = p_idx + 1;
                            let raw_p_name = if p_exec.name.trim().is_empty() {
                                format!("PSTEP{step_num:02}")
                            } else {
                                p_exec.name.trim().to_ascii_uppercase()
                            };
                            let expanded_name = if invoke_step.is_empty() {
                                raw_p_name.clone()
                            } else {
                                format!("{invoke_step}.{raw_p_name}")
                            };
                            expanded.push(p_exec.clone_with(
                                Some(expanded_name),
                                Some(substitute_symbols(&p_exec.operands_raw, &proc_symbols)),
                                Some(target.clone()),
                            ));

                            for dd_grp in p_dd_groups {
                                let dd_key_name = dd_grp[0].name.trim().to_ascii_uppercase();
                                let step_key = (Some(raw_p_name.clone()), dd_key_name.clone());
                                let first_key = (None, dd_key_name);
                                let ov_key = if override_groups.contains_key(&step_key) {
                                    Some(step_key)
                                } else if step_num == 1 && override_groups.contains_key(&first_key)
                                {
                                    Some(first_key)
                                } else {
                                    None
                                };
                                if let Some(key) = ov_key {
                                    consumed.insert(key.clone());
                                    if let Some(stmts) = override_groups.get(&key) {
                                        expanded.extend(stmts.iter().cloned());
                                    }
                                } else {
                                    for d_stmt in dd_grp {
                                        expanded.push(d_stmt.clone_with(
                                            None,
                                            Some(substitute_symbols(
                                                &d_stmt.operands_raw,
                                                &proc_symbols,
                                            )),
                                            None,
                                        ));
                                    }
                                }
                            }

                            for ov_key in &override_order {
                                if consumed.contains(ov_key) {
                                    continue;
                                }
                                if ov_key.0.as_deref() == Some(raw_p_name.as_str())
                                    || (step_num == 1 && ov_key.0.is_none())
                                {
                                    consumed.insert(ov_key.clone());
                                    if let Some(stmts) = override_groups.get(ov_key) {
                                        expanded.extend(stmts.iter().cloned());
                                    }
                                }
                            }
                        }
                        idx = j;
                        continue;
                    }
                }
                expanded.push(stmt.clone_with(None, Some(resolved_ops), None));
                idx += 1;
            }
            "DD" => {
                expanded.push(stmt.clone_with(
                    None,
                    Some(substitute_symbols(&stmt.operands_raw, &active_symbols)),
                    None,
                ));
                idx += 1;
            }
            _ => {
                expanded.push(stmt.clone());
                idx += 1;
            }
        }
    }
    expanded
}

fn parse_disp(val: &str) -> Vec<String> {
    let mut trimmed = val.trim();
    if trimmed.starts_with('(') && trimmed.ends_with(')') {
        trimmed = &trimmed[1..trimmed.len() - 1];
    }
    trimmed
        .split(',')
        .map(|p| p.trim().to_ascii_uppercase())
        .collect()
}

fn infer_io_type(
    dd_name: &str,
    dsn: Option<&str>,
    disp: &[String],
    is_inline: bool,
    is_sysout: bool,
    is_dummy: bool,
) -> DatasetIoType {
    if is_sysout {
        return DatasetIoType::Sysout;
    }
    if is_dummy || dsn.is_some_and(|d| d.eq_ignore_ascii_case("NULLFILE")) {
        return DatasetIoType::Dummy;
    }
    if is_inline {
        return DatasetIoType::Inline;
    }
    let mut status_disp = disp.first().map(|s| s.trim()).unwrap_or("");
    let mut normal_disp = disp.get(1).map(|s| s.trim()).unwrap_or("");
    if status_disp.is_empty() {
        status_disp = "NEW";
    }
    if status_disp == "NEW" && normal_disp.is_empty() {
        normal_disp = "DELETE";
    }
    if normal_disp == "DELETE" || normal_disp == "UNCATLG" {
        return if status_disp == "NEW" {
            DatasetIoType::Scratch
        } else {
            DatasetIoType::Delete
        };
    }
    if normal_disp == "PASS" || dsn.is_some_and(|d| d.starts_with('&') || d.starts_with("*.")) {
        return DatasetIoType::Temporary;
    }
    match status_disp {
        "NEW" => DatasetIoType::Output,
        "MOD" => DatasetIoType::Inout,
        "SHR" | "OLD" => DatasetIoType::Input,
        _ => {
            let name_up = dd_name.to_ascii_uppercase();
            if matches!(name_up.as_str(), "SYSOUT" | "OUTPUT" | "OUTFILE" | "REPORT")
                || name_up.ends_with("OUT")
            {
                DatasetIoType::Output
            } else {
                DatasetIoType::Input
            }
        }
    }
}

fn extract_tso_systsin(sysin_text: &str) -> (Option<String>, Option<String>) {
    static RE_PROG: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)PROGRAM[ \t\r\n]*\([ \t\r\n]*([A-Z0-9#@$]+)[ \t\r\n]*\)").unwrap()
    });
    static RE_PLAN: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)PLAN[ \t\r\n]*\([ \t\r\n]*([A-Z0-9#@$]+)[ \t\r\n]*\)").unwrap()
    });
    static RE_CALL: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r"(?i)CALL[ \t\r\n]+(?:(?:\*|[A-Z0-9.#@$]+)[ \t\r\n]*\([ \t\r\n]*([A-Z0-9#@$]+)[ \t\r\n]*\)|'[^']*\(([A-Z0-9#@$]+)\)'|([A-Z0-9#@$]+))",
        )
        .unwrap()
    });
    if sysin_text.is_empty() {
        return (None, None);
    }
    let mut actual_prog = RE_PROG
        .captures(sysin_text)
        .map(|c| c[1].to_ascii_uppercase());
    let plan_name = RE_PLAN
        .captures(sysin_text)
        .map(|c| c[1].to_ascii_uppercase());
    if actual_prog.is_none() {
        if let Some(c) = RE_CALL.captures(sysin_text) {
            actual_prog = c
                .get(1)
                .or_else(|| c.get(2))
                .or_else(|| c.get(3))
                .map(|m| m.as_str().to_ascii_uppercase());
        }
    }
    (actual_prog, plan_name)
}

fn finalize_step(step: &mut JclStep) {
    let mut last_named_dd = String::new();
    for dd in &step.dd_statements {
        let dd_up = dd.dd_name.trim().to_ascii_uppercase();
        if !dd.is_concatenation && dd_up != "CONCAT" {
            last_named_dd = dd_up;
        }
        if last_named_dd == "STEPLIB" {
            if let Some(dsn) = &dd.dsn {
                step.steplib.push(dsn.clone());
            }
        }
    }
    if matches!(
        step.target.as_str(),
        "IKJEFT01" | "IKJEFT1A" | "IKJEFT1B" | "IKJEFT1C"
    ) {
        if let Some(sysin) = step.dd("SYSTSIN").and_then(|dd| dd.sysin_data.as_deref()) {
            let (actual, plan) = extract_tso_systsin(sysin);
            if actual.is_some() {
                step.actual_program = actual;
                step.db2_plan = plan;
            }
        }
    }
}

fn build_job_model(logical_stmts: Vec<LogicalStmt>, filename: &str, _total_lines: usize) -> JclJob {
    let logical_stmts = prepare_execution_stream(logical_stmts);
    let mut job_name = Path::new(filename)
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("UNKNOWN")
        .to_ascii_uppercase();
    let mut job_card = BTreeMap::new();
    let mut job_comments = Vec::new();
    let mut joblib = Vec::new();
    let mut steps: Vec<JclStep> = Vec::new();
    let mut current_step: Option<JclStep> = None;
    let mut active_passed: HashSet<String> = HashSet::new();

    for stmt in logical_stmts {
        match stmt.operation.as_str() {
            "JOB" => {
                if !stmt.name.is_empty() {
                    job_name = stmt.name;
                }
                for tok in split_operands(&stmt.operands_raw) {
                    let (k, v) = parse_key_value(&tok);
                    if !v.is_empty() {
                        job_card.insert(k, v);
                    } else {
                        job_card.entry("account".to_owned()).or_insert(k);
                    }
                }
                job_comments.extend(stmt.comments);
            }
            "EXEC" => {
                if let Some(mut step) = current_step.take() {
                    finalize_step(&mut step);
                    steps.push(step);
                }
                let step_name = if stmt.name.is_empty() {
                    format!("STEP{:02}", steps.len() + 1)
                } else {
                    stmt.name
                };
                let mut step_type = "PGM".to_owned();
                let mut target = String::new();
                let mut parm = None;
                let mut cond = None;
                for tok in split_operands(&stmt.operands_raw) {
                    let (k, v) = parse_key_value(&tok);
                    if k == "PGM" || k == "PROGRAM" {
                        step_type = "PGM".to_owned();
                        target = v.to_ascii_uppercase();
                    } else if k == "PROC" || k == "PROCEDURE" {
                        step_type = "PROC".to_owned();
                        target = v.to_ascii_uppercase();
                    } else if k == "PARM" {
                        parm = Some(v);
                    } else if k == "COND" {
                        cond = Some(v);
                    } else if target.is_empty() && !k.starts_with('&') {
                        step_type = "PROC".to_owned();
                        target = k.to_ascii_uppercase();
                    }
                }
                current_step = Some(JclStep {
                    name: step_name,
                    step_type,
                    target,
                    proc_name: stmt.proc_name,
                    actual_program: None,
                    db2_plan: None,
                    parm,
                    cond,
                    steplib: Vec::new(),
                    comments: stmt.comments,
                    dd_statements: Vec::new(),
                });
            }
            "DD" => {
                let dd_name = stmt.name;
                let is_concatenation = dd_name.is_empty();
                let mut dsn: Option<String> = None;
                let mut disp: Vec<String> = Vec::new();
                let mut unit = None;
                let mut space = None;
                let mut sysout = None;
                let mut is_dummy = false;
                let mut is_inline = stmt.inline_data.is_some();

                for tok in split_operands(&stmt.operands_raw) {
                    let clean = tok.trim();
                    if clean.eq_ignore_ascii_case("DUMMY") {
                        is_dummy = true;
                        continue;
                    }
                    if clean == "*" {
                        is_inline = true;
                        continue;
                    }
                    let (k, v) = parse_key_value(&tok);
                    match k.as_str() {
                        "DSN" | "DSNAME" => dsn = Some(v.to_ascii_uppercase()),
                        "DISP" => disp = parse_disp(&v),
                        "UNIT" => unit = Some(v.to_ascii_uppercase()),
                        "SPACE" => space = Some(v),
                        "SYSOUT" => sysout = Some(v),
                        _ => {}
                    }
                }

                let dsn_clean = dsn.as_deref().map(|s| s.trim().to_ascii_uppercase());
                let normal_disp = disp
                    .get(1)
                    .map(|s| s.trim().to_ascii_uppercase())
                    .unwrap_or_default();

                let mut is_temp = false;
                if let Some(d) = &dsn_clean {
                    if d.starts_with('&')
                        || d.starts_with("*.")
                        || active_passed.contains(d)
                        || normal_disp == "PASS"
                    {
                        is_temp = true;
                    }
                    if active_passed.contains(d) && disp.is_empty() {
                        disp = vec!["OLD".into(), "PASS".into()];
                    }
                }
                let final_normal_disp = disp
                    .get(1)
                    .map(|s| s.trim().to_ascii_uppercase())
                    .unwrap_or_default();
                if let Some(d) = &dsn_clean {
                    if final_normal_disp == "PASS" {
                        active_passed.insert(d.clone());
                    } else if matches!(
                        final_normal_disp.as_str(),
                        "DELETE" | "UNCATLG" | "CATLG" | "KEEP"
                    ) {
                        active_passed.remove(d);
                    }
                }

                let io_type = infer_io_type(
                    &dd_name,
                    dsn.as_deref(),
                    &disp,
                    is_inline,
                    sysout.is_some(),
                    is_dummy,
                );
                let (base_dsn, gdg_generation) = split_gdg_dsn(dsn.as_deref());
                let dd_node = JclDdStatement {
                    dd_name: if dd_name.is_empty() {
                        "CONCAT".into()
                    } else {
                        dd_name.clone()
                    },
                    dsn: dsn.clone(),
                    base_dsn,
                    gdg_generation,
                    disp,
                    io_type,
                    is_temporary: is_temp,
                    unit,
                    space,
                    sysout,
                    sysin_data: stmt.inline_data,
                    is_concatenation,
                };

                if let Some(step) = &mut current_step {
                    step.dd_statements.push(dd_node);
                } else if (dd_name.eq_ignore_ascii_case("JOBLIB") || is_concatenation)
                    && dsn.is_some()
                {
                    if let Some(d) = dsn {
                        joblib.push(d);
                    }
                }
            }
            _ => {}
        }
    }

    if let Some(mut step) = current_step {
        finalize_step(&mut step);
        steps.push(step);
    }

    JclJob {
        job_name,
        job_card,
        joblib,
        comments: job_comments,
        steps,
        source_file: filename.to_owned(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn jcl_parses_continuations_across_comments_disp_and_tso_systsin() {
        let src = "\
//TESTJOB JOB (ACCT1),'QUOTE TEST',CLASS=A
//STEP1   EXEC PGM=TESTPGM,
//parm = 'tesitn g shmn test test tst
//* this is a comment to check on the parm
//        now end the parm'
//STEPLIB DD DISP=SHR,DSN=SYS1.LOAD
//        DD DISP=SHR,DSN=APP.LOAD
//SCRATCH1 DD DSN=TEMP.WORK,DISP=(NEW,DELETE)
//DELETE1  DD DSN=OLD.DATA,DISP=(OLD,DELETE)
//STEPDB2 EXEC PGM=IKJEFT01
//SYSTSIN DD *
  DSN SYSTEM(DB2P)
  RUN PROGRAM(COBDB2) PLAN(PLAN100)
  END
/*
";
        let job = parse_str(src, "TESTJOB.jcl");
        assert_eq!(job.job_name, "TESTJOB");
        assert_eq!(
            job.job_card.get("account").map(String::as_str),
            Some("(ACCT1)")
        );
        assert_eq!(job.steps.len(), 2);
        let s1 = &job.steps[0];
        assert_eq!(
            s1.parm.as_deref(),
            Some("tesitn g shmn test test tst now end the parm")
        );
        assert_eq!(s1.steplib, vec!["SYS1.LOAD", "APP.LOAD"]);
        assert_eq!(s1.dd("SCRATCH1").unwrap().io_type, DatasetIoType::Scratch);
        assert_eq!(s1.dd("DELETE1").unwrap().io_type, DatasetIoType::Delete);
        let s2 = &job.steps[1];
        assert_eq!(s2.actual_program.as_deref(), Some("COBDB2"));
        assert_eq!(s2.db2_plan.as_deref(), Some("PLAN100"));
    }

    #[test]
    fn jcl_expands_instream_proc_symbols_and_passed_temp_datasets() {
        let src = "\
//PROCJOB JOB (1),'TEST'
//        SET ENV=PROD
//MYPROC  PROC HLQ=DEFAULT
//P1      EXEC PGM=PROGA
//IN1     DD DSN=&ENV..&HLQ..INPUT,DISP=SHR
//OUT1    DD DSN=&&WORK,DISP=(NEW,PASS)
//        PEND
//S1      EXEC MYPROC,HLQ=FIN
//P1.IN1  DD DSN=&ENV..OVERRIDE.INPUT,DISP=SHR
//S2      EXEC PGM=PROGB
//IN2     DD DSN=&&WORK
//GDG1    DD DSN=PROD.TRANS(+1),DISP=(NEW,CATLG)
";
        let job = parse_str(src, "PROCJOB.jcl");
        assert_eq!(job.steps.len(), 2);
        assert_eq!(job.steps[0].name, "S1.P1");
        assert_eq!(job.steps[0].proc_name.as_deref(), Some("MYPROC"));
        assert_eq!(
            job.steps[0].dd("IN1").unwrap().dsn.as_deref(),
            Some("PROD.OVERRIDE.INPUT")
        );
        let out_dd = job.steps[0].dd("OUT1").unwrap();
        assert!(out_dd.is_temporary);
        assert_eq!(out_dd.effective_direction(), DatasetIoType::Output);

        let in2_dd = job.steps[1].dd("IN2").unwrap();
        assert!(in2_dd.is_temporary);
        assert_eq!(in2_dd.disp, vec!["OLD", "PASS"]);
        assert_eq!(in2_dd.effective_direction(), DatasetIoType::Input);

        let gdg = job.steps[1].dd("GDG1").unwrap();
        assert_eq!(gdg.base_dsn.as_deref(), Some("PROD.TRANS"));
        assert_eq!(gdg.gdg_generation.as_deref(), Some("+1"));
    }

    #[test]
    fn collect_jobs_deduplicates_overlapping_paths_and_program_dsns_handles_concat_and_dummy() {
        let root = std::env::temp_dir().join(format!("cobolscope-jcl-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let sub = root.join("jobs");
        fs::create_dir_all(&sub).unwrap();
        let jcl_file = sub.join("DAILY.jcl");
        fs::write(
            &jcl_file,
            "//DAILY JOB (ACCT),CLASS=A,MSGCLASS=X,NOTIFY=&SYSUID\n\
             //S1 EXEC PGM=PROG1\n\
             //INF  DD DSN=PROD.ONE,DISP=SHR\n\
             //     DD DSN=PROD.TWO,DISP=SHR\n\
             //SKP  DD DUMMY,DSN=PROD.DUMMY\n\
             //SCR  DD DSN=PROD.SCR,DISP=(NEW,DELETE)\n",
        )
        .unwrap();
        let jobs =
            collect_jobs(&[root.clone(), sub.join("..").join("jobs").join("DAILY.jcl")]).unwrap();
        assert_eq!(jobs.len(), 1);
        let json_a = serde_json::to_string(&jobs[0].2.job_card).unwrap();
        assert_eq!(
            json_a,
            r#"{"CLASS":"A","MSGCLASS":"X","NOTIFY":"&SYSUID","account":"(ACCT)"}"#
        );

        let prog = cobol_rs::analyze_str(
            "       IDENTIFICATION DIVISION.\n\
             \x20      PROGRAM-ID. PROG1.\n\
             \x20      ENVIRONMENT DIVISION.\n\
             \x20      INPUT-OUTPUT SECTION.\n\
             \x20      FILE-CONTROL.\n\
             \x20          SELECT INFILE ASSIGN TO INF.\n\
             \x20          SELECT DUMMYF ASSIGN TO SKP.\n\
             \x20          SELECT SCRF ASSIGN TO SCR.\n\
             \x20      DATA DIVISION.\n\
             \x20      PROCEDURE DIVISION.\n\
             \x20          GOBACK.\n",
            "PROG1.cbl",
            &cobol_rs::ParseOptions::default(),
        )
        .unwrap();
        let map = program_dsns(&prog, &[jobs[0].2.clone()]);
        assert_eq!(
            map.get("INFILE").map(String::as_str),
            Some("PROD.ONE; PROD.TWO")
        );
        assert!(!map.contains_key("DUMMYF"));
        assert!(!map.contains_key("SCRF"));
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn cytoscape_elements_disambiguates_duplicate_step_and_edge_ids() {
        let src = "\
//DUPJOB JOB (1),'DUP'
//STEP1  EXEC PGM=PROGA
//OUT1   DD DSN=WORK.DS1,DISP=(NEW,PASS)
//STEP1  EXEC PGM=PROGB
//IN1    DD DSN=WORK.DS1,DISP=SHR
//       DD DSN=WORK.DS1,DISP=SHR
//       DD DSN=WORK.DS2,DISP=SHR
//STEP2  EXEC PGM=PROGC
//OUT2   DD DSN=WORK.DS2,DISP=(NEW,PASS)
";
        let job = parse_str(src, "DUPJOB.jcl");
        let elems = job.cytoscape_elements();
        let ids: Vec<String> = elems
            .iter()
            .filter_map(|e| e["data"]["id"].as_str().map(str::to_owned))
            .collect();
        let unique: HashSet<&String> = ids.iter().collect();
        assert_eq!(
            ids.len(),
            unique.len(),
            "duplicate Cytoscape IDs found: {ids:?}"
        );
        // Sequential flow should point from step 1's actual ID to step 2's disambiguated ID.
        let flow_0 = elems
            .iter()
            .find(|e| e["data"]["type"] == "step_flow")
            .unwrap();
        assert_ne!(flow_0["data"]["source"], flow_0["data"]["target"]);
    }
}
