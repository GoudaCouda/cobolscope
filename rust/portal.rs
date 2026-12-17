use crate::{dictionary, graph, html};
use cobol_rs::{analyze_file, ParseOptions, ProgramAsg};
mod cache;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::{
    collections::{BTreeMap, BTreeSet, HashMap, HashSet},
    fs,
    io::{self, BufWriter, Write},
    path::{Path, PathBuf},
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Mutex,
    },
    thread,
    time::Instant,
};

#[derive(Serialize)]
struct Dictionary<'a, Rows> {
    program_id: &'a str,
    dictionary_rows: &'a Rows,
    #[serde(skip_serializing_if = "Option::is_none")]
    xlsx_base64: Option<&'a str>,
    summary: serde_json::Value,
    paragraph_locations: BTreeMap<String, html::Span>,
}

#[derive(Serialize)]
struct GraphPayload<'a> {
    graph: &'a graph::Graph,
}

#[derive(Serialize)]
struct Unit<'a, Rows> {
    #[serde(skip_serializing_if = "Option::is_none")]
    call_graph: Option<GraphPayload<'a>>,
    unit_type: &'static str,
    program_id: &'a str,
    source: &'a str,
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    copybook_sources: BTreeMap<&'a str, String>,
    data_dictionary: Dictionary<'a, Rows>,
}

// A local script works on file:// URLs where browsers restrict JSON fetches.
#[allow(clippy::too_many_arguments)]
fn write_unit(
    mut out: impl Write,
    program: &ProgramAsg,
    source: &str,
    ws_bytes: i64,
    dict: &dictionary::Dictionary<'_>,
    graph: Option<&graph::Graph>,
    dirs: &[PathBuf],
    copybook_warnings: Option<&mut Vec<String>>,
) -> io::Result<()> {
    let id = &program.program_id;
    let copybook_sources = match copybook_warnings {
        Some(warnings) => crate::source::copybooks_with_warnings(program, dirs, warnings),
        None => crate::source::copybooks(program, dirs),
    };
    let unit = Unit {
        call_graph: graph.map(|graph| GraphPayload { graph }),
        unit_type: "program",
        program_id: id,
        source,
        copybook_sources,
        data_dictionary: Dictionary {
            program_id: id,
            dictionary_rows: &dict.fields,
            xlsx_base64: dict.xlsx_base64.as_deref(),
            summary: json!({"ws_bytes": ws_bytes}),
            paragraph_locations: html::paragraph_locations(program),
        },
    };
    write!(
        out,
        "window.__COBOLSCOPE_LOAD_UNIT__({}, ",
        serde_json::to_string(&format!("program:{id}"))?
    )?;
    serde_json::to_writer(&mut out, &unit)?;
    writeln!(out, ");")
}

fn discover(dir: &Path, files: &mut Vec<PathBuf>) -> io::Result<()> {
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
                    ["cbl", "cob", "cobol"]
                        .iter()
                        .any(|x| ext.eq_ignore_ascii_case(x))
                })
        {
            files.push(path);
        }
    }
    Ok(())
}

// Both outputs receive the same generated names and byte streams. Never
// walk an existing directory or use COBOL identifiers as archive paths.
enum Output<'a> {
    Directory(&'a Path),
    Archive(Box<zip::ZipWriter<BufWriter<fs::File>>>),
}

impl<'a> Output<'a> {
    fn create(path: &'a Path, archive: bool) -> io::Result<Self> {
        if archive {
            let file = BufWriter::new(fs::File::create_new(path)?);
            return Ok(Self::Archive(Box::new(zip::ZipWriter::new(file))));
        }
        fs::create_dir(path)?;
        fs::create_dir(path.join("data"))?;
        fs::create_dir(path.join("assets"))?;
        Ok(Self::Directory(path))
    }

    fn file<T>(
        &mut self,
        name: &str,
        write: impl FnOnce(&mut dyn Write) -> io::Result<T>,
    ) -> io::Result<T> {
        match self {
            Self::Directory(root) => {
                let dest = root.join(name);
                if let Some(parent) = dest.parent() {
                    fs::create_dir_all(parent)?;
                }
                let mut file = BufWriter::new(fs::File::create_new(dest)?);
                let result = write(&mut file)?;
                file.flush()?;
                Ok(result)
            }
            Self::Archive(zip) => {
                let options = zip::write::SimpleFileOptions::default()
                    .compression_method(zip::CompressionMethod::Deflated);
                zip.start_file(name, options)?;
                let mut entry = BufWriter::new(zip);
                let result = write(&mut entry)?;
                entry.flush()?;
                Ok(result)
            }
        }
    }

    fn bytes(&mut self, name: &str, bytes: &[u8]) -> io::Result<()> {
        self.file(name, |out| out.write_all(bytes))
    }

    fn finish(self) -> io::Result<()> {
        if let Self::Archive(zip) = self {
            zip.finish()?.flush()?;
        }
        Ok(())
    }
}

pub struct Options<'a> {
    pub parser: &'a ParseOptions,
    pub hide_fillers: bool,
    pub graphs: bool,
    pub archive: bool,
    pub include_xlsx: bool,
    pub cache_dir: Option<&'a Path>,
    pub jobs: usize,
    pub verbose: bool,
    pub clear_cache: bool,
    pub prune_cache: bool,
    pub rules: Option<&'a crate::rules::Rules>,
    pub jcl_paths: &'a [PathBuf],
    pub enable_wasm: bool,
    pub demo_mode: bool,
}

// Keep roster facts separate from the per-run ordinal, URLs and portfolio bindings.
#[derive(Serialize, Deserialize)]
struct Summary {
    id: String,
    paragraphs: usize,
    statements: Option<usize>,
    has_graph: bool,
    callees: BTreeSet<String>,
    #[serde(default)]
    copybooks: BTreeSet<String>,
    warnings: Vec<String>,
}

impl Summary {
    fn manifest(&self, url: &str) -> serde_json::Value {
        let id = &self.id;
        let mut entry = json!({
            "program_id":id,"status":"SUCCESS","has_call_graph":self.has_graph,
            "total_paragraphs":self.paragraphs,
            "artifacts":{"unit_data":url,"source":format!("#program={id}&tab=source"),
                "data_dictionary":format!("#program={id}&tab=data_dictionary")}
        });
        if let Some(count) = self.statements {
            entry["total_statements"] = json!(count);
        }
        if self.has_graph {
            entry["artifacts"]["call_graph"] = json!(format!("#program={id}&tab=call_graph"));
        }
        entry
    }
}

