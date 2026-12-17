#![forbid(unsafe_code)]
mod dictionary;
mod graph;
mod html;
mod jcl;
mod portal;
mod references;
mod rules;
mod source;

use clap::Parser;
use cobol_rs::{analyze_file, ParseOptions, SourceFormat};
use std::{
    fs,
    io::{BufWriter, Write},
    num::NonZeroUsize,
    path::{Path, PathBuf},
    process::ExitCode,
};

#[derive(Clone, Copy, clap::ValueEnum)]
enum GraphFormat {
    Json,
    Dot,
}

#[derive(Clone, Copy, clap::ValueEnum)]
enum DictionaryFormat {
    Json,
    Html,
    Csv,
    Xlsx,
    #[value(alias = "record_csv")]
    RecordCsv,
    Copybook,
    #[value(alias = "md")]
    Markdown,
}

/// Export a COBOL dictionary or a team portal. HTML and portal exports include source code.
#[derive(Parser)]
#[command(version)]
struct Cli {
    source: PathBuf,
    #[arg(short, long)]
    output: PathBuf,
    #[arg(short = 'I', long = "copybook-dir")]
    includes: Vec<PathBuf>,
    #[arg(long = "copybook-ext")]
    extensions: Vec<String>,
    #[arg(short, long, default_value = "FIXED", value_parser = SourceFormat::from_arg)]
    format: SourceFormat,
    #[arg(long)]
    ignore_syntax_errors: bool,
    #[arg(long)]
    hide_fillers: bool,
    /// Embed an Excel download in HTML dictionaries or portal units.
    #[arg(long)]
    include_xlsx: bool,
    #[arg(long, required_unless_present_any = ["portal","graph"], conflicts_with_all = ["portal","graph"])]
    dict: bool,
    /// Recursively build an offline portal in a new directory or with --zip.
    #[arg(long, conflicts_with = "dict_format")]
    portal: bool,
    /// Write a self-contained ZIP file instead of a portal directory.
    #[arg(long, requires = "portal", conflicts_with = "dict")]
    zip: bool,
    /// Export a procedure graph or include graphs in a portal.
    #[arg(long, conflicts_with = "dict_format")]
    graph: bool,
    #[arg(
        long,
        requires = "graph",
        conflicts_with_all = ["portal", "dict"],
        value_enum,
        default_value = "json"
    )]
    graph_format: GraphFormat,
    #[arg(long, default_value = "json", value_enum)]
    dict_format: DictionaryFormat,
    /// Reuse generated portal units in a private directory outside the published site.
    #[arg(long, requires = "portal", conflicts_with = "dict")]
    cache_dir: Option<PathBuf>,
    /// Bypass both reads and writes, even when --cache-dir is set.
    #[arg(long)]
    no_cache: bool,
    /// Number of parallel worker threads for portal generation (default: 1).
    #[arg(short = 'j', long, requires = "portal", conflicts_with = "dict")]
    jobs: Option<NonZeroUsize>,
    /// Print ordered per-program progress and elapsed time to stderr.
    #[arg(short = 'v', long)]
    verbose: bool,
    /// Remove existing .unit files in --cache-dir before portal generation.
    #[arg(long, requires = "cache_dir", conflicts_with = "no_cache")]
    clear_cache: bool,
    /// Remove orphaned .unit files in --cache-dir after a successful portal build.
    #[arg(long, requires = "cache_dir", conflicts_with = "no_cache")]
    prune_cache: bool,
    /// Path to declarative YAML rules file governing terminal/abend graph analysis.
    #[arg(short = 'r', long, requires = "graph", conflicts_with = "dict")]
    rules: Option<PathBuf>,
    /// JCL file or directory for dataset (DSN) bindings in record exports and portals (repeatable).
    #[arg(short = 'J', long = "jcl", value_name = "PATH")]
    jcl_paths: Vec<PathBuf>,
    /// Bundle opt-in browser WASM live workspace assets into generated portals.
    #[arg(long, requires = "portal", conflicts_with = "dict")]
    enable_wasm: bool,
    /// Enable interactive public demo toolbar in generated portals (implies --enable-wasm).
    #[arg(long, requires = "portal", conflicts_with = "dict")]
    demo: bool,
}

