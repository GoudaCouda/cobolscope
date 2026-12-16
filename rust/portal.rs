use crate::{dictionary, graph, html};
use cobol_rs::{analyze_file, ParseOptions, ProgramAsg};
use serde::Serialize;
use serde_json::json;
use std::{
    collections::{BTreeMap, HashMap},
    fs,
    io::{self, BufWriter, Write},
    path::{Path, PathBuf},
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
fn write_unit(
    mut out: impl Write,
    program: &ProgramAsg,
    source: &str,
    ws_bytes: i64,
    dict: &dictionary::Dictionary<'_>,
    graph: Option<&graph::Graph>,
    dirs: &[PathBuf],
) -> io::Result<()> {
    let id = &program.program_id;
    let unit = Unit {
        call_graph: graph.map(|graph| GraphPayload { graph }),
        unit_type: "program",
        program_id: id,
        source,
        copybook_sources: crate::source::copybooks(program, dirs),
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

    fn file(
        &mut self,
        name: &str,
        write: impl FnOnce(&mut dyn Write) -> io::Result<()>,
    ) -> io::Result<()> {
        match self {
            Self::Directory(root) => {
                let mut file = BufWriter::new(fs::File::create_new(root.join(name))?);
                write(&mut file)?;
                file.flush()
            }
            Self::Archive(zip) => {
                let options = zip::write::SimpleFileOptions::default()
                    .compression_method(zip::CompressionMethod::Deflated);
                zip.start_file(name, options)?;
                let mut entry = BufWriter::new(zip);
                write(&mut entry)?;
                entry.flush()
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

pub fn generate(
    input: &Path,
    output: &Path,
    options: &ParseOptions,
    hide_fillers: bool,
    graphs: bool,
    archive: bool,
    include_xlsx: bool,
) -> io::Result<()> {
    let mut paths = Vec::new();
    discover(input, &mut paths)?;
    if paths.is_empty() {
        return Err(io::Error::other(format!(
            "no COBOL programs in {}",
            input.display()
        )));
    }
    paths.sort();
    let mut output = Output::create(output, archive)?;
    let mut programs = Vec::new();
    let mut seen = HashMap::new();
    let mut failures = 0;
    let mut bindings = Vec::new();
    for (i, path) in paths.iter().enumerate() {
        let relative = path.strip_prefix(input).unwrap_or(path);
        let parsed = analyze_file(path, options);
        let id = match &parsed {
            Ok(program) => program.program_id.clone(),
            Err(_) => relative.to_string_lossy().into_owned(),
        };
        if let Some(previous) = seen.insert(id.to_ascii_uppercase(), relative) {
            return Err(io::Error::other(format!(
                "duplicate program ID {id} in {} and {}",
                previous.display(),
                relative.display()
            )));
        }
        let program = match parsed {
            Ok(program) => program,
            Err(error) => {
                failures += 1;
                eprintln!("{}: {error}", relative.display());
                programs.push(json!({"program_id": id, "status": "FAILED", "error": error}));
                continue;
            }
        };
        let source = fs::read_to_string(path)?;
        // Program IDs are user input. Keep them out of filesystem paths.
        let url = format!("data/{i}.js");
        let mut resolved = crate::references::resolve(&program, graphs, include_xlsx);
        let graph =
            graphs.then(|| graph::with_access(&program, std::mem::take(&mut resolved.by_routine)));
        dictionary::with_dictionary(
            &program,
            &source,
            hide_fillers,
            include_xlsx,
            &resolved,
            |dict, bytes| {
                output.file(&url, |out| {
                    write_unit(
                        out,
                        &program,
                        &source,
                        bytes,
                        dict,
                        graph.as_ref(),
                        &options.copybook_dirs,
                    )
                })
            },
        )?;
        let mut entry = json!({
            "program_id": id, "status": "SUCCESS", "has_call_graph": false,
            "total_paragraphs": program.procedure.paragraphs.len(),
            "artifacts": {
                "unit_data": url,
                "source": format!("#program={id}&tab=source"),
                "data_dictionary": format!("#program={id}&tab=data_dictionary")
            }
        });
        if let Some(graph) = graph {
            entry["total_statements"] =
                json!(graph.nodes.iter().map(|n| n.statement_count).sum::<usize>());
            if !graph.nodes.is_empty() {
                entry["has_call_graph"] = json!(true);
                entry["artifacts"]["call_graph"] = json!(format!("#program={id}&tab=call_graph"));
            }
            let targets: std::collections::BTreeSet<_> =
                graph.nodes.iter().flat_map(|n| &n.external_calls).collect();
            for callee in targets {
                bindings.push(json!({"caller_program": id, "callee_program": callee}));
            }
        }
        programs.push(entry);
    }
    let manifest = serde_json::to_string(
        &json!({"programs": programs, "jobs": [], "portfolio": {"call_bindings": bindings}}),
    )?;
    output.bytes("manifest.json", manifest.as_bytes())?;
    output.bytes(
        "assets/portal.css",
        include_bytes!("../cobolscope/templates/assets/portal.css"),
    )?;
    output.bytes(
        "assets/portal.bundle.js",
        include_bytes!("../cobolscope/templates/assets/portal.bundle.js"),
    )?;
    let vendor = if graphs {
        output.bytes(
            "assets/vendor.bundle.js",
            include_bytes!("../cobolscope/templates/assets/vendor.bundle.js"),
        )?;
        r#"<script src="assets/vendor.bundle.js"></script>"#
    } else {
        ""
    };
    let header = include_str!("../cobolscope/templates/portal/sidebar_header.html.j2");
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
{header}{list}{viewer}</div></main>
<script id="cobolscope-manifest" type="application/json">{manifest}</script>
{vendor}<script src="assets/portal.bundle.js"></script></body></html>"#
    );
    output.bytes("index.html", index.as_bytes())?;
    output.finish()?;
    if failures > 0 {
        return Err(io::Error::other(format!(
            "{failures} of {} programs failed. See index.html",
            paths.len()
        )));
    }
    Ok(())
}