fn render(
    out: &mut dyn Write,
    program: &ProgramAsg,
    source: &str,
    options: &Options<'_>,
    jcl_jobs: &[crate::jcl::JclJob],
    copybook_warnings: Option<&mut Vec<String>>,
) -> io::Result<Summary> {
    let mut resolved = crate::references::resolve(program, options.graphs, options.include_xlsx);
    let graph = options.graphs.then(|| {
        graph::with_access_and_rules(
            program,
            std::mem::take(&mut resolved.by_routine),
            options.rules,
        )
    });
    let mut warnings = std::mem::take(&mut resolved.warnings);
    dictionary::with_dictionary_and_jobs(
        program,
        options.hide_fillers,
        options.include_xlsx,
        &resolved,
        jcl_jobs,
        &mut warnings,
        |dict, bytes, _| {
            write_unit(
                out,
                program,
                source,
                bytes,
                dict,
                graph.as_ref(),
                &options.parser.copybook_dirs,
                copybook_warnings,
            )
        },
    )?;
    Ok(Summary {
        id: program.program_id.clone(),
        warnings,
        paragraphs: program.procedure.paragraphs.len(),
        statements: graph
            .as_ref()
            .map(|g| g.nodes.iter().map(|n| n.statement_count).sum()),
        has_graph: graph.as_ref().is_some_and(|g| !g.nodes.is_empty()),
        callees: graph
            .iter()
            .flat_map(|g| &g.nodes)
            .flat_map(|n| n.external_calls.iter().cloned())
            .collect(),
        copybooks: program
            .source_map
            .entries
            .iter()
            .map(|e| e.source_file.as_str())
            .filter(|&name| name != program.source_map.primary_source_file && !name.is_empty())
            .map(str::to_owned)
            .collect(),
    })
}

enum UnitOutcome {
    Cached {
        summary: Summary,
        script: Vec<u8>,
        slot_path: PathBuf,
        stderr_warnings: Vec<String>,
    },
    Rendered {
        summary: Summary,
        script: Vec<u8>,
        slot_path: Option<PathBuf>,
        cache_error: Option<io::Error>,
        stderr_warnings: Vec<String>,
    },
    ParseFailed {
        error: String,
        stderr_warnings: Vec<String>,
    },
    Fatal(io::Error),
}

fn build_unit(
    path: &Path,
    relative: &Path,
    options: &Options<'_>,
    jcl_jobs: &[crate::jcl::JclJob],
    cache: Option<&cache::Cache<'_>>,
) -> UnitOutcome {
    let mut stderr_warnings = Vec::new();
    let slot =
        cache.and_then(|c| c.fingerprint_with_warnings(path, options.parser, &mut stderr_warnings));
    if let Some(slot) = slot.as_ref() {
        if let Some((summary, script)) = slot.read() {
            return UnitOutcome::Cached {
                summary,
                script,
                slot_path: slot.path().to_path_buf(),
                stderr_warnings,
            };
        }
    }
    let program = match analyze_file(path, options.parser) {
        Ok(program) => program,
        Err(error) => {
            return UnitOutcome::ParseFailed {
                error,
                stderr_warnings,
            }
        }
    };
    let source = match fs::read_to_string(path) {
        Ok(source) => source,
        Err(error) => return UnitOutcome::Fatal(error),
    };
    let mut script = Vec::new();
    let summary = match render(
        &mut script,
        &program,
        &source,
        options,
        jcl_jobs,
        Some(&mut stderr_warnings),
    ) {
        Ok(summary) => summary,
        Err(error) => return UnitOutcome::Fatal(error),
    };
    let (slot_path, cache_error) = if let Some(slot) = slot {
        let recheck = cache
            .and_then(|c| c.fingerprint_with_warnings(path, options.parser, &mut stderr_warnings));
        if recheck.as_ref() != Some(&slot) {
            return UnitOutcome::Fatal(io::Error::other(format!(
                "{}: inputs changed during generation, rerun with stable sources",
                relative.display()
            )));
        }
        (
            Some(slot.path().to_path_buf()),
            slot.store(&summary, &script).err(),
        )
    } else {
        (None, None)
    };
    UnitOutcome::Rendered {
        summary,
        script,
        slot_path,
        cache_error,
        stderr_warnings,
    }
}

fn process_bounded<T, W, C>(
    count: usize,
    workers: usize,
    window: usize,
    work: W,
    mut commit: C,
) -> io::Result<()>
where
    T: Send,
    W: Fn(usize) -> T + Sync,
    C: FnMut(usize, T) -> io::Result<()>,
{
    if count == 0 {
        return Ok(());
    }
    let workers = workers.clamp(1, count);
    let window = window.max(workers).min(count);
    let cancel = AtomicBool::new(false);
    let (work_tx, work_rx) = mpsc::sync_channel::<usize>(window);
    let work_rx = Mutex::new(work_rx);
    thread::scope(|scope| {
        let work_tx = work_tx;
        let (done_tx, done_rx) = mpsc::sync_channel::<Result<(usize, T), ()>>(window);
        for _ in 0..workers {
            let work_rx = &work_rx;
            let done_tx = done_tx.clone();
            let cancel = &cancel;
            let work = &work;
            thread::Builder::new()
                .stack_size(16 * 1024 * 1024)
                .spawn_scoped(scope, move || loop {
                    if cancel.load(Ordering::Acquire) {
                        break;
                    }
                    let next = match work_rx.lock() {
                        Ok(rx) => rx.recv().ok(),
                        Err(_) => None,
                    };
                    let Some(index) = next else { break };
                    if cancel.load(Ordering::Acquire) {
                        break;
                    }
                    match std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| work(index))) {
                        Ok(item) => {
                            if done_tx.send(Ok((index, item))).is_err() {
                                break;
                            }
                        }
                        Err(_) => {
                            cancel.store(true, Ordering::Release);
                            let _ = done_tx.send(Err(()));
                            break;
                        }
                    }
                })?;
        }
        drop(done_tx);
        let result = (|| -> io::Result<()> {
            let mut next_dispatch = 0;
            while next_dispatch < window {
                work_tx
                    .send(next_dispatch)
                    .map_err(|_| io::Error::other("portal worker stopped"))?;
                next_dispatch += 1;
            }
            let mut next_commit = 0;
            let mut pending = BTreeMap::new();
            while next_commit < count {
                let (index, item) = done_rx
                    .recv()
                    .map_err(|_| io::Error::other("portal worker panicked"))?
                    .map_err(|()| io::Error::other("portal worker panicked"))?;
                pending.insert(index, item);
                while let Some(ready) = pending.remove(&next_commit) {
                    commit(next_commit, ready)?;
                    next_commit += 1;
                    if next_dispatch < count {
                        work_tx
                            .send(next_dispatch)
                            .map_err(|_| io::Error::other("portal worker stopped"))?;
                        next_dispatch += 1;
                    }
                }
            }
            Ok(())
        })();
        cancel.store(true, Ordering::Release);
        drop(work_tx);
        drop(done_rx);
        result
    })
}

