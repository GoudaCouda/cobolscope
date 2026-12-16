use super::{Bindings, Direction, Layout};
use crate::dictionary::Row;
use crate::references::Resolved;
use cobol_rs::ProgramAsg;
use rust_xlsxwriter::{Format, Workbook, Worksheet, XlsxError};
use std::{
    collections::{HashMap, HashSet},
    io::{self, Write},
};

type Result<T> = std::result::Result<T, XlsxError>;
enum Cell<'a> {
    T(&'a str),
    N(i64),
}
use Cell::*;

struct Table<'a> {
    sheet: &'a mut Worksheet,
    row: u32,
    columns: u16,
}
impl<'a> Table<'a> {
    fn new(book: &'a mut Workbook, name: &str, headers: &[&str]) -> Result<Self> {
        let sheet = book.add_worksheet();
        sheet
            .set_name(name)?
            .set_freeze_panes(1, 0)?
            .set_row_height(0, 22)?;
        let header = Format::new()
            .set_bold()
            .set_font_color(0xFFFFFF)
            .set_background_color(0x173655);
        for (i, title) in headers.iter().enumerate() {
            sheet.write_string_with_format(0, i as u16, *title, &header)?;
        }
        Ok(Self {
            sheet,
            row: 0,
            columns: headers.len() as u16,
        })
    }
    fn push(&mut self, cells: &[Cell<'_>], style: &Format) -> Result<()> {
        debug_assert_eq!(cells.len(), self.columns as usize);
        self.row += 1;
        for (col, cell) in cells.iter().enumerate() {
            match cell {
                T(text) => {
                    self.sheet
                        .write_string_with_format(self.row, col as u16, *text, style)?;
                }
                N(n) => {
                    self.sheet
                        .write_number_with_format(self.row, col as u16, *n as f64, style)?;
                }
            }
        }
        Ok(())
    }
    fn finish(self) -> Result<()> {
        self.sheet.set_autofit_max_width(420).autofit();
        if self.row > 0 {
            self.sheet.autofilter(0, 0, self.row, self.columns - 1)?;
        }
        Ok(())
    }
}

fn range(start: i64, end: i64) -> String {
    if start == end {
        start.to_string()
    } else {
        format!("{start}-{end}")
    }
}
fn conditions(row: &Row<'_>) -> String {
    row.conditions_88
        .iter()
        .map(|c| format!("{}={}", c.name, c.values.join(",")))
        .collect::<Vec<_>>()
        .join("; ")
}

struct Styles {
    normal: Format,
    group: Format,
    muted: Format,
    overlay: Format,
    warning: Format,
}
impl Styles {
    fn new() -> Self {
        Self {
            normal: Format::new(),
            group: Format::new().set_bold().set_background_color(0xE3EFF7),
            muted: Format::new().set_font_color(0x64748B),
            overlay: Format::new().set_background_color(0xEDE9FE),
            warning: Format::new().set_background_color(0xFFE4CC),
        }
    }
    fn field(&self, row: &Row<'_>) -> &Format {
        if row.in_redefines {
            &self.overlay
        } else if row.is_filler {
            &self.muted
        } else if row.has_children {
            &self.group
        } else {
            &self.normal
        }
    }
}

fn full(book: &mut Workbook, rows: &[Row<'_>], styles: &Styles) -> Result<()> {
    let mut table = Table::new(
        book,
        "Full_Dictionary",
        &[
            "Section",
            "Level",
            "Field Name",
            "FM Type",
            "Start Pos",
            "End Pos",
            "Byte Length",
            "PIC",
            "USAGE",
            "Logical Type",
            "Occurs",
            "Redefines",
            "Initial Value",
            "Level 88 Conditions",
            "Where-Used",
            "Is Filler",
        ],
    )?;
    for r in rows {
        table.push(
            &[
                T(r.section),
                T(&format!("{:02}", r.level)),
                T(&format!("{}{}", "  ".repeat(r.depth), r.name)),
                T(r.fm_type),
                N(r.start_pos),
                N(r.end_pos),
                N(r.byte_length),
                T(r.pic),
                T(r.usage),
                T(r.logical_type),
                T(&r.occurs),
                T(r.redefines),
                T(r.value),
                T(&conditions(r)),
                T(&r.references.join("; ")),
                T(if r.is_filler { "True" } else { "False" }),
            ],
            styles.field(r),
        )?;
        if r.is_redefines_root && r.child_count > 0 && r.redefines_depth <= 7 {
            table
                .sheet
                .group_rows(table.row + 1, table.row + r.child_count as u32)?;
        }
    }
    table.finish()
}

fn tab_name(raw: &str, used: &mut HashSet<String>) -> String {
    let clean = raw.replace(['[', ']', ':', '*', '?', '/', '\\', '\''], "_");
    let mut name = clean.chars().take(31).collect::<String>();
    let mut i = 1;
    while !used.insert(name.to_ascii_uppercase()) {
        i += 1;
        let suffix = format!("_{i}");
        name = clean.chars().take(31 - suffix.len()).collect::<String>() + &suffix;
    }
    name
}

// Each record is a contiguous preorder slice. Child counts include all visible descendants.
struct Record<'a> {
    layout: &'a Layout<'a>,
    rows: &'a [Row<'a>],
    tab: String,
    grouped: bool,
}
impl Record<'_> {
    fn start(&self, r: &Row<'_>) -> i64 {
        r.byte_offset - self.layout.root.byte_offset + 1
    }
    fn span(&self, r: &Row<'_>) -> String {
        let start = self.start(r);
        range(start, start + r.byte_length.max(1) - 1)
    }
}
fn records<'a>(layouts: &'a [Layout<'a>], rows: &'a [Row<'a>]) -> Vec<Record<'a>> {
    let offsets: HashMap<_, _> = rows.iter().enumerate().map(|(i, r)| (r.id, i)).collect();
    let mut used = HashSet::from(["IO_DIFF".to_string()]);
    let mut result = vec![];
    for group in layouts.chunk_by(|a, b| a.file == b.file && a.direction == b.direction) {
        let prefix = match group[0].direction {
            Direction::Input => "IN",
            Direction::Both => "IO",
            Direction::Output => "OUT",
            Direction::Unknown => "FD",
        };
        let shared =
            (group.len() > 3).then(|| tab_name(&format!("{prefix}_{}", group[0].file), &mut used));
        for layout in group {
            let tab = shared
                .clone()
                .unwrap_or_else(|| tab_name(&format!("{prefix}_{}", layout.root.name), &mut used));
            // Include adjacent top-level REDEFINES in the overlay view.
            let fields = offsets
                .get(layout.root.id.as_str())
                .map_or(&rows[..0], |&i| {
                    let mut end = i + 1 + rows[i].child_count;
                    while let Some(s) = rows.get(end).filter(|s| {
                        s.section == rows[i].section
                            && s.depth == rows[i].depth
                            && s.redefines == rows[i].name
                    }) {
                        end += 1 + s.child_count;
                    }
                    &rows[i..end]
                });
            result.push(Record {
                layout,
                rows: fields,
                tab,
                grouped: shared.is_some(),
            });
        }
    }
    result
}

fn overview(book: &mut Workbook, id: &str, records: &[Record<'_>], styles: &Styles) -> Result<()> {
    let mut table = Table::new(
        book,
        "Overview",
        &[
            "Program",
            "Direction",
            "File (FD)",
            "Record Name",
            "Source",
            "Length (Bytes)",
            "FD Mismatch",
            "DSN",
            "Worksheet Tab",
        ],
    )?;
    for rec in records {
        let l = rec.layout;
        let len = l.root.byte_length;
        let fd = l.record.byte_length;
        let mismatch = if fd > 0 && len > 0 && fd != len {
            format!("FD={fd}B")
        } else {
            String::new()
        };
        table.push(
            &[
                T(id),
                T(l.direction.label()),
                T(l.file),
                T(&l.root.name),
                T(&l.source_label()),
                N(len),
                T(&mismatch),
                T(""),
                T(&rec.tab),
            ],
            if mismatch.is_empty() {
                &styles.normal
            } else {
                &styles.warning
            },
        )?;
    }
    if records.is_empty() {
        table.push(
            &[
                T(id),
                T("—"),
                T("No File Section records"),
                T("—"),
                T("—"),
                T(""),
                T(""),
                T(""),
                T("Full_Dictionary"),
            ],
            &styles.muted,
        )?;
    }
    table.finish()
}

fn record_tabs(book: &mut Workbook, records: &[Record<'_>], styles: &Styles) -> Result<()> {
    let headers = [
        "RECORD",
        "LVL",
        "FIELD STRUCTURE",
        "RANGE",
        "LEN",
        "TYPE",
        "PICTURE",
        "USAGE",
        "OCCURS",
        "INITIAL VALUE",
        "LEVEL 88 CONDITIONS",
        "WHERE-USED",
    ];
    for group in records.chunk_by(|a, b| a.tab == b.tab) {
        let skip = usize::from(!group[0].grouped);
        let mut table = Table::new(book, &group[0].tab, &headers[skip..])?;
        for rec in group {
            let mut prefix: Vec<&str> = vec![];
            for (i, r) in rec.rows.iter().enumerate() {
                if r.redefines_depth > rec.rows[0].redefines_depth {
                    continue;
                }
                let depth = r.depth - rec.rows[0].depth;
                prefix.truncate(depth.saturating_sub(1));
                let mut label = prefix.concat();
                if depth > 0 {
                    let mut next_index = i + 1 + r.child_count;
                    while let Some(s) = rec
                        .rows
                        .get(next_index)
                        .filter(|s| s.depth == r.depth && s.is_redefines_root)
                    {
                        next_index += 1 + s.child_count;
                    }
                    let next = rec.rows.get(next_index).is_some_and(|s| s.depth == r.depth);
                    label.push_str(if next { "├─ " } else { "└─ " });
                    prefix.push(if next { "│   " } else { "    " });
                }
                label.push_str(r.name);
                for alt in rec.rows[i + 1 + r.child_count..]
                    .iter()
                    .take_while(|a| a.depth == r.depth && a.redefines == r.name)
                {
                    label.push_str(&format!(
                        "   [Alt: REDEFINES {} (Pos {}) ({}B)]",
                        r.name,
                        rec.span(r),
                        alt.byte_length
                    ));
                }
                table.push(
                    &[
                        T(&rec.layout.root.name),
                        N(r.level.into()),
                        T(&label),
                        T(&rec.span(r)),
                        N(r.byte_length),
                        T(if r.has_children { "GROUP" } else { r.fm_type }),
                        T(if r.has_children { "—" } else { r.pic }),
                        T(r.usage),
                        T(&r.occurs),
                        T(r.value),
                        T(&conditions(r)),
                        T(&r.references.join("; ")),
                    ][skip..],
                    styles.field(r),
                )?;
            }
        }
        table.finish()?;
    }
    Ok(())
}

fn overlays(book: &mut Workbook, records: &[Record<'_>], styles: &Styles) -> Result<()> {
    if !records
        .iter()
        .any(|rec| rec.rows.iter().any(|r| r.is_redefines_root))
    {
        return Ok(());
    }
    let mut table = Table::new(
        book,
        "Redefines_Overlays",
        &[
            "Direction",
            "File (FD)",
            "Record",
            "Overlay Target",
            "Target Span",
            "Lvl",
            "Field Structure",
            "Range",
            "Len",
            "Type",
            "Picture",
            "Usage",
            "Level 88 Conditions",
        ],
    )?;
    for rec in records {
        for (i, r) in rec
            .rows
            .iter()
            .enumerate()
            .filter(|(_, r)| r.is_redefines_root)
        {
            let target = rec.rows[..i]
                .iter()
                .rev()
                .find(|s| s.name == r.redefines && s.parent_id == r.parent_id);
            let span = target.map(|s| rec.span(s)).unwrap_or_default();
            let l = rec.layout;

            for item in &rec.rows[i..=i + r.child_count] {
                if item.redefines_depth != r.redefines_depth
                    || item.has_children
                    || item.level == 66
                {
                    continue;
                }
                table.push(
                    &[
                        T(l.direction.label()),
                        T(l.file),
                        T(&l.root.name),
                        T(r.redefines),
                        T(&span),
                        T(&format!("{:02}", item.level)),
                        T(item.name),
                        T(&rec.span(item)),
                        N(item.byte_length),
                        T(item.fm_type),
                        T(item.pic),
                        T(item.usage),
                        T(&conditions(item)),
                    ],
                    &styles.overlay,
                )?;
            }
            if let Some(t) = target.filter(|t| t.byte_length > r.byte_length) {
                let slack = t.byte_length - r.byte_length;
                table.push(
                    &[
                        T(l.direction.label()),
                        T(l.file),
                        T(&l.root.name),
                        T(r.redefines),
                        T(&span),
                        T("—"),
                        T("TRAILING SLACK BYTES (unmapped)"),
                        T(&range(
                            rec.start(r) + r.byte_length,
                            rec.start(t) + t.byte_length - 1,
                        )),
                        N(slack),
                        T("SLACK"),
                        T(&format!("{slack}B slack")),
                        T("—"),
                        T(""),
                    ],
                    &styles.warning,
                )?;
            }
        }
    }
    table.finish()
}

mod comparison;
fn workbook(
    program: &ProgramAsg,
    resolved: &Resolved,
    rows: &[Row<'_>],
    warnings: &mut Vec<String>,
) -> Result<Workbook> {
    let mut book = Workbook::new();
    // Match the ZIP epoch so repeated exports do not embed the current wall clock.
    let epoch = rust_xlsxwriter::ExcelDateTime::from_ymd(1980, 1, 1)?;
    book.set_properties(&rust_xlsxwriter::DocProperties::new().set_creation_datetime(&epoch));
    let styles = Styles::new();
    let data = &resolved.data;
    let mut bindings = Bindings::new(data);
    bindings.transfers = Some(HashMap::new());
    for statements in &resolved.file_statements {
        bindings.observe(statements, warnings);
    }
    let transfers = bindings.transfers.take().unwrap_or_default();
    let layouts = bindings.layouts(data);
    let records = records(&layouts, rows);
    overview(&mut book, &program.program_id, &records, &styles)?;
    comparison::write(&mut book, &records, &transfers, &styles)?;
    record_tabs(&mut book, &records, &styles)?;
    overlays(&mut book, &records, &styles)?;
    full(&mut book, rows, &styles)?;
    Ok(book)
}

pub(in crate::dictionary) fn write(
    out: impl Write + Send,
    program: &ProgramAsg,
    resolved: &Resolved,
    rows: &[Row<'_>],
    warnings: &mut Vec<String>,
) -> io::Result<()> {
    workbook(program, resolved, rows, warnings)
        .and_then(|mut w| w.save_to_writer(out))
        .map_err(io::Error::other)
}

#[test]
fn workbook_tab_names_are_unique_after_sanitizing_and_truncating() {
    let mut names = HashSet::new();
    let a = tab_name("IN_CUSTOMER/ACCOUNT-TRANSACTION-HEADER", &mut names);
    let b = tab_name("in_customer:account-transaction-detail", &mut names);
    assert_eq!(a.len(), 31);
    assert_eq!(b.len(), 31);
    assert!(!a.contains('/'));
    assert!(!b.contains(':'));
    assert!(b.ends_with("_2"));
}