fn file_url(path: &Path) -> String {
    let abs = std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf());
    let raw = abs.to_string_lossy().replace('\\', "/");
    let clean = raw.strip_prefix("//?/").unwrap_or(&raw);
    let encoded = clean.replace(' ', "%20");
    if encoded.starts_with('/') {
        format!("file://{encoded}")
    } else {
        format!("file:///{encoded}")
    }
}

fn run(cli: Cli) -> Result<(), String> {
    let mut options = ParseOptions {
        format: cli.format,
        copybook_dirs: cli.includes,
        ignore_syntax_errors: cli.ignore_syntax_errors,
        ..Default::default()
    };
    if !cli.extensions.is_empty() {
        options.copybook_extensions = cli.extensions;
    }
    if cli.include_xlsx && !cli.portal && !matches!(cli.dict_format, DictionaryFormat::Html) {
        return Err("--include-xlsx requires --portal or --dict --dict-format html".into());
    }
    let loaded_rules = cli
        .rules
        .as_deref()
        .map(rules::Rules::from_file)
        .transpose()
        .map_err(|e| e.to_string())?;
    if cli.portal {
        portal::generate(
            &cli.source,
            &cli.output,
            portal::Options {
                parser: &options,
                hide_fillers: cli.hide_fillers,
                graphs: cli.graph,
                archive: cli.zip,
                include_xlsx: cli.include_xlsx,
                cache_dir: cli.cache_dir.as_deref().filter(|_| !cli.no_cache),
                jobs: cli.jobs.map_or(1, NonZeroUsize::get),
                verbose: cli.verbose,
                clear_cache: cli.clear_cache,
                prune_cache: cli.prune_cache,
                rules: loaded_rules.as_ref(),
                jcl_paths: &cli.jcl_paths,
                enable_wasm: cli.enable_wasm || cli.demo,
                demo_mode: cli.demo,
            },
        )
        .map_err(|e| format!("{}: {e}", cli.output.display()))?;
        if cli.zip {
            let abs = std::path::absolute(&cli.output).unwrap_or_else(|_| cli.output.clone());
            println!("Portal ZIP written -> {}", abs.display());
        } else {
            println!(
                "Portal ready -> {}",
                file_url(&cli.output.join("index.html"))
            );
        }
        return Ok(());
    }
    let output_error = |e: std::io::Error| format!("{}: {e}", cli.output.display());
    if cli.graph && jcl::is_jcl_file(&cli.source) {
        if !matches!(cli.graph_format, GraphFormat::Json) {
            return Err("JCL --graph export supports JSON format only".into());
        }
        let job =
            jcl::parse_file(&cli.source).map_err(|e| format!("{}: {e}", cli.source.display()))?;
        let mut out = BufWriter::new(fs::File::create_new(&cli.output).map_err(output_error)?);
        serde_json::to_writer_pretty(&mut out, &job)
            .map_err(std::io::Error::from)
            .map_err(output_error)?;
        out.flush().map_err(output_error)?;
        let abs = std::path::absolute(&cli.output).unwrap_or_else(|_| cli.output.clone());
        println!("JCL graph written ({}) -> {}", job.job_name, abs.display());
        return Ok(());
    }
    let jcl_jobs: Vec<jcl::JclJob> = if cli.jcl_paths.is_empty() {
        Vec::new()
    } else {
        jcl::collect_jobs(&cli.jcl_paths)
            .map_err(|e| format!("JCL load failed: {e}"))?
            .into_iter()
            .map(|(_, _, job)| job)
            .collect()
    };
    let program = analyze_file(&cli.source, &options)
        .map_err(|e| format!("{}: {e}", cli.source.display()))?;
    let source = if cli.graph {
        None
    } else {
        Some(
            fs::read_to_string(&cli.source)
                .map_err(|e| format!("{}: {e}", cli.source.display()))?,
        )
    };
    let mut out = BufWriter::new(fs::File::create_new(&cli.output).map_err(output_error)?);
    if let Some(source) = source {
        dictionary::write_with_jobs(
            &program,
            &source,
            cli.hide_fillers,
            cli.dict_format,
            cli.include_xlsx,
            &options.copybook_dirs,
            &jcl_jobs,
            &mut out,
        )
        .map_err(|e| format!("{}: {e}", cli.output.display()))?;
    } else {
        let graph = graph::build_with_rules(&program, loaded_rules.as_ref());
        match cli.graph_format {
            GraphFormat::Json => {
                serde_json::to_writer_pretty(&mut out, &graph).map_err(std::io::Error::from)
            }
            GraphFormat::Dot => graph::write_dot(&mut out, &graph),
        }
        .map_err(output_error)?;
    }
    out.flush().map_err(output_error)?;
    if cli.graph {
        let fmt = match cli.graph_format {
            GraphFormat::Json => "JSON",
            GraphFormat::Dot => "DOT",
        };
        let abs = std::path::absolute(&cli.output).unwrap_or_else(|_| cli.output.clone());
        println!(
            "Graph written ({}, {fmt}) -> {}",
            program.program_id,
            abs.display()
        );
    } else if matches!(cli.dict_format, DictionaryFormat::Html) {
        let extra = if cli.include_xlsx {
            ", with Excel download"
        } else {
            ""
        };
        println!(
            "HTML dictionary written ({}{extra}) -> {}",
            program.program_id,
            file_url(&cli.output)
        );
    } else {
        let fmt = match cli.dict_format {
            DictionaryFormat::Json => "JSON",
            DictionaryFormat::Html => unreachable!(),
            DictionaryFormat::Csv => "CSV",
            DictionaryFormat::Xlsx => "Excel",
            DictionaryFormat::RecordCsv => "Record CSV",
            DictionaryFormat::Copybook => "Copybook",
            DictionaryFormat::Markdown => "Markdown",
        };
        let abs = std::path::absolute(&cli.output).unwrap_or_else(|_| cli.output.clone());
        println!(
            "{fmt} dictionary written ({}) -> {}",
            program.program_id,
            abs.display()
        );
    }
    Ok(())
}