pub fn generate(input: &Path, output: &Path, options: Options<'_>) -> io::Result<()> {
    let started = Instant::now();
    let mut paths = Vec::new();
    discover(input, &mut paths)?;
    let mut jcl_roots = vec![input.to_path_buf()];
    jcl_roots.extend_from_slice(options.jcl_paths);
    let parsed_jcl = crate::jcl::collect_jobs(&jcl_roots)?;
    let wasm_enabled = options.enable_wasm || options.demo_mode;
    if paths.is_empty() && parsed_jcl.is_empty() && !wasm_enabled {
        return Err(io::Error::other(format!(
            "no COBOL programs or JCL jobs in {}",
            input.display()
        )));
    }
    let mut seen_jobs: HashMap<String, &Path> = HashMap::new();
    for (jcl_path, _, job) in &parsed_jcl {
        let key = job.job_name.to_ascii_uppercase();
        if let Some(prev) = seen_jobs.insert(key, jcl_path) {
            return Err(io::Error::other(format!(
                "duplicate JCL job name {} in {} and {}",
                job.job_name,
                prev.display(),
                jcl_path.display()
            )));
        }
    }
    paths.sort();
    let total = paths.len();
    let jcl_jobs: Vec<crate::jcl::JclJob> = parsed_jcl.iter().map(|(_, _, j)| j.clone()).collect();
    let jcl_digest = (options.include_xlsx && !jcl_jobs.is_empty())
        .then(|| serde_json::to_vec(&jcl_jobs).map(|b| *blake3::hash(&b).as_bytes()))
        .transpose()?;
    let invocations = crate::jcl::program_invocations(&jcl_jobs);
    let cache = options
        .cache_dir
        .map(|dir| cache::Cache::open(dir, &options, jcl_digest))
        .transpose()?;
    let mut hits = 0;
    let mut active_slots = HashSet::new();
    let mut output = Output::create(output, options.archive)?;
    if options.clear_cache {
        if let Some(cache) = &cache {
            let cleared = cache.clear()?;
            if options.verbose {
                eprintln!("Portal cache: cleared {cleared} cached unit(s)");
            }
        }
    }
    let mut programs = Vec::new();
    let mut seen = HashMap::new();
    let mut failures = 0;
    let mut bindings = Vec::new();
    let mut copybook_usage: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    let mut commit = CommitState {
        seen: &mut seen,
        bindings: &mut bindings,
        copybook_usage: &mut copybook_usage,
        programs: &mut programs,
        invocations: &invocations,
    };
    if options.jobs > 1 && paths.len() > 1 {
        let workers = options.jobs.min(paths.len());
        let window = workers.saturating_mul(2);
        process_bounded(
            paths.len(),
            workers,
            window,
            |i| {
                let path = &paths[i];
                let relative = path.strip_prefix(input).unwrap_or(path);
                build_unit(path, relative, &options, &jcl_jobs, cache.as_ref())
            },
            |i, outcome| {
                let path = &paths[i];
                let relative = path.strip_prefix(input).unwrap_or(path);
                let url = format!("data/{i}.js");
                let (summary, status) = match outcome {
                    UnitOutcome::Cached {
                        summary,
                        script,
                        slot_path,
                        stderr_warnings,
                    } => {
                        for warning in stderr_warnings {
                            eprintln!("{warning}");
                        }
                        hits += 1;
                        active_slots.insert(slot_path);
                        output.bytes(&url, &script)?;
                        (summary, "reused")
                    }
                    UnitOutcome::Rendered {
                        summary,
                        script,
                        slot_path,
                        cache_error,
                        stderr_warnings,
                    } => {
                        for warning in stderr_warnings {
                            eprintln!("{warning}");
                        }
                        output.bytes(&url, &script)?;
                        if let Some(path) = slot_path {
                            active_slots.insert(path);
                        }
                        if let Some(e) = cache_error {
                            eprintln!("{}: cache write failed: {e}", relative.display());
                        }
                        (summary, "rebuilt")
                    }
                    UnitOutcome::ParseFailed {
                        error,
                        stderr_warnings,
                    } => {
                        for warning in stderr_warnings {
                            eprintln!("{warning}");
                        }
                        record_failure(
                            &mut failures,
                            commit.seen,
                            commit.programs,
                            relative,
                            error,
                        )?;
                        if options.verbose {
                            let id = relative.to_string_lossy();
                            eprintln!("{}", format_progress(i, total, "failed", &id, relative));
                        }
                        return Ok(());
                    }
                    UnitOutcome::Fatal(error) => return Err(error),
                };
                if options.verbose {
                    eprintln!(
                        "{}",
                        format_progress(i, total, status, &summary.id, relative)
                    );
                }
                record_summary(&mut commit, relative, &url, summary)
            },
        )?;
    } else {
        for (i, path) in paths.iter().enumerate() {
            let relative = path.strip_prefix(input).unwrap_or(path);
            let url = format!("data/{i}.js");
            let prepare = || cache.as_ref().and_then(|c| c.prepare(path, options.parser));
            let slot = prepare();
            let (summary, status) =
                if let Some((summary, script)) = slot.as_ref().and_then(cache::Slot::read) {
                    hits += 1;
                    if let Some(slot) = &slot {
                        active_slots.insert(slot.path().to_path_buf());
                    }
                    output.bytes(&url, &script)?;
                    (summary, "reused")
                } else {
                    let program = match analyze_file(path, options.parser) {
                        Ok(program) => program,
                        Err(error) => {
                            record_failure(
                                &mut failures,
                                commit.seen,
                                commit.programs,
                                relative,
                                error,
                            )?;
                            if options.verbose {
                                let id = relative.to_string_lossy();
                                eprintln!("{}", format_progress(i, total, "failed", &id, relative));
                            }
                            continue;
                        }
                    };
                    let source = fs::read_to_string(path)?;
                    let summary = if let Some(slot) = slot {
                        let mut script = Vec::new();
                        let summary =
                            render(&mut script, &program, &source, &options, &jcl_jobs, None)?;
                        output.bytes(&url, &script)?;
                        // Never persist a result if inputs changed while the parser ran.
                        if prepare().as_ref() != Some(&slot) {
                            return Err(io::Error::other(format!(
                                "{}: inputs changed during generation, rerun with stable sources",
                                relative.display()
                            )));
                        }
                        active_slots.insert(slot.path().to_path_buf());
                        if let Err(e) = slot.store(&summary, &script) {
                            eprintln!("{}: cache write failed: {e}", relative.display());
                        }
                        summary
                    } else {
                        output.file(&url, |out| {
                            render(out, &program, &source, &options, &jcl_jobs, None)
                        })?
                    };
                    (summary, "rebuilt")
                };
            if options.verbose {
                eprintln!(
                    "{}",
                    format_progress(i, total, status, &summary.id, relative)
                );
            }
            record_summary(&mut commit, relative, &url, summary)?;
        }
    }
    let mut job_entries = Vec::with_capacity(parsed_jcl.len());
    for (i, (_, jcl_source, job)) in parsed_jcl.iter().enumerate() {
        let url = format!("data/job_{i}.js");
        let payload = job.unit_payload(jcl_source);
        output.file(&url, |out| {
            write!(
                out,
                "window.__COBOLSCOPE_LOAD_UNIT__({}, ",
                serde_json::to_string(&format!("job:{}", job.job_name))?
            )?;
            serde_json::to_writer(&mut *out, &payload)?;
            writeln!(out, ");")
        })?;
        job_entries.push(json!({
            "job_name": job.job_name,
            "source_file": job.source_file,
            "steps_count": job.steps.len(),
            "programs_executed": job.programs_executed(),
            "artifacts": {
                "unit_data": url,
                "jcl_graph": format!("#job={}&tab=jcl_graph", job.job_name),
                "jcl_steps": format!("#job={}&tab=jcl_steps", job.job_name),
                "source": format!("#job={}&tab=source", job.job_name),
            }
        }));
    }
    if let Some(cache) = &cache {
        let pruned = if options.prune_cache && failures == 0 {
            cache.prune(&active_slots)?
        } else {
            0
        };
        let suffix = if pruned > 0 {
            format!(", {pruned} pruned")
        } else {
            String::new()
        };
        eprintln!(
            "Portal cache: {hits} reused, {} rebuilt, {failures} failed{suffix}",
            paths.len() - hits - failures
        );
    }
    let copybooks_js = if wasm_enabled {
        collect_copybooks_js(options.parser)?
    } else {
        None
    };
    let mut batch_summary = json!({
        "wasm_enabled": wasm_enabled,
        "demo_mode": options.demo_mode,
    });
    if copybooks_js.is_some() {
        batch_summary["copybooks_js"] = json!("data/copybooks.js");
    }
    let manifest = serde_json::to_string(&json!({
        "programs": programs,
        "jobs": job_entries,
        "portfolio": {
            "call_bindings": bindings,
            "copybook_usage": copybook_usage
        },
        "batch_summary": batch_summary
    }))?;
    output.bytes("manifest.json", manifest.as_bytes())?;
    output.bytes(
        "assets/portal.css",
        include_bytes!("../cobolscope/templates/assets/portal.css"),
    )?;
    output.bytes(
        "assets/portal.bundle.js",
        include_bytes!("../cobolscope/templates/assets/portal.bundle.js"),
    )?;
    let vendor = if options.graphs || !job_entries.is_empty() || wasm_enabled {
        output.bytes(
            "assets/vendor.bundle.js",
            include_bytes!("../cobolscope/templates/assets/vendor.bundle.js"),
        )?;
        r#"<script src="assets/vendor.bundle.js"></script>"#
    } else {
        ""
    };
    if wasm_enabled {
        output.bytes(
            "assets/wasm/cobol_rs.js",
            include_bytes!("../cobolscope/templates/assets/wasm/cobol_rs.js"),
        )?;
        output.bytes(
            "assets/wasm/cobol_rs_bg.wasm",
            include_bytes!("../cobolscope/templates/assets/wasm/cobol_rs_bg.wasm"),
        )?;
    }
    let copybooks_tag = if let Some(js) = copybooks_js {
        output.bytes("data/copybooks.js", js.as_bytes())?;
        r#"<script src="data/copybooks.js"></script>"#
    } else {
        ""
    };
    let header = include_str!("../cobolscope/templates/portal/sidebar_header.html.j2");
    let scope_selector = if job_entries.is_empty() {
        String::new()
    } else {
        format!(
            r#"<div class="sidebar-scope-selector" style="padding: 6px 12px 2px 12px;">
          <div class="segmented-control" style="width:100%;">
            <button class="segmented-btn active" id="btn-scope-programs" style="flex:1; text-align:center;">
              Programs ({})
            </button>
            <button class="segmented-btn" id="btn-scope-jobs" style="flex:1; text-align:center;">
              JCL Jobs ({})
            </button>
          </div>
        </div>"#,
            programs.len(),
            job_entries.len()
        )
    };
    let list = include_str!("../cobolscope/templates/portal/sidebar_list.html.j2");
    let viewer = include_str!("../cobolscope/templates/portal/viewer.html.j2");
    let manifest = manifest.replace('<', r"\u003c");
    let index = format!(
        r#"<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CobolScope documentation portal</title>
<link rel="stylesheet" href="assets/portal.css"></head>
<body><main class="portal-main"><div id="viewer-container" style="display:flex;width:100%;height:100%">
{header}{scope_selector}{list}{viewer}</div></main>
<script id="cobolscope-manifest" type="application/json">{manifest}</script>
{copybooks_tag}{vendor}<script src="assets/portal.bundle.js"></script></body></html>"#
    );
    output.bytes("index.html", index.as_bytes())?;
    if wasm_enabled && !options.demo_mode {
        let mut builder_summary = json!({
            "wasm_enabled": true,
            "demo_mode": false,
            "builder_mode": true,
        });
        if !copybooks_tag.is_empty() {
            builder_summary["copybooks_js"] = json!("data/copybooks.js");
        }
        let builder_manifest = serde_json::to_string(&json!({
            "programs": [],
            "jobs": [],
            "portfolio": { "call_bindings": [], "copybook_usage": {} },
            "batch_summary": builder_summary,
        }))?
        .replace('<', r"\u003c");
        let builder_html = format!(
            r#"<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CobolScope — Build Your Own Portal</title>
<link rel="stylesheet" href="assets/portal.css"></head>
<body data-builder-page="true"><main class="portal-main"><section class="portal-content" style="width:100%;">
<div class="content-toolbar"><div class="prog-header-details"><span class="portal-brand-badge">COBOLSCOPE</span><span style="font-size:13px;font-weight:600;color:var(--text-secondary);margin-left:8px;">Build Your Own Portal</span></div><div id="portal-demo-controls" class="portal-demo-controls"></div></div>
<div class="viewer-frame-container"><div class="pane-view" id="single-pane-view"><div id="live-workspace-drawer" class="live-workspace-drawer" style="display:flex;"></div></div></div>
</section></main>
<script id="cobolscope-manifest" type="application/json">{builder_manifest}</script>
{copybooks_tag}{vendor}<script src="assets/portal.bundle.js"></script></body></html>"#
        );
        output.bytes("builder.html", builder_html.as_bytes())?;
    }
    output.finish()?;
    if options.verbose {
        eprintln!(
            "{}",
            format_summary(total, hits, failures, started.elapsed().as_millis())
        );
    }
    if failures > 0 {
        return Err(io::Error::other(format!(
            "{failures} of {} programs failed. See index.html",
            paths.len()
        )));
    }
    Ok(())
}

