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

pub(crate) fn mapped_copybooks<'a>(
    map: &'a cobol_rs::preprocessor::SourceMap,
    dirs: &[PathBuf],
    label: &str,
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
        eprintln!(
            "{}: copybook source unavailable or ambiguous: {name}",
            label
        );
    }
    sources
}