fn main() -> ExitCode {
    match run(Cli::parse()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("cobolscope: {error}");
            ExitCode::FAILURE
        }
    }
}

#[test]
fn dictionary_rejects_unrelated_output_options() {
    for extra in [
        vec!["--zip"],
        vec!["--graph-format", "dot"],
        vec!["--jobs", "2"],
    ] {
        let args = ["cobolscope", "in.cbl", "--dict", "-o", "out"];
        assert!(Cli::try_parse_from(args.into_iter().chain(extra)).is_err());
    }
}

#[test]
fn portal_jobs_flag_defaults_to_one_and_rejects_zero() {
    let default_cli = Cli::try_parse_from(["cobolscope", "in", "--portal", "-o", "out"]).unwrap();
    assert_eq!(default_cli.jobs.map_or(1, std::num::NonZeroUsize::get), 1);
    let parallel_cli =
        Cli::try_parse_from(["cobolscope", "in", "--portal", "-j", "4", "-o", "out"]).unwrap();
    assert_eq!(parallel_cli.jobs.map_or(1, std::num::NonZeroUsize::get), 4);
    assert!(
        Cli::try_parse_from(["cobolscope", "in", "--portal", "--jobs", "0", "-o", "out"]).is_err()
    );
    assert!(Cli::try_parse_from([
        "cobolscope",
        "in.cbl",
        "--graph",
        "--jobs",
        "2",
        "-o",
        "out"
    ])
    .is_err());
}

#[test]
fn portal_ops_flags_validate_cache_requirements() {
    let ok = Cli::try_parse_from([
        "cobolscope",
        "in",
        "--portal",
        "-v",
        "--cache-dir",
        "cache",
        "--clear-cache",
        "--prune-cache",
        "-o",
        "out",
    ])
    .unwrap();
    assert!(ok.verbose);
    assert!(ok.clear_cache);
    assert!(ok.prune_cache);
    // --clear-cache and --prune-cache require --cache-dir and conflict with --no-cache.
    for bad in [
        vec!["cobolscope", "in", "--portal", "--clear-cache", "-o", "out"],
        vec!["cobolscope", "in", "--portal", "--prune-cache", "-o", "out"],
        vec![
            "cobolscope",
            "in",
            "--portal",
            "--cache-dir",
            "cache",
            "--no-cache",
            "--clear-cache",
            "-o",
            "out",
        ],
        vec![
            "cobolscope",
            "in",
            "--portal",
            "--cache-dir",
            "cache",
            "--no-cache",
            "--prune-cache",
            "-o",
            "out",
        ],
    ] {
        assert!(Cli::try_parse_from(bad).is_err());
    }
}

