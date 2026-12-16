use cobol_rs::ProgramAsg;
use std::{
    collections::{BTreeMap, BTreeSet},
    path::{Path, PathBuf},
};

pub fn copybook_name(primary: &str, file: Option<&str>) -> Option<String> {
    file.filter(|&name| !name.is_empty() && name != primary)
        .map(str::to_owned)
}

// The parser records display filenames, not filesystem paths. Only snapshot
// mapped files with a unique match inside the configured include directories.
pub fn copybooks<'a>(program: &'a ProgramAsg, dirs: &[PathBuf]) -> BTreeMap<&'a str, String> {
    mapped_copybooks(&program.source_map, dirs, &program.program_id)
}

pub(crate) fn copybooks_with_warnings<'a>(
    program: &'a ProgramAsg,
    dirs: &[PathBuf],
    warnings: &mut Vec<String>,
) -> BTreeMap<&'a str, String> {
    mapped_copybooks_with_warnings(&program.source_map, dirs, &program.program_id, warnings)
}

pub(crate) fn mapped_copybooks<'a>(
    map: &'a cobol_rs::preprocessor::SourceMap,
    dirs: &[PathBuf],
    label: &str,
) -> BTreeMap<&'a str, String> {
    let mut warnings = Vec::new();
    let sources = mapped_copybooks_with_warnings(map, dirs, label, &mut warnings);
    for warning in warnings {
        eprintln!("{warning}");
    }
    sources
}

pub(crate) fn mapped_copybooks_with_warnings<'a>(
    map: &'a cobol_rs::preprocessor::SourceMap,
    dirs: &[PathBuf],
    label: &str,
    warnings: &mut Vec<String>,
) -> BTreeMap<&'a str, String> {
    let names: BTreeSet<_> = map
        .entries
        .iter()
        .map(|e| e.source_file.as_str())
        .filter(|&name| name != map.primary_source_file && !name.is_empty())
        .collect();
    if names.is_empty() {
        return BTreeMap::new();
    }
    let roots: BTreeSet<_> = dirs
        .iter()
        .filter_map(|dir| dir.canonicalize().ok())
        .collect();
    let mut sources = BTreeMap::new();
    for name in names {
        if Path::new(name).file_name().and_then(|n| n.to_str()) != Some(name) {
            continue;
        }
        let paths: BTreeSet<_> = roots
            .iter()
            .filter_map(|dir| {
                let path = dir.join(name).canonicalize().ok()?;
                (path.is_file() && path.starts_with(dir)).then_some(path)
            })
            .collect();
        if let Some(path) = paths.first().filter(|_| paths.len() == 1) {
            if let Ok(text) = std::fs::read_to_string(path) {
                sources.insert(name, text);
                continue;
            }
        }
        warnings.push(format!(
            "{label}: copybook source unavailable or ambiguous: {name}"
        ));
    }
    sources
}
