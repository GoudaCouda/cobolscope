#![forbid(unsafe_code)]
mod dictionary;
mod graph;
mod html;
mod portal;
mod references;
mod source;

use clap::Parser;
use cobol_rs::{analyze_file, ParseOptions, SourceFormat};
use std::{
    fs,
    io::{BufWriter, Write},
    path::PathBuf,
    process::ExitCode,
};

#[derive(Clone, Copy, clap::ValueEnum)]
enum DictionaryFormat {
    Json,
    Html,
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
    #[arg(long, required_unless_present_any = ["portal","graph"], conflicts_with_all = ["portal","graph"])]
    dict: bool,
    /// Recursively build an offline source and dictionary portal in a new directory.
    #[arg(long, conflicts_with = "dict_format")]
    portal: bool,
    /// Export a structural procedure graph as JSON or include graphs in a portal.
    #[arg(long, conflicts_with = "dict_format")]
    graph: bool,
    #[arg(long, default_value = "json", value_enum)]
    dict_format: DictionaryFormat,
    #[arg(long)]
    no_cache: bool,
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
    if cli.portal {
        return portal::generate(
            &cli.source,
            &cli.output,
            &options,
            cli.hide_fillers,
            cli.graph,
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
            &options.copybook_dirs,
            &mut out,
        )
        .map_err(|e| format!("{}: {e}", cli.output.display()))?;
    } else {
        serde_json::to_writer_pretty(&mut out, &graph::build(&program))
            .map_err(|e| format!("{}: {e}", cli.output.display()))?;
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
fn parser_matches_the_verified_build_pin() {
    let pin = include_str!("../scripts/cobol-rs.rev").trim();
    assert!(include_str!("../Cargo.lock").contains(&format!(
        "git+https://github.com/GoudaCouda/cobol-rs.git?rev={pin}#{pin}"
    )));
}

#[cfg(test)]
mod tests;
