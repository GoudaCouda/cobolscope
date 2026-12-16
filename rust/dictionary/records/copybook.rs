use super::{Field, Layout};
use std::{
    collections::HashSet,
    io::{self, Write},
};

fn literal(raw: &str, numeric: bool) -> String {
    let upper = raw.to_ascii_uppercase();
    if matches!(
        upper.as_str(),
        "SPACE"
            | "SPACES"
            | "ZERO"
            | "ZEROS"
            | "ZEROES"
            | "LOW-VALUE"
            | "LOW-VALUES"
            | "HIGH-VALUE"
            | "HIGH-VALUES"
            | "QUOTE"
            | "QUOTES"
            | "NULL"
            | "NULLS"
    ) || upper.starts_with("ALL ")
        || (numeric && raw.parse::<f64>().is_ok())
        || ["X'", "Z'", "N'", "X\"", "N\"", "Z\""]
            .iter()
            .any(|p| upper.starts_with(p))
    {
        raw.to_owned()
    } else {
        format!("'{}'", raw.replace('\'', "''"))
    }
}

// Wrap only at token boundaries. Never silently truncate a literal in column 72.
fn statement(out: &mut impl Write, indent: usize, mut words: Vec<String>) -> io::Result<()> {
    words.last_mut().unwrap().push('.');
    let mut line = " ".repeat(indent.min(72usize.saturating_sub(words[0].len())));
    for (i, word) in words.into_iter().enumerate() {
        if word.contains(['\r', '\n']) || word.len() > 60 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "copybook token cannot fit a fixed-format line",
            ));
        }
        if i != 0 && line.len() + word.len() + 1 > 72 {
            writeln!(out, "{line}")?;
            line = " ".repeat((indent + 4).min(24).min(72 - word.len()));
        } else if i != 0 {
            line.push(' ');
        }
        line.push_str(&word);
    }
    writeln!(out, "{line}")
}

fn field(
    out: &mut impl Write,
    f: &Field,
    depth: usize,
    shift: u8,
    overlay: bool,
) -> io::Result<()> {
    if f.level == 66 || f.renames_from.is_some() {
        return Ok(());
    }
    let level = if depth == 0 {
        1
    } else {
        f.level.saturating_sub(shift).clamp(2, 49)
    };
    let indent = 7 + 4 * depth.min(8);
    let mut words = vec![format!("{level:02}  {}", f.name)];
    if let Some(name) = &f.redefines {
        if depth > 0 || overlay {
            words.extend(["REDEFINES".into(), name.clone()]);
        }
    }
    if let Some(max) = f.occurs_max.filter(|n| *n > 0) {
        words.push("OCCURS".into());
        if let Some(min) = f.occurs_min.filter(|n| *n != max) {
            words.extend([min.to_string(), "TO".into()]);
        }
        words.extend([max.to_string(), "TIMES".into()]);
        if let Some(name) = &f.depending_on {
            words.extend(["DEPENDING ON".into(), name.clone()]);
        }
        if !f.indexed_by.is_empty() {
            words.push("INDEXED BY".into());
            words.extend(f.indexed_by.iter().cloned());
        }
    }
    let pic = f.pic.as_deref().unwrap_or_default();
    if !pic.is_empty() {
        words.extend(["PIC".into(), pic.into()]);
    }
    if !f.usage.is_empty() && f.usage != "DISPLAY" {
        words.extend(["USAGE".into(), f.usage.replace('_', "-")]);
    }
    for (enabled, clause) in [
        (f.is_sign_separate, "SIGN SEPARATE"),
        (f.is_synchronized, "SYNC"),
        (f.is_justified, "JUSTIFIED RIGHT"),
        (f.is_blank_when_zero, "BLANK WHEN ZERO"),
    ] {
        if enabled {
            words.push(clause.into());
        }
    }
    let overlay = overlay || f.redefines.is_some();
    let numeric = pic.contains('9') && !pic.contains(['A', 'X']);
    if let Some(value) = f.value.as_ref().filter(|_| !overlay) {
        words.extend(["VALUE".into(), literal(value, numeric)]);
    }
    statement(out, indent, words)?;
    for c in &f.conditions88 {
        let Some(name) = &c.name else { continue };
        let mut words = vec![format!("88  {name}"), "VALUE".into()];
        for (start, end) in &c.value_intervals {
            words.push(literal(start, numeric));
            if let Some(end) = end {
                words.extend(["THRU".into(), literal(end, numeric)]);
            }
        }
        if words.len() > 2 {
            statement(out, (indent + 4).min(39), words)?;
        }
    }
    for child in &f.children {
        field(out, child, depth + 1, shift, overlay)?
    }
    Ok(())
}

pub(super) fn write(mut out: impl Write, program: &str, layouts: &[Layout<'_>]) -> io::Result<()> {
    let mut emitted = HashSet::new();
    for layout in layouts {
        for root in layout.roots() {
            if !emitted.insert(&root.id) {
                continue;
            }
            for comment in [
                "COBOLSCOPE COPYBOOK (IBM FILE MANAGER FORMAT)".into(),
                format!("PROGRAM : {program}"),
                format!("FILE    : {} ({})", layout.file, layout.direction.label()),
                format!("RECORD  : {} ({} BYTES)", root.name, root.byte_length),
                "-".repeat(64),
            ] {
                writeln!(out, "      * {:.64}", comment)?;
            }
            let base_included = root.redefines.as_ref().is_some_and(|name| {
                layout
                    .siblings
                    .iter()
                    .any(|s| &s.name == name && emitted.contains(&s.id))
            });
            field(
                &mut out,
                root,
                0,
                root.level.saturating_sub(1),
                base_included,
            )?;
        }
    }
    Ok(())
}