fn format_progress(index: usize, total: usize, status: &str, id: &str, relative: &Path) -> String {
    format!(
        "[{}/{total}] {status} {id} ({})",
        index + 1,
        relative.display()
    )
}

fn format_summary(total: usize, hits: usize, failures: usize, elapsed_ms: u128) -> String {
    format!(
        "Portal completed: {} ok ({hits} reused), {failures} failed in {elapsed_ms} ms",
        total - failures
    )
}

fn record_failure<'a>(
    failures: &mut usize,
    seen: &mut HashMap<String, &'a Path>,
    programs: &mut Vec<serde_json::Value>,
    relative: &'a Path,
    error: String,
) -> io::Result<()> {
    *failures += 1;
    eprintln!("{}: {error}", relative.display());
    let id = relative.to_string_lossy();
    register(seen, &id, relative)?;
    programs.push(json!({"program_id":id,"status":"FAILED","error":error}));
    Ok(())
}

struct CommitState<'a, 'b> {
    seen: &'b mut HashMap<String, &'a Path>,
    bindings: &'b mut Vec<serde_json::Value>,
    copybook_usage: &'b mut BTreeMap<String, BTreeSet<String>>,
    programs: &'b mut Vec<serde_json::Value>,
    invocations: &'b HashMap<String, Vec<(String, String)>>,
}

