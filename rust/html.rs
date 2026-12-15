use cobol_rs::ProgramAsg;
use serde::Serialize;
use std::{collections::BTreeMap, io::Write};

#[derive(Serialize)]
pub(crate) struct Span {
    start_line: usize,
    end_line: usize,
}

#[derive(Serialize)]
struct Page<'a, D> {
    #[serde(flatten)]
    dictionary: &'a D,
    source: &'a str,
    ws_bytes: i64,
    paragraph_locations: BTreeMap<String, Span>,
}

pub fn write(
    mut out: impl Write,
    dictionary: &impl Serialize,
    program: &ProgramAsg,
    source: &str,
    ws_bytes: i64,
) -> std::io::Result<()> {
    let page = Page {
        dictionary,
        source,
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
        .map(|s| (&s.name, &s.location))
        .chain(procedure.paragraphs.iter().map(|p| (&p.name, &p.location)));
    let mut spans: BTreeMap<_, _> = locations
        .map(|(name, loc)| {
            (
                name.to_ascii_uppercase(),
                Span {
                    start_line: loc.start_line,
                    end_line: loc.end_line,
                },
            )
        })
        .collect();
    if let (Some(first), Some(last)) = (
        procedure.top_level_statements.first(),
        procedure.top_level_statements.last(),
    ) {
        spans.insert(
            "(PROCEDURE ENTRY)".into(),
            Span {
                start_line: first.location.start_line,
                end_line: last.location.end_line,
            },
        );
    }
    spans
}
