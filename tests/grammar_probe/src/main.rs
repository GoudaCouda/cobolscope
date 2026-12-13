#![forbid(unsafe_code)]

mod cobollexer;
mod cobollistener;
mod cobolparser;
mod cobolpreprocessorlexer;
mod cobolpreprocessorlistener;
mod cobolpreprocessorparser;

use antlr4rust::{
    common_token_stream::CommonTokenStream, input_stream::InputStream, tree::ParseTree,
};
use antlr4rust::{error_strategy::BailErrorStrategy, parser::Parser, PredictionMode};
use std::{env, fs, process::ExitCode};

fn main() -> ExitCode {
    let worker = std::thread::Builder::new()
        .name("cobol-parser".into())
        .stack_size(16 * 1024 * 1024)
        .spawn(run)
        .map_err(|error| error.to_string())
        .and_then(|thread| {
            thread
                .join()
                .map_err(|_| "parser thread panicked".to_owned())
        })
        .and_then(|result| result);
    match worker {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("{error}");
            ExitCode::FAILURE
        }
    }
}

fn run() -> Result<(), String> {
    let mut args = env::args_os().skip(1);
    let mode = args.next().ok_or("expected parse or preprocess")?;
    let path = args.next().ok_or("expected input path")?;
    let source = fs::read_to_string(path).map_err(|error| error.to_string())?;
    match mode.to_str() {
        Some("parse") => {
            let lexer = cobollexer::CobolLexer::new(InputStream::new(source.as_str()));
            let mut parser = cobolparser::CobolParser::new(CommonTokenStream::new(lexer));
            let tree = parser.startRule().map_err(|error| format!("{error:?}"))?;
            println!("{}", tree.to_string_tree(&*parser));
        }
        Some("parse-sll") => {
            let lexer = cobollexer::CobolLexer::new(InputStream::new(source.as_str()));
            let mut parser = cobolparser::CobolParser::with_strategy(
                CommonTokenStream::new(lexer),
                Box::new(BailErrorStrategy::new()),
            );
            parser
                .get_interpreter()
                .set_prediction_mode(PredictionMode::SLL);
            let tree = parser.startRule().map_err(|error| format!("{error:?}"))?;
            println!("{}", tree.to_string_tree(&*parser));
        }
        Some("preprocess") => {
            let lexer = cobolpreprocessorlexer::CobolPreprocessorLexer::new(InputStream::new(
                source.as_str(),
            ));
            let mut parser = cobolpreprocessorparser::CobolPreprocessorParser::new(
                CommonTokenStream::new(lexer),
            );
            let tree = parser.startRule().map_err(|error| format!("{error:?}"))?;
            println!("{}", tree.to_string_tree(&*parser));
        }
        _ => return Err("expected parse, parse-sll, or preprocess".into()),
    }
    Ok(())
}