fn record_summary<'a>(
    state: &mut CommitState<'a, '_>,
    relative: &'a Path,
    url: &str,
    summary: Summary,
) -> io::Result<()> {
    register(state.seen, &summary.id, relative)?;
    for warning in &summary.warnings {
        eprintln!("{}: {warning}", relative.display());
    }
    for callee in &summary.callees {
        state
            .bindings
            .push(json!({"caller_program":summary.id,"callee_program":callee}));
    }
    for copybook in &summary.copybooks {
        state
            .copybook_usage
            .entry(copybook.clone())
            .or_default()
            .insert(summary.id.clone());
    }
    let mut entry = summary.manifest(url);
    if let Some(invs) = state.invocations.get(&summary.id.to_ascii_uppercase()) {
        let jcl_invs: Vec<serde_json::Value> = invs
            .iter()
            .map(|(job_name, step_name)| json!({"job_name": job_name, "step_name": step_name}))
            .collect();
        entry["jcl_invocations"] = json!(jcl_invs);
    }
    state.programs.push(entry);
    Ok(())
}

fn register<'a>(seen: &mut HashMap<String, &'a Path>, id: &str, path: &'a Path) -> io::Result<()> {
    if let Some(previous) = seen.insert(id.to_ascii_uppercase(), path) {
        return Err(io::Error::other(format!(
            "duplicate program ID {id} in {} and {}",
            previous.display(),
            path.display()
        )));
    }
    Ok(())
}

