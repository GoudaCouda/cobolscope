use super::Row;
use std::io::{self, Write};

pub(super) fn csv(out: impl Write, rows: &[Row<'_>]) -> io::Result<()> {
    let mut csv = csv::Writer::from_writer(out);
    csv.write_record([
        "Section",
        "Level",
        "Field Name",
        "Field ID",
        "Qualified Path",
        "Logical Type",
        "PIC",
        "USAGE",
        "Byte Offset",
        "Relative Offset",
        "Byte Length",
        "Occurs",
        "Redefines",
        "Initial Value",
        "Level 88 Conditions",
        "Referencing Paragraphs",
        "Is Filler",
        "Start Pos",
        "End Pos",
        "FM Type",
    ])?;
    for r in rows {
        let conditions = r
            .conditions_88
            .iter()
            .map(|c| format!("{} = {}", c.name, c.values.join(",")))
            .collect::<Vec<_>>()
            .join("; ");
        csv.write_record([
            r.section,
            &r.level.to_string(),
            r.name,
            r.id,
            r.qualified_name,
            r.logical_type,
            r.pic,
            r.usage,
            &r.byte_offset.to_string(),
            &r.relative_offset.to_string(),
            &r.byte_length.to_string(),
            &r.occurs_str,
            r.redefines,
            r.value,
            &conditions,
            &r.references.join("; "),
            if r.is_filler { "True" } else { "False" },
            &r.start_pos.to_string(),
            &r.end_pos.to_string(),
            r.fm_type,
        ])?;
    }
    csv.flush()
}

// Keep COBOL literals in a single GFM table cell, including quotes,
// embedded HTML, Markdown punctuation and vertical bars.
fn cell(value: &str) -> String {
    let mut text = String::new();
    for c in value.chars() {
        match c {
            '\r' => {}
            '\n' => text.push_str("<br>"),
            '&' | '<' | '>' | '|' | '`' | '[' | ']' | '*' | '_' | '\\' | '~' => {
                text.push_str(&format!("&#{};", c as u32));
            }
            _ => text.push(c),
        }
    }
    text
}

fn identifier(name: &str) -> String {
    if name.contains(['`', '|', '\r', '\n']) {
        cell(name)
    } else {
        format!("`{name}`")
    }
}

pub(super) fn markdown(
    mut out: impl Write,
    program: &cobol_rs::ProgramAsg,
    rows: &[Row<'_>],
    ws_bytes: i64,
) -> io::Result<()> {
    writeln!(
        out,
        "# Data Dictionary: {}\n",
        identifier(&program.program_id)
    )?;
    writeln!(
        out,
        "## Executive Summary\n\n| Metric | Value |\n| --- | ---: |"
    )?;
    writeln!(out, "| Total Data Items | {} |", rows.len())?;
    writeln!(
        out,
        "| Level-88 Business Rules | {} |",
        rows.iter().map(|r| r.conditions_88.len()).sum::<usize>()
    )?;
    writeln!(
        out,
        "| Memory Overlays (REDEFINES) | {} |",
        rows.iter().filter(|r| !r.redefines.is_empty()).count()
    )?;
    writeln!(out, "| Working-Storage Span | {ws_bytes} bytes |")?;
    if !program.environment.file_controls.is_empty() {
        writeln!(out, "\n## External File Interfaces\n\n| Select | Assignment | Organization | Access | Key | File Status |\n| --- | --- | --- | --- | --- | --- |")?;
        for file in &program.environment.file_controls {
            let value = |v: &Option<String>| cell(v.as_deref().unwrap_or(""));
            writeln!(
                out,
                "| {} | {} | {} | {} | {} | {} |",
                cell(&file.select_name),
                value(&file.assign_to),
                value(&file.organization),
                value(&file.access_mode),
                value(&file.record_key),
                value(&file.file_status_var)
            )?;
        }
    }
    let mut section = None;
    for r in rows {
        if section != Some(r.section) {
            section = Some(r.section);
            writeln!(out, "\n## {}\n\n| Level | Field | Qualified Path | Type | PIC | Usage | Offset | Bytes | Attributes | References |\n| ---: | --- | --- | --- | --- | --- | ---: | ---: | --- | --- |", cell(r.section))?;
        }
        let mut attributes = Vec::new();
        for (label, value) in [
            ("REDEFINES", r.redefines),
            ("OCCURS", r.occurs_str.as_str()),
            ("VALUE", r.value),
        ] {
            if !value.is_empty() {
                attributes.push(format!("{label} {}", cell(value)));
            }
        }
        for c in &r.conditions_88 {
            attributes.push(format!(
                "88 {} = {}",
                cell(c.name),
                cell(&c.values.join(", "))
            ));
        }
        let refs = r
            .references
            .iter()
            .map(|s| cell(s))
            .collect::<Vec<_>>()
            .join("<br>");
        writeln!(
            out,
            "| {:02} | {} | {} | {} | {} | {} | {} | {} | {} | {} |",
            r.level,
            identifier(r.name),
            cell(r.qualified_name),
            cell(r.logical_type),
            cell(r.pic),
            cell(r.usage),
            r.byte_offset,
            r.byte_length,
            attributes.join("<br>"),
            refs
        )?;
    }
    Ok(())
}
