use super::{Graph, Kind, Transfer};
use std::io::{self, Write};

// IDs are generated ordinal names. Keep all source text inside quoted labels,
// including text that resembles a Graphviz escape or an HTML label.
fn quote(text: &str) -> String {
    let mut label = String::from("\"");
    for ch in text.chars() {
        match ch {
            '\\' | '"' => {
                label.push('\\');
                label.push(ch);
            }
            c if c.is_control() => label.push(' '),
            _ => label.push(ch),
        }
    }
    label.push('"');
    label
}

fn edge(out: &mut impl Write, site: &Transfer, target: &str) -> io::Result<()> {
    let (verb, style) = match site.edge_type {
        Kind::Perform | Kind::PerformThru => ("PERFORM", "solid"),
        Kind::GoTo => ("GO TO", "bold"),
        Kind::Fallthrough => ("Fallthrough", "dashed"),
    };
    let mut label = format!("L{} {verb}", site.line_number);
    if site.edge_type != Kind::Fallthrough {
        label.push(' ');
        label.push_str(&site.operand);
    }
    if let Some(end) = &site.thru {
        label.push_str(" THRU ");
        label.push_str(end);
    }
    writeln!(
        out,
        "  {} -> {target} [label={}, style={style}];",
        site.source,
        quote(&label)
    )
}

pub fn write_dot(mut out: impl Write, graph: &Graph) -> io::Result<()> {
    writeln!(out, "digraph routines {{")?;
    writeln!(
        out,
        "  graph [label={}, labelloc=t];",
        quote(&graph.program_id)
    )?;
    writeln!(out, "  node [shape=box, style=rounded];")?;
    for node in &graph.nodes {
        let shape = if node.is_entry { "oval" } else { "box" };
        writeln!(
            out,
            "  {} [label={}, shape={shape}];",
            node.id,
            quote(&node.label)
        )?;
    }
    for e in &graph.edges {
        edge(&mut out, &e.transfer, &e.target)?;
    }
    for (i, site) in graph.unresolved.iter().enumerate() {
        let target = format!("missing{i}");
        writeln!(out, "  {target} [label=\"Unresolved\", style=dashed];")?;
        edge(&mut out, site, &target)?;
    }
    writeln!(out, "}}")
}
