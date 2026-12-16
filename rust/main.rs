#![forbid(unsafe_code)]
mod dictionary;
mod graph;
mod html;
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
    path::PathBuf,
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
        return portal::generate(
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
            },
        )
        .map_err(|e| format!("{}: {e}", cli.output.display()));
    }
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
    let output_error = |e: std::io::Error| format!("{}: {e}", cli.output.display());
    let mut out = BufWriter::new(fs::File::create_new(&cli.output).map_err(output_error)?);
    if let Some(source) = source {
        dictionary::write(
            &program,
            &source,
            cli.hide_fillers,
            cli.dict_format,
            cli.include_xlsx,
            &options.copybook_dirs,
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
    out.flush().map_err(output_error)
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
fn parser_matches_the_verified_build_pin() {
    let pin = include_str!("../scripts/cobol-rs.rev").trim();
    assert!(include_str!("../Cargo.lock").contains(&format!(
        "git+https://github.com/GoudaCouda/cobol-rs.git?rev={pin}#{pin}"
    )));
}

#[cfg(test)]
mod tests;