#[test]
fn rules_flag_accepts_graph_and_portal_and_rejects_dict() {
    let g = Cli::try_parse_from([
        "cobolscope",
        "in.cbl",
        "--graph",
        "-r",
        "rules.yaml",
        "-o",
        "out.json",
    ])
    .unwrap();
    assert_eq!(g.rules, Some(PathBuf::from("rules.yaml")));
    let p = Cli::try_parse_from([
        "cobolscope",
        "in",
        "--portal",
        "--graph",
        "--rules",
        "rules.yaml",
        "-o",
        "out",
    ])
    .unwrap();
    assert_eq!(p.rules, Some(PathBuf::from("rules.yaml")));
    assert!(Cli::try_parse_from([
        "cobolscope",
        "in.cbl",
        "--dict",
        "--rules",
        "rules.yaml",
        "-o",
        "out.json"
    ])
    .is_err());
    assert!(Cli::try_parse_from([
        "cobolscope",
        "in",
        "--portal",
        "--rules",
        "rules.yaml",
        "-o",
        "out"
    ])
    .is_err());
}

#[test]
fn jcl_flag_parses_multiple_paths_and_rejects_dot_on_jcl_graph() {
    let parsed = Cli::try_parse_from([
        "cobolscope",
        "in.cbl",
        "--dict",
        "--dict-format",
        "xlsx",
        "-J",
        "a.jcl",
        "--jcl",
        "jobs/",
        "-o",
        "out.xlsx",
    ])
    .unwrap();
    assert_eq!(
        parsed.jcl_paths,
        vec![PathBuf::from("a.jcl"), PathBuf::from("jobs/")]
    );
    let dir = tempfile_dir("jcl-dot-reject");
    let jcl_file = dir.join("job.jcl");
    fs::write(&jcl_file, "//TEST JOB\n//S1 EXEC PGM=IEFBR14\n").unwrap();
    let jcl_dot = Cli::try_parse_from([
        "cobolscope",
        jcl_file.to_str().unwrap(),
        "--graph",
        "--graph-format",
        "dot",
        "-o",
        dir.join("out.dot").to_str().unwrap(),
    ])
    .unwrap();
    let err = run(jcl_dot).unwrap_err();
    let _ = fs::remove_dir_all(&dir);
    assert!(err.contains("JSON format only"), "unexpected error: {err}");
}

#[cfg(test)]
fn tempfile_dir(prefix: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "cobolscope-{prefix}-{}-{}",
        std::process::id(),
        file_url_nonce()
    ));
    fs::create_dir_all(&dir).unwrap();
    dir
}

#[cfg(test)]
fn file_url_nonce() -> u128 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |d| d.as_nanos())
}

#[test]
fn file_url_formats_clickable_uri_with_encoded_spaces() {
    let url = file_url(Path::new("dir with spaces/MYPROG.html"));
    assert!(url.starts_with("file:///"));
    assert!(url.ends_with("/dir%20with%20spaces/MYPROG.html"));
    assert!(!url.contains('\\'));
}

#[test]
fn cli_exposes_package_version() {
    let err = Cli::try_parse_from(["cobolscope", "--version"])
        .err()
        .unwrap();
    assert_eq!(err.kind(), clap::error::ErrorKind::DisplayVersion);
    assert!(err.to_string().contains(env!("CARGO_PKG_VERSION")));
}

#[test]
fn parser_matches_the_verified_build_pin() {
    let pin = include_str!("../scripts/cobol-rs.rev").trim();
    assert!(include_str!("../Cargo.lock").contains(&format!(
        "git+https://github.com/GoudaCouda/cobol-rs.git?rev={pin}#{pin}"
    )));
}

#[cfg(test)]
mod tests;
