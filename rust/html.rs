use crate::source::{copybook_name, copybooks};
use cobol_rs::ProgramAsg;
use serde::Serialize;
use std::{collections::BTreeMap, io::Write, path::PathBuf};

#[derive(Serialize, Clone)]
pub(crate) struct Span {
    #[serde(skip_serializing_if = "Option::is_none")]
    source_file: Option<String>,
    start_line: usize,
    end_line: usize,
}

#[derive(Serialize)]
struct Page<'a, D> {
    #[serde(flatten)]
    dictionary: &'a D,
    source: &'a str,
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    copybook_sources: BTreeMap<&'a str, String>,
    ws_bytes: i64,
    paragraph_locations: BTreeMap<String, Span>,
}

pub fn write(
    mut out: impl Write,
    dictionary: &impl Serialize,
    program: &ProgramAsg,
    source: &str,
    ws_bytes: i64,
    dirs: &[PathBuf],
) -> std::io::Result<()> {
    let page = Page {
        dictionary,
        source,
        copybook_sources: copybooks(program, dirs),
        ws_bytes,
        paragraph_locations: paragraph_locations(program),
    };
    // HTML parses script end tags even in a non-executable JSON block.
    let json = serde_json::to_string(&page)?.replace('<', r"\u003c");
    let css = include_str!("../cobolscope/templates/assets/portal.css");
    let script = include_str!("../cobolscope/templates/assets/portal.bundle.js");
    write!(
        out,
        r#"<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CobolScope dictionary</title><style>{css}</style></head>
<body><main class="native-dict-view" id="native-dict-view"></main>
<script id="cobolscope-dictionary" type="application/json">{json}</script>
<script>{script}</script></body></html>"#
    )
}

pub fn paragraph_locations(program: &ProgramAsg) -> BTreeMap<String, Span> {
    let procedure = &program.procedure;
    let locations = procedure
        .sections
        .iter()
        .map(|s| (&s.name, None, &s.location))
        .chain(
            procedure
                .paragraphs
                .iter()
                .map(|p| (&p.name, p.section_parent.as_deref(), &p.location)),
        );
    let mut spans = BTreeMap::new();
    let mut duplicate = std::collections::HashSet::new();
    for (name, section, loc) in locations {
        let key = name.to_ascii_uppercase();
        let span = Span {
            source_file: copybook_name(
                &program.source_map.primary_source_file,
                loc.source_file.as_deref(),
            ),
            start_line: loc.start_line,
            end_line: loc.end_line,
        };
        if let Some(parent) = section {
            let qualified =
                crate::references::routine_label(name, Some(parent)).to_ascii_uppercase();
            if qualified != key {
                spans.insert(qualified, span.clone());
            }
        }
        if spans.insert(key.clone(), span).is_some() {
            duplicate.insert(key);
        }
    }
    for name in duplicate {
        spans.remove(&name);
    }
    if let (Some(first), Some(last)) = (
        procedure.top_level_statements.first(),
        procedure.top_level_statements.last(),
    ) {
        spans.insert(
            "(PROCEDURE ENTRY)".into(),
            Span {
                source_file: copybook_name(
                    &program.source_map.primary_source_file,
                    first.location.source_file.as_deref(),
                ),
                start_line: first.location.start_line,
                end_line: last.location.end_line,
            },
        );
    }
    spans
}