fn collect_copybooks_js(parser: &ParseOptions) -> io::Result<Option<String>> {
    if parser.copybook_dirs.is_empty() {
        return Ok(None);
    }
    let allowed_exts: Vec<String> = parser
        .copybook_extensions
        .iter()
        .map(|ext| ext.trim_start_matches('.').to_ascii_lowercase())
        .collect();
    let mut copybooks = BTreeMap::new();
    for dir in &parser.copybook_dirs {
        let Ok(entries) = fs::read_dir(dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if !path.is_file() {
                continue;
            }
            let ext = path
                .extension()
                .and_then(|e| e.to_str())
                .map(str::to_ascii_lowercase)
                .unwrap_or_default();
            if !allowed_exts.is_empty() && !allowed_exts.iter().any(|allowed| allowed == &ext) {
                continue;
            }
            let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
                continue;
            };
            if let Ok(text) = fs::read_to_string(&path) {
                copybooks.entry(name.to_owned()).or_insert(text);
            }
        }
    }
    if copybooks.is_empty() {
        return Ok(None);
    }
    let payload = serde_json::to_string(&copybooks)
        .map_err(io::Error::other)?
        .replace('<', r"\u003c");
    Ok(Some(format!(
        "window.__COBOLSCOPE_LOAD_COPYBOOKS__({payload});"
    )))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{
        atomic::{AtomicUsize, Ordering},
        Barrier,
    };

    #[test]
    fn bounded_pool_runs_in_parallel_commits_in_order_and_bounds_window() {
        let barrier = Barrier::new(2);
        let in_flight = AtomicUsize::new(0);
        let max_in_flight = AtomicUsize::new(0);
        let mut committed = Vec::new();
        process_bounded(
            12,
            2,
            4,
            |i| {
                let current = in_flight.fetch_add(1, Ordering::SeqCst) + 1;
                max_in_flight.fetch_max(current, Ordering::SeqCst);
                if i < 2 {
                    barrier.wait();
                }
                // Make even indices finish slower than odd indices to force out-of-order completion.
                if i % 2 == 0 {
                    std::thread::sleep(std::time::Duration::from_millis(5));
                }
                i * 10
            },
            |i, value| {
                in_flight.fetch_sub(1, Ordering::SeqCst);
                assert_eq!(value, i * 10);
                committed.push(i);
                Ok(())
            },
        )
        .unwrap();
        assert_eq!(committed, (0..12).collect::<Vec<_>>());
        assert!(max_in_flight.load(Ordering::SeqCst) >= 2);
        assert!(max_in_flight.load(Ordering::SeqCst) <= 4);
    }

    #[test]
    fn bounded_pool_cancels_remaining_work_on_commit_error() {
        let started = AtomicUsize::new(0);
        let err = process_bounded(
            100,
            2,
            4,
            |i| {
                started.fetch_add(1, Ordering::SeqCst);
                i
            },
            |i, _| {
                if i == 1 {
                    return Err(io::Error::other("duplicate"));
                }
                Ok(())
            },
        )
        .unwrap_err();
        assert!(err.to_string().contains("duplicate"));
        assert!(started.load(Ordering::SeqCst) < 20);
    }

    #[test]
    fn bounded_pool_returns_error_without_deadlock_on_worker_panic() {
        let (tx, rx) = mpsc::channel();
        thread::spawn(move || {
            let result = process_bounded(
                4,
                2,
                4,
                |i| {
                    if i == 0 {
                        panic!("simulated worker panic");
                    }
                    i
                },
                |_, _| Ok(()),
            );
            let _ = tx.send(result);
        });
        let result = rx
            .recv_timeout(std::time::Duration::from_secs(2))
            .expect("process_bounded deadlocked on worker panic");
        assert!(result.unwrap_err().to_string().contains("panicked"));
    }

    #[test]
    fn parallel_worker_collects_copybook_warnings_for_ordered_commit() {
        let root = test_temp_dir("copybook-warn");
        let src = root.join("src");
        fs::create_dir(&src).unwrap();
        fs::write(
            src.join("A.cbl"),
            "       IDENTIFICATION DIVISION.\n\
             \x20      PROGRAM-ID. WARNA.\n\
             \x20      DATA DIVISION.\n\
             \x20      WORKING-STORAGE SECTION.\n\
             \x20      COPY SHARED.\n\
             \x20      PROCEDURE DIVISION.\n\
             \x20          GOBACK.\n",
        )
        .unwrap();
        let mut resolver = cobol_rs::MemoryCopybookResolver::new();
        resolver.insert("SHARED", "SHARED.cpy", "       01 WS-X PIC X.\n");
        let parser = ParseOptions {
            copybook_resolver: Some(std::sync::Arc::new(resolver)),
            ..Default::default()
        };
        let options = Options {
            parser: &parser,
            hide_fillers: false,
            graphs: false,
            archive: false,
            include_xlsx: false,
            cache_dir: None,
            jobs: 2,
            verbose: false,
            clear_cache: false,
            prune_cache: false,
            rules: None,
            jcl_paths: &[],
            enable_wasm: false,
            demo_mode: false,
        };
        let outcome = build_unit(&src.join("A.cbl"), Path::new("A.cbl"), &options, &[], None);
        match outcome {
            UnitOutcome::Rendered {
                stderr_warnings, ..
            } => {
                assert_eq!(stderr_warnings.len(), 1);
                assert!(stderr_warnings[0].contains("copybook source unavailable or ambiguous"));
            }
            _ => panic!("expected Rendered outcome"),
        }
        let _ = fs::remove_dir_all(&root);
    }

    fn snapshot_dir(root: &Path) -> BTreeMap<PathBuf, Vec<u8>> {
        fn walk(base: &Path, dir: &Path, out: &mut BTreeMap<PathBuf, Vec<u8>>) {
            for entry in fs::read_dir(dir).unwrap() {
                let entry = entry.unwrap();
                let path = entry.path();
                if entry.file_type().unwrap().is_dir() {
                    walk(base, &path, out);
                } else {
                    let rel = path.strip_prefix(base).unwrap().to_path_buf();
                    out.insert(rel, fs::read(&path).unwrap());
                }
            }
        }
        let mut out = BTreeMap::new();
        walk(root, root, &mut out);
        out
    }

    fn test_temp_dir(label: &str) -> PathBuf {
        use std::sync::atomic::AtomicU64;
        static NEXT_DIR: AtomicU64 = AtomicU64::new(0);
        let dir = std::env::temp_dir().join(format!(
            "cobolscope-portal-{label}-{}-{}",
            std::process::id(),
            NEXT_DIR.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn sample_program(id: &str, callee: Option<&str>) -> String {
        let call = callee.map_or(String::new(), |c| format!("           CALL '{c}'.\n"));
        format!(
            "       IDENTIFICATION DIVISION.\n\
             \x20      PROGRAM-ID. {id}.\n\
             \x20      DATA DIVISION.\n\
             \x20      WORKING-STORAGE SECTION.\n\
             \x20      01 WS-VAL PIC X(4).\n\
             \x20      PROCEDURE DIVISION.\n\
             \x20      MAIN-PARA.\n\
             {call}\
             \x20          GOBACK.\n"
        )
    }

    #[test]
    fn parallel_portal_matches_sequential_for_dir_zip_failures_and_cache() {
        let root = test_temp_dir("parity");
        let src = root.join("src");
        fs::create_dir(&src).unwrap();
        fs::write(src.join("A.cbl"), sample_program("PROGA", Some("PROGB"))).unwrap();
        fs::write(src.join("B.cbl"), sample_program("PROGB", Some("PROGC"))).unwrap();
        fs::write(src.join("C.cbl"), sample_program("PROGC", None)).unwrap();
        fs::write(src.join("D.cbl"), sample_program("PROGD", Some("PROGA"))).unwrap();
        fs::write(
            src.join("E.cbl"),
            "       IDENTIFICATION DIVISION.\n       BAD SYNTAX.\n",
        )
        .unwrap();

        let parser = ParseOptions::default();
        let run_dir = |name: &str, jobs: usize, cache: Option<&Path>| {
            let out = root.join(name);
            let res = generate(
                &src,
                &out,
                Options {
                    parser: &parser,
                    hide_fillers: false,
                    graphs: true,
                    archive: false,
                    include_xlsx: false,
                    cache_dir: cache,
                    jobs,
                    verbose: false,
                    clear_cache: false,
                    prune_cache: false,
                    rules: None,
                    jcl_paths: &[],
                    enable_wasm: false,
                    demo_mode: false,
                },
            );
            (out, res)
        };

        let (seq_dir, seq_err) = run_dir("seq", 1, None);
        let (par_dir, par_err) = run_dir("par", 4, None);
        let (over_dir, over_err) = run_dir("over", 16, None);
        assert_eq!(
            seq_err.unwrap_err().to_string(),
            par_err.unwrap_err().to_string()
        );
        assert_eq!(
            snapshot_dir(&seq_dir),
            snapshot_dir(&par_dir),
            "parallel dir output must match sequential byte-for-byte"
        );
        assert_eq!(
            snapshot_dir(&seq_dir),
            snapshot_dir(&over_dir),
            "jobs > file count must match sequential byte-for-byte"
        );
        assert!(over_err.is_err());

        // Cold and warm cache with parallel workers must match sequential byte-for-byte.
        let cache = root.join("cache");
        let (cold_dir, cold_err) = run_dir("cold", 4, Some(&cache));
        let (warm_dir, warm_err) = run_dir("warm", 4, Some(&cache));
        assert!(cold_err.is_err());
        assert!(warm_err.is_err());
        assert_eq!(snapshot_dir(&seq_dir), snapshot_dir(&cold_dir));
        assert_eq!(snapshot_dir(&seq_dir), snapshot_dir(&warm_dir));

        // ZIP output must match byte-for-byte.
        let seq_zip = root.join("seq.zip");
        let par_zip = root.join("par.zip");
        let _ = generate(
            &src,
            &seq_zip,
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: true,
                archive: true,
                include_xlsx: false,
                cache_dir: None,
                jobs: 1,
                verbose: false,
                clear_cache: false,
                prune_cache: false,
                rules: None,
                jcl_paths: &[],
                enable_wasm: false,
                demo_mode: false,
            },
        );
        let _ = generate(
            &src,
            &par_zip,
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: true,
                archive: true,
                include_xlsx: false,
                cache_dir: None,
                jobs: 4,
                verbose: false,
                clear_cache: false,
                prune_cache: false,
                rules: None,
                jcl_paths: &[],
                enable_wasm: false,
                demo_mode: false,
            },
        );
        assert_eq!(fs::read(&seq_zip).unwrap(), fs::read(&par_zip).unwrap());

        // Duplicate program IDs fail deterministically on the same pair.
        fs::write(src.join("F.cbl"), sample_program("PROGA", None)).unwrap();
        let (_, seq_dup) = run_dir("seq-dup", 1, None);
        let (_, par_dup) = run_dir("par-dup", 4, None);
        assert_eq!(
            seq_dup.unwrap_err().to_string(),
            par_dup.unwrap_err().to_string()
        );

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn clear_cache_removes_only_unit_files_before_build() {
        let root = test_temp_dir("clear-cache");
        let src = root.join("src");
        let cache = root.join("cache");
        fs::create_dir(&src).unwrap();
        fs::create_dir(&cache).unwrap();
        fs::write(src.join("A.cbl"), sample_program("PROGA", None)).unwrap();
        let stale = cache.join("stale.unit");
        let keep = cache.join("keep.txt");
        fs::write(&stale, b"old").unwrap();
        fs::write(&keep, b"do not touch").unwrap();

        let parser = ParseOptions::default();
        generate(
            &src,
            &root.join("out"),
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: false,
                archive: false,
                include_xlsx: false,
                cache_dir: Some(&cache),
                jobs: 1,
                verbose: false,
                clear_cache: true,
                prune_cache: false,
                rules: None,
                jcl_paths: &[],
                enable_wasm: false,
                demo_mode: false,
            },
        )
        .unwrap();

        assert!(!stale.exists(), "stale .unit file should be removed");
        assert_eq!(fs::read(&keep).unwrap(), b"do not touch");
        let units: Vec<_> = fs::read_dir(&cache)
            .unwrap()
            .filter_map(|e| e.ok())
            .filter(|e| e.path().extension().is_some_and(|x| x == "unit"))
            .collect();
        assert_eq!(units.len(), 1);
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn clear_cache_preserves_cache_when_output_already_exists() {
        let root = test_temp_dir("clear-existing-out");
        let src = root.join("src");
        let cache = root.join("cache");
        let existing_out = root.join("existing");
        fs::create_dir(&src).unwrap();
        fs::create_dir(&cache).unwrap();
        fs::create_dir(&existing_out).unwrap();
        fs::write(src.join("A.cbl"), sample_program("PROGA", None)).unwrap();
        let cached = cache.join("existing.unit");
        fs::write(&cached, b"keep-me").unwrap();

        let parser = ParseOptions::default();
        let err = generate(
            &src,
            &existing_out,
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: false,
                archive: false,
                include_xlsx: false,
                cache_dir: Some(&cache),
                jobs: 1,
                verbose: false,
                clear_cache: true,
                prune_cache: false,
                rules: None,
                jcl_paths: &[],
                enable_wasm: false,
                demo_mode: false,
            },
        );
        assert!(err.is_err());
        assert!(
            cached.exists(),
            "--clear-cache must not wipe cache if output path already exists"
        );
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn prune_cache_removes_only_orphaned_unit_files_for_sequential_and_parallel() {
        for jobs in [1, 2] {
            let root = test_temp_dir(&format!("prune-j{jobs}"));
            let src = root.join("src");
            let cache = root.join("cache");
            fs::create_dir(&src).unwrap();
            fs::write(src.join("A.cbl"), sample_program("PROGA", None)).unwrap();
            fs::write(src.join("B.cbl"), sample_program("PROGB", None)).unwrap();
            let parser = ParseOptions::default();

            generate(
                &src,
                &root.join("out1"),
                Options {
                    parser: &parser,
                    hide_fillers: false,
                    graphs: false,
                    archive: false,
                    include_xlsx: false,
                    cache_dir: Some(&cache),
                    jobs,
                    verbose: false,
                    clear_cache: false,
                    prune_cache: false,
                    rules: None,
                    jcl_paths: &[],
                    enable_wasm: false,
                    demo_mode: false,
                },
            )
            .unwrap();
            let keep = cache.join("notes.txt");
            fs::write(&keep, b"preserve").unwrap();
            // Remove B.cbl so its .unit becomes orphaned.
            fs::remove_file(src.join("B.cbl")).unwrap();

            generate(
                &src,
                &root.join("out2"),
                Options {
                    parser: &parser,
                    hide_fillers: false,
                    graphs: false,
                    archive: false,
                    include_xlsx: false,
                    cache_dir: Some(&cache),
                    jobs,
                    verbose: false,
                    clear_cache: false,
                    prune_cache: true,
                    rules: None,
                    jcl_paths: &[],
                    enable_wasm: false,
                    demo_mode: false,
                },
            )
            .unwrap();

            let units: Vec<_> = fs::read_dir(&cache)
                .unwrap()
                .filter_map(|e| e.ok())
                .filter(|e| e.path().extension().is_some_and(|x| x == "unit"))
                .collect();
            assert_eq!(units.len(), 1, "jobs={jobs}: orphan .unit should be pruned");
            assert_eq!(fs::read(&keep).unwrap(), b"preserve");
            let _ = fs::remove_dir_all(&root);
        }
    }

    #[test]
    fn prune_cache_skips_deletion_when_any_program_fails() {
        let root = test_temp_dir("prune-fail");
        let src = root.join("src");
        let cache = root.join("cache");
        fs::create_dir(&src).unwrap();
        fs::write(src.join("A.cbl"), sample_program("PROGA", None)).unwrap();
        fs::write(src.join("B.cbl"), sample_program("PROGB", None)).unwrap();
        let parser = ParseOptions::default();

        generate(
            &src,
            &root.join("out1"),
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: false,
                archive: false,
                include_xlsx: false,
                cache_dir: Some(&cache),
                jobs: 2,
                verbose: false,
                clear_cache: false,
                prune_cache: false,
                rules: None,
                jcl_paths: &[],
                enable_wasm: false,
                demo_mode: false,
            },
        )
        .unwrap();

        // Break B.cbl so this run has a failure; prune must not delete B's cached .unit.
        fs::write(
            src.join("B.cbl"),
            "       IDENTIFICATION DIVISION.\n       BAD SYNTAX.\n",
        )
        .unwrap();
        let err = generate(
            &src,
            &root.join("out2"),
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: false,
                archive: false,
                include_xlsx: false,
                cache_dir: Some(&cache),
                jobs: 2,
                verbose: false,
                clear_cache: false,
                prune_cache: true,
                rules: None,
                jcl_paths: &[],
                enable_wasm: false,
                demo_mode: false,
            },
        );
        assert!(err.is_err());

        let units: Vec<_> = fs::read_dir(&cache)
            .unwrap()
            .filter_map(|e| e.ok())
            .filter(|e| e.path().extension().is_some_and(|x| x == "unit"))
            .collect();
        assert_eq!(units.len(), 2, "failed build must not prune cache entries");
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn verbose_progress_and_summary_lines_are_ordered_and_clear() {
        assert_eq!(
            format_progress(0, 3, "rebuilt", "PROGA", Path::new("A.cbl")),
            "[1/3] rebuilt PROGA (A.cbl)"
        );
        assert_eq!(
            format_progress(1, 3, "reused", "PROGB", Path::new("B.cbl")),
            "[2/3] reused PROGB (B.cbl)"
        );
        assert_eq!(
            format_progress(2, 3, "failed", "C.cbl", Path::new("C.cbl")),
            "[3/3] failed C.cbl (C.cbl)"
        );
        assert_eq!(
            format_summary(3, 1, 1, 42),
            "Portal completed: 2 ok (1 reused), 1 failed in 42 ms"
        );
    }

    #[test]
    fn portal_manifest_records_shared_copybook_usage_index() {
        let root = test_temp_dir("copybook-usage");
        let src = root.join("src");
        let copy = root.join("copy");
        fs::create_dir(&src).unwrap();
        fs::create_dir(&copy).unwrap();
        fs::write(copy.join("SHARED.cpy"), "       01 WS-SHARED PIC X(5).\n").unwrap();
        fs::write(copy.join("ONLYA.cpy"), "       01 WS-ONLYA PIC X(2).\n").unwrap();
        fs::write(
            src.join("A.cbl"),
            "       IDENTIFICATION DIVISION.\n\
             \x20      PROGRAM-ID. PROGA.\n\
             \x20      DATA DIVISION.\n\
             \x20      WORKING-STORAGE SECTION.\n\
             \x20      COPY SHARED.\n\
             \x20      COPY ONLYA.\n\
             \x20      PROCEDURE DIVISION.\n\
             \x20          GOBACK.\n",
        )
        .unwrap();
        fs::write(
            src.join("B.cbl"),
            "       IDENTIFICATION DIVISION.\n\
             \x20      PROGRAM-ID. PROGB.\n\
             \x20      DATA DIVISION.\n\
             \x20      WORKING-STORAGE SECTION.\n\
             \x20      COPY SHARED.\n\
             \x20      PROCEDURE DIVISION.\n\
             \x20          GOBACK.\n",
        )
        .unwrap();

        let parser = ParseOptions {
            copybook_dirs: vec![copy],
            ..Default::default()
        };
        let out = root.join("out");
        generate(
            &src,
            &out,
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: false,
                archive: false,
                include_xlsx: false,
                cache_dir: None,
                jobs: 2,
                verbose: false,
                clear_cache: false,
                prune_cache: false,
                rules: None,
                jcl_paths: &[],
                enable_wasm: false,
                demo_mode: false,
            },
        )
        .unwrap();

        let manifest: serde_json::Value =
            serde_json::from_slice(&fs::read(out.join("manifest.json")).unwrap()).unwrap();
        assert_eq!(
            manifest["portfolio"]["copybook_usage"],
            json!({
                "ONLYA.cpy": ["PROGA"],
                "SHARED.cpy": ["PROGA", "PROGB"],
            })
        );
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn portal_reuses_cache_with_jcl_and_xlsx_and_rejects_duplicate_jobs_before_output() {
        let root = std::env::temp_dir().join(format!(
            "cobolscope-jcl-cache-{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map_or(0, |d| d.as_nanos())
        ));
        let _ = fs::remove_dir_all(&root);
        let src = root.join("src");
        let cache = root.join("cache");
        fs::create_dir_all(&src).unwrap();
        fs::write(
            src.join("P.cbl"),
            "       IDENTIFICATION DIVISION.\n\
             \x20      PROGRAM-ID. PROGA.\n\
             \x20      PROCEDURE DIVISION.\n\
             \x20          GOBACK.\n",
        )
        .unwrap();
        let jcl1 = src.join("J1.jcl");
        fs::write(
            &jcl1,
            "//NIGHTLY JOB (ACCT),CLASS=A,MSGCLASS=X,NOTIFY=USER1,REGION=0M\n\
             //S1 EXEC PGM=PROGA\n",
        )
        .unwrap();
        let parser = ParseOptions::default();
        let jcl_arg = vec![src.join("..").join("src").join("J1.jcl")];

        let opts = |cache_dir| Options {
            parser: &parser,
            hide_fillers: false,
            graphs: false,
            archive: false,
            include_xlsx: true,
            cache_dir,
            jobs: 1,
            verbose: false,
            clear_cache: false,
            prune_cache: false,
            rules: None,
            jcl_paths: &jcl_arg,
            enable_wasm: false,
            demo_mode: false,
        };

        let unit_count = || {
            fs::read_dir(&cache)
                .unwrap()
                .filter_map(Result::ok)
                .filter(|e| e.path().extension().and_then(|s| s.to_str()) == Some("unit"))
                .count()
        };

        let out1 = root.join("out1");
        generate(&src, &out1, opts(Some(&cache))).unwrap();
        let m1: serde_json::Value =
            serde_json::from_slice(&fs::read(out1.join("manifest.json")).unwrap()).unwrap();
        assert_eq!(m1["jobs"].as_array().unwrap().len(), 1);
        assert_eq!(unit_count(), 1);

        let out2 = root.join("out2");
        generate(&src, &out2, opts(Some(&cache))).unwrap();
        assert_eq!(unit_count(), 1);
        assert_eq!(
            fs::read(out1.join("data/0.js")).unwrap(),
            fs::read(out2.join("data/0.js")).unwrap()
        );

        // Distinct files sharing the same job_name must fail before creating out3.
        fs::write(
            src.join("J2.jcl"),
            "//NIGHTLY JOB (ACCT),CLASS=B\n//S1 EXEC PGM=PROGA\n",
        )
        .unwrap();
        let out3 = root.join("out3");
        let err = generate(&src, &out3, opts(None)).unwrap_err();
        assert!(err.to_string().contains("duplicate JCL job name"));
        assert!(!out3.exists());
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn demo_mode_allows_empty_dir_and_emits_wasm_and_copybooks() {
        let root = test_temp_dir("demo-empty");
        let empty_src = root.join("empty");
        let copy = root.join("copy");
        let out = root.join("out");
        fs::create_dir_all(&empty_src).unwrap();
        fs::create_dir_all(&copy).unwrap();
        fs::write(copy.join("ACCT.cpy"), "       01 ACCT-ID PIC X(8).\n").unwrap();

        let parser = ParseOptions {
            copybook_dirs: vec![copy],
            ..Default::default()
        };
        generate(
            &empty_src,
            &out,
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: false,
                archive: false,
                include_xlsx: false,
                cache_dir: None,
                jobs: 1,
                verbose: false,
                clear_cache: false,
                prune_cache: false,
                rules: None,
                jcl_paths: &[],
                enable_wasm: true,
                demo_mode: true,
            },
        )
        .unwrap();

        assert!(out.join("assets/wasm/cobol_rs.js").is_file());
        assert!(out.join("assets/wasm/cobol_rs_bg.wasm").is_file());
        assert!(out.join("assets/vendor.bundle.js").is_file());
        assert!(!out.join("builder.html").exists());
        let copybooks_js = fs::read_to_string(out.join("data/copybooks.js")).unwrap();
        assert!(copybooks_js.contains("window.__COBOLSCOPE_LOAD_COPYBOOKS__("));
        assert!(copybooks_js.contains("ACCT.cpy"));

        let manifest: serde_json::Value =
            serde_json::from_str(&fs::read_to_string(out.join("manifest.json")).unwrap()).unwrap();
        assert_eq!(manifest["programs"].as_array().unwrap().len(), 0);
        assert_eq!(manifest["batch_summary"]["wasm_enabled"], true);
        assert_eq!(manifest["batch_summary"]["demo_mode"], true);
        assert_eq!(
            manifest["batch_summary"]["copybooks_js"],
            "data/copybooks.js"
        );

        let index_html = fs::read_to_string(out.join("index.html")).unwrap();
        assert!(index_html.contains(r#"<script src="data/copybooks.js"></script>"#));
        assert!(index_html.contains(r#"<script src="assets/vendor.bundle.js"></script>"#));

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn default_portal_omits_wasm_assets_and_rejects_empty_dir() {
        let root = test_temp_dir("default-empty");
        let empty_src = root.join("empty");
        let out = root.join("out");
        fs::create_dir_all(&empty_src).unwrap();
        let parser = ParseOptions::default();
        let err = generate(
            &empty_src,
            &out,
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: false,
                archive: false,
                include_xlsx: false,
                cache_dir: None,
                jobs: 1,
                verbose: false,
                clear_cache: false,
                prune_cache: false,
                rules: None,
                jcl_paths: &[],
                enable_wasm: false,
                demo_mode: false,
            },
        )
        .unwrap_err();
        assert!(err.to_string().contains("no COBOL programs or JCL jobs"));
        assert!(!out.exists());
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn enable_wasm_without_demo_emits_dedicated_builder_html() {
        let root = test_temp_dir("enable-wasm-builder");
        let empty_src = root.join("empty");
        let out = root.join("out");
        fs::create_dir_all(&empty_src).unwrap();
        let parser = ParseOptions::default();
        generate(
            &empty_src,
            &out,
            Options {
                parser: &parser,
                hide_fillers: false,
                graphs: false,
                archive: false,
                include_xlsx: false,
                cache_dir: None,
                jobs: 1,
                verbose: false,
                clear_cache: false,
                prune_cache: false,
                rules: None,
                jcl_paths: &[],
                enable_wasm: true,
                demo_mode: false,
            },
        )
        .unwrap();

        let builder = fs::read_to_string(out.join("builder.html")).unwrap();
        assert!(builder.contains(r#""builder_mode":true"#));
        assert!(builder.contains(r#""wasm_enabled":true"#));
        assert!(builder.contains(r#""demo_mode":false"#));
        let _ = fs::remove_dir_all(&root);
    }
}
