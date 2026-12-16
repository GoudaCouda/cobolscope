use super::{Bindings, Direction, Layout};
use crate::dictionary::Row;
use crate::references::Resolved;
use cobol_rs::ProgramAsg;
use rust_xlsxwriter::{Format, FormatAlign, FormatBorder, Workbook, Worksheet, XlsxError};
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
            .set_font_name("Calibri")
            .set_font_size(10)
            .set_font_color(0xFFFFFF)
            .set_background_color(0x1E293B)
            .set_align(FormatAlign::VerticalCenter)
            .set_border_bottom(FormatBorder::Thin)
            .set_border_bottom_color(0xE2E8F0);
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
    muted: Format,
    warning: Format,
    // Record layout Slate/Tailwind theme matching cobolscope/xlsx_writer.py
    rec_hdr_left: Format,
    rec_hdr_center: Format,
    rec_hdr_right: Format,
    rec_mono: Format,
    rec_lvl: Format,
    rec_lvl_overlay: Format,
    rec_field_cell: Format,
    rec_field_cell_group: Format,
    rec_field_cell_overlay: Format,
    rec_tree_guide: Format,
    rec_name_leaf: Format,
    rec_name_group: Format,
    rec_name_filler: Format,
    rec_name_overlay: Format,
    rec_name_overlay_group: Format,
    rec_range_group: Format,
    rec_range_muted: Format,
    rec_range_overlay: Format,
    rec_len: Format,
    rec_len_filler: Format,
    rec_len_overlay: Format,
    rec_type_group: Format,
    rec_type_an: Format,
    rec_type_zd: Format,
    rec_type_pd: Format,
    rec_type_bi: Format,
    rec_pic: Format,
    rec_pic_filler: Format,
    rec_pic_overlay: Format,
    rec_usage: Format,
    rec_usage_overlay: Format,
    rec_redef_tag: Format,
    rec_text: Format,
    rec_text_overlay: Format,
    rec_status_added: Format,
    rec_status_removed: Format,
    rec_status_warn: Format,
    rec_status_regroup: Format,
    rec_status_muted: Format,
    rec_text_muted: Format,
}
impl Styles {
    fn base_cell() -> Format {
        Format::new()
            .set_font_name("Calibri")
            .set_font_size(10)
            .set_font_color(0x1A202C)
            .set_align(FormatAlign::VerticalCenter)
            .set_border_bottom(FormatBorder::Thin)
            .set_border_bottom_color(0xE2E8F0)
    }
    fn rec_header(align: FormatAlign) -> Format {
        Format::new()
            .set_bold()
            .set_font_name("Segoe UI")
            .set_font_size(9)
            .set_font_color(0x475569)
            .set_background_color(0xFFFFFF)
            .set_align(align)
            .set_align(FormatAlign::VerticalCenter)
            .set_border_top(FormatBorder::Medium)
            .set_border_top_color(0x2563EB)
            .set_border_bottom(FormatBorder::Thin)
            .set_border_bottom_color(0xCBD5E1)
    }
    fn type_badge(fg: u32, bg: u32) -> Format {
        Self::base_cell()
            .set_bold()
            .set_font_name("Segoe UI")
            .set_font_size(9)
            .set_font_color(fg)
            .set_background_color(bg)
            .set_align(FormatAlign::Center)
    }
    fn new() -> Self {
        let base = Self::base_cell();
        let overlay = base.clone().set_background_color(0xEEF2FF);
        Self {
            normal: base.clone(),
            muted: base
                .clone()
                .set_italic()
                .set_font_color(0x64748B)
                .set_background_color(0xF8FAFC),
            warning: base
                .clone()
                .set_bold()
                .set_font_color(0x9A3412)
                .set_background_color(0xFFE4CC),
            rec_hdr_left: Self::rec_header(FormatAlign::Left),
            rec_hdr_center: Self::rec_header(FormatAlign::Center),
            rec_hdr_right: Self::rec_header(FormatAlign::Right),
            rec_mono: base.clone().set_font_name("Consolas"),
            rec_lvl: base
                .clone()
                .set_bold()
                .set_font_name("Consolas")
                .set_font_color(0x475569)
                .set_background_color(0xEEF2F6)
                .set_num_format("00")
                .set_align(FormatAlign::Center),
            rec_lvl_overlay: overlay
                .clone()
                .set_bold()
                .set_font_name("Consolas")
                .set_font_color(0x3730A3)
                .set_num_format("00")
                .set_align(FormatAlign::Center),
            rec_field_cell: base
                .clone()
                .set_font_name("Consolas")
                .set_font_color(0x334155)
                .set_indent(1),
            rec_field_cell_group: base
                .clone()
                .set_bold()
                .set_font_name("Consolas")
                .set_font_color(0x0F172A)
                .set_indent(1),
            rec_field_cell_overlay: overlay
                .clone()
                .set_font_name("Consolas")
                .set_font_color(0x3730A3)
                .set_indent(1),
            rec_tree_guide: Format::new()
                .set_font_name("Consolas")
                .set_font_size(10)
                .set_font_color(0xCBD5E1),
            rec_name_leaf: Format::new()
                .set_font_name("Consolas")
                .set_font_size(10)
                .set_font_color(0x334155),
            rec_name_group: Format::new()
                .set_bold()
                .set_font_name("Consolas")
                .set_font_size(10)
                .set_font_color(0x0F172A),
            rec_name_filler: Format::new()
                .set_font_name("Consolas")
                .set_font_size(10)
                .set_font_color(0x94A3B8),
            rec_name_overlay: Format::new()
                .set_font_name("Consolas")
                .set_font_size(10)
                .set_font_color(0x3730A3),
            rec_name_overlay_group: Format::new()
                .set_bold()
                .set_font_name("Consolas")
                .set_font_size(10)
                .set_font_color(0x3730A3),
            rec_range_group: base
                .clone()
                .set_bold()
                .set_font_name("Consolas")
                .set_font_color(0x0F172A)
                .set_align(FormatAlign::Right),
            rec_range_muted: base
                .clone()
                .set_font_name("Consolas")
                .set_font_color(0x64748B)
                .set_align(FormatAlign::Right),
            rec_range_overlay: overlay
                .clone()
                .set_font_name("Consolas")
                .set_font_color(0x3730A3)
                .set_align(FormatAlign::Right),
            rec_len: base
                .clone()
                .set_bold()
                .set_font_name("Consolas")
                .set_font_color(0x0F172A)
                .set_num_format("#,##0")
                .set_align(FormatAlign::Right),
            rec_len_filler: base
                .clone()
                .set_font_name("Consolas")
                .set_font_color(0x94A3B8)
                .set_num_format("#,##0")
                .set_align(FormatAlign::Right),
            rec_len_overlay: overlay
                .clone()
                .set_bold()
                .set_font_name("Consolas")
                .set_font_color(0x3730A3)
                .set_num_format("#,##0")
                .set_align(FormatAlign::Right),
            rec_type_group: Self::type_badge(0x475569, 0xF1F5F9),
            rec_type_an: Self::type_badge(0x1D4ED8, 0xEFF6FF),
            rec_type_zd: Self::type_badge(0x1E40AF, 0xEEF2FF),
            rec_type_pd: Self::type_badge(0x6D28D9, 0xF5F3FF),
            rec_type_bi: Self::type_badge(0x047857, 0xECFDF5),
            rec_pic: base
                .clone()
                .set_font_name("Consolas")
                .set_font_color(0x334155)
                .set_indent(1),
            rec_pic_filler: base
                .clone()
                .set_font_name("Consolas")
                .set_font_color(0x94A3B8)
                .set_indent(1),
            rec_pic_overlay: overlay
                .clone()
                .set_font_name("Consolas")
                .set_font_color(0x3730A3)
                .set_indent(1),
            rec_usage: base
                .clone()
                .set_font_name("Segoe UI")
                .set_font_size(9)
                .set_font_color(0x64748B),
            rec_usage_overlay: overlay
                .clone()
                .set_font_name("Segoe UI")
                .set_font_size(9)
                .set_font_color(0x3730A3),
            rec_redef_tag: overlay.clone().set_bold().set_font_color(0x3730A3),
            rec_status_added: Self::type_badge(0x047857, 0xECFDF5),
            rec_status_removed: Self::type_badge(0xB91C1C, 0xFEF2F2),
            rec_status_warn: Self::type_badge(0x9A3412, 0xFFE4CC),
            rec_status_regroup: Self::type_badge(0x3730A3, 0xEEF2FF),
            rec_status_muted: Self::type_badge(0x64748B, 0xF8FAFC),
            rec_text_muted: base.clone().set_font_color(0x64748B),
            rec_text: base,
            rec_text_overlay: overlay,
        }
    }
    fn type_style(&self, kind: &str) -> &Format {
        match kind {
            "AN" | "CH" => &self.rec_type_an,
            "ZD" => &self.rec_type_zd,
            "PD" => &self.rec_type_pd,
            "BI" | "FP" => &self.rec_type_bi,
            _ => &self.rec_type_group,
        }
    }
    fn status_style(&self, status: &str) -> &Format {
        match status {
            "ADDED" => &self.rec_status_added,
            "REMOVED" => &self.rec_status_removed,
            "REGROUPED" => &self.rec_status_regroup,
            "UNCHANGED" => &self.rec_status_muted,
            _ => &self.rec_status_warn,
        }
    }
}

fn add_slate_sheet<'a>(
    book: &'a mut Workbook,
    name: &str,
    headers: &[(&str, &Format)],
) -> Result<&'a mut Worksheet> {
    let sheet = book.add_worksheet();
    sheet
        .set_name(name)?
        .set_freeze_panes(1, 0)?
        .set_row_height(0, 24)?;
    for (i, (title, fmt)) in headers.iter().enumerate() {
        sheet.write_string_with_format(0, i as u16, *title, fmt)?;
    }
    Ok(sheet)
}

fn tree_guide(prefix: &mut Vec<&'static str>, depth: usize, has_next_sibling: bool) -> String {
    prefix.truncate(depth.saturating_sub(1));
    let mut guide = prefix.concat();
    if depth > 0 {
        guide.push_str(if has_next_sibling {
            "├─ "
        } else {
            "└─ "
        });
        prefix.push(if has_next_sibling { "│   " } else { "    " });
    }
    guide
}

#[allow(clippy::too_many_arguments)]
fn write_structure_cell(
    sheet: &mut Worksheet,
    row_idx: u32,
    col: u16,
    guide: &str,
    r: &Row<'_>,
    in_ov: bool,
    filler_leaf: bool,
    styles: &Styles,
) -> Result<()> {
    if guide.is_empty() {
        sheet.write_string_with_format(
            row_idx,
            col,
            r.name,
            if in_ov {
                &styles.rec_field_cell_overlay
            } else if r.has_children {
                &styles.rec_field_cell_group
            } else if filler_leaf {
                &styles.rec_pic_filler
            } else {
                &styles.rec_field_cell
            },
        )?;
        return Ok(());
    }
    let cell_fmt = if in_ov {
        &styles.rec_field_cell_overlay
    } else {
        &styles.rec_field_cell
    };
    let name_fmt = if in_ov {
        if r.has_children {
            &styles.rec_name_overlay_group
        } else {
            &styles.rec_name_overlay
        }
    } else if filler_leaf {
        &styles.rec_name_filler
    } else if r.has_children {
        &styles.rec_name_group
    } else {
        &styles.rec_name_leaf
    };
    sheet.write_rich_string_with_format(
        row_idx,
        col,
        &[(&styles.rec_tree_guide, guide), (name_fmt, r.name)],
        cell_fmt,
    )?;
    Ok(())
}

fn full(book: &mut Workbook, rows: &[Row<'_>], styles: &Styles) -> Result<()> {
    let sheet = add_slate_sheet(
        book,
        "Full_Dictionary",
        &[
            ("SECTION", &styles.rec_hdr_left),
            ("LVL", &styles.rec_hdr_center),
            ("FIELD STRUCTURE", &styles.rec_hdr_left),
            ("TYPE", &styles.rec_hdr_center),
            ("START", &styles.rec_hdr_right),
            ("END", &styles.rec_hdr_right),
            ("LEN", &styles.rec_hdr_right),
            ("PICTURE", &styles.rec_hdr_left),
            ("USAGE", &styles.rec_hdr_left),
            ("LOGICAL TYPE", &styles.rec_hdr_left),
            ("OCCURS", &styles.rec_hdr_left),
            ("REDEFINES", &styles.rec_hdr_left),
            ("INITIAL VALUE", &styles.rec_hdr_left),
            ("LEVEL 88 CONDITIONS", &styles.rec_hdr_left),
            ("WHERE-USED", &styles.rec_hdr_left),
            ("IS FILLER?", &styles.rec_hdr_center),
        ],
    )?;
    let mut prefix: Vec<&'static str> = vec![];
    let mut row_idx: u32 = 0;
    for (i, r) in rows.iter().enumerate() {
        let in_ov = r.in_redefines || r.is_redefines_root;
        let filler_leaf = r.is_filler && !r.has_children;
        let kind = if r.has_children { "GROUP" } else { r.fm_type };
        let next = rows
            .get(i + 1 + r.child_count)
            .is_some_and(|s| s.section == r.section && s.depth == r.depth);
        let guide = tree_guide(&mut prefix, r.depth, next);

        row_idx += 1;
        sheet.set_row_height(row_idx, 20)?;
        let usage_fmt = if in_ov {
            &styles.rec_usage_overlay
        } else {
            &styles.rec_usage
        };
        let pos_fmt = if in_ov {
            &styles.rec_range_overlay
        } else if r.has_children {
            &styles.rec_range_group
        } else {
            &styles.rec_range_muted
        };
        let len_fmt = if in_ov {
            &styles.rec_len_overlay
        } else if filler_leaf {
            &styles.rec_len_filler
        } else {
            &styles.rec_len
        };
        let pic_fmt = if in_ov {
            &styles.rec_pic_overlay
        } else if filler_leaf {
            &styles.rec_pic_filler
        } else {
            &styles.rec_pic
        };
        let text_fmt = if in_ov {
            &styles.rec_text_overlay
        } else if filler_leaf {
            &styles.rec_text_muted
        } else {
            &styles.rec_text
        };

        sheet.write_string_with_format(row_idx, 0, r.section, usage_fmt)?;
        sheet.write_number_with_format(
            row_idx,
            1,
            f64::from(r.level),
            if in_ov {
                &styles.rec_lvl_overlay
            } else {
                &styles.rec_lvl
            },
        )?;
        write_structure_cell(sheet, row_idx, 2, &guide, r, in_ov, filler_leaf, styles)?;
        sheet.write_string_with_format(row_idx, 3, kind, styles.type_style(kind))?;
        sheet.write_number_with_format(row_idx, 4, r.start_pos as f64, pos_fmt)?;
        sheet.write_number_with_format(row_idx, 5, r.end_pos as f64, pos_fmt)?;
        sheet.write_number_with_format(row_idx, 6, r.byte_length as f64, len_fmt)?;
        sheet.write_string_with_format(
            row_idx,
            7,
            if r.has_children { "—" } else { r.pic },
            pic_fmt,
        )?;
        sheet.write_string_with_format(row_idx, 8, r.usage, usage_fmt)?;
        sheet.write_string_with_format(row_idx, 9, r.logical_type, text_fmt)?;
        sheet.write_string_with_format(row_idx, 10, &r.occurs, text_fmt)?;
        sheet.write_string_with_format(
            row_idx,
            11,
            r.redefines,
            if !r.redefines.is_empty() {
                &styles.rec_redef_tag
            } else {
                text_fmt
            },
        )?;
        sheet.write_string_with_format(row_idx, 12, r.value, text_fmt)?;
        sheet.write_string_with_format(row_idx, 13, conditions(r), text_fmt)?;
        sheet.write_string_with_format(row_idx, 14, r.references.join("; "), text_fmt)?;
        sheet.write_string_with_format(
            row_idx,
            15,
            if r.is_filler { "True" } else { "False" },
            if in_ov {
                &styles.rec_status_regroup
            } else if r.is_filler {
                &styles.rec_status_muted
            } else {
                &styles.rec_usage
            },
        )?;

        if r.is_redefines_root && r.child_count > 0 && r.redefines_depth <= 7 {
            sheet.group_rows(row_idx + 1, row_idx + r.child_count as u32)?;
        }
    }
    sheet.set_autofit_max_width(420).autofit();
    Ok(())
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
                T(&l.dsn),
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
        ("RECORD", &styles.rec_hdr_left),
        ("LVL", &styles.rec_hdr_center),
        ("FIELD STRUCTURE", &styles.rec_hdr_left),
        ("RANGE", &styles.rec_hdr_right),
        ("LEN", &styles.rec_hdr_right),
        ("TYPE", &styles.rec_hdr_center),
        ("PICTURE", &styles.rec_hdr_left),
        ("USAGE", &styles.rec_hdr_left),
        ("OCCURS", &styles.rec_hdr_left),
        ("REDEFINES", &styles.rec_hdr_left),
        ("INITIAL VALUE", &styles.rec_hdr_left),
        ("LEVEL 88 CONDITIONS", &styles.rec_hdr_left),
        ("WHERE-USED", &styles.rec_hdr_left),
    ];
    for group in records.chunk_by(|a, b| a.tab == b.tab) {
        let skip = usize::from(!group[0].grouped);
        let sheet = add_slate_sheet(book, &group[0].tab, &headers[skip..])?;
        let mut row_idx: u32 = 0;
        for rec in group {
            struct ActiveOverlay<'a> {
                end: usize,
                target: &'a str,
                slack: Option<(String, i64)>,
            }
            let mut prefix: Vec<&str> = vec![];
            let mut active_overlays: Vec<ActiveOverlay<'_>> = vec![];
            for (i, r) in rec.rows.iter().enumerate() {
                if r.is_redefines_root {
                    let target = rec.rows[..i]
                        .iter()
                        .rev()
                        .find(|s| s.name == r.redefines && s.parent_id == r.parent_id);
                    let slack = target.and_then(|t| {
                        (t.byte_length > r.byte_length).then(|| {
                            let bytes = t.byte_length - r.byte_length;
                            let span = range(
                                rec.start(r) + r.byte_length,
                                rec.start(t) + t.byte_length - 1,
                            );
                            (span, bytes)
                        })
                    });
                    active_overlays.push(ActiveOverlay {
                        end: i + r.child_count,
                        target: r.redefines,
                        slack,
                    });
                }
                let depth = r.depth - rec.rows[0].depth;
                let next = rec
                    .rows
                    .get(i + 1 + r.child_count)
                    .is_some_and(|s| s.depth == r.depth);
                let guide = tree_guide(&mut prefix, depth, next);
                let in_ov = r.in_redefines || !active_overlays.is_empty();
                let redefines = active_overlays
                    .last()
                    .map(|o| o.target)
                    .unwrap_or(r.redefines);
                let kind = if r.has_children { "GROUP" } else { r.fm_type };
                let filler_leaf = r.is_filler && !r.has_children;

                row_idx += 1;
                sheet.set_row_height(row_idx, 20)?;
                let mut c = 0u16;
                if group[0].grouped {
                    let fmt = if in_ov {
                        &styles.rec_pic_overlay
                    } else {
                        &styles.rec_mono
                    };
                    sheet.write_string_with_format(row_idx, c, &rec.layout.root.name, fmt)?;
                    c += 1;
                }
                // LVL
                sheet.write_number_with_format(
                    row_idx,
                    c,
                    f64::from(r.level),
                    if in_ov {
                        &styles.rec_lvl_overlay
                    } else {
                        &styles.rec_lvl
                    },
                )?;
                c += 1;
                // FIELD STRUCTURE (rich text: muted tree guide + styled field name)
                write_structure_cell(sheet, row_idx, c, &guide, r, in_ov, filler_leaf, styles)?;
                c += 1;
                // RANGE
                let range_fmt = if in_ov {
                    &styles.rec_range_overlay
                } else if r.has_children {
                    &styles.rec_range_group
                } else {
                    &styles.rec_range_muted
                };
                sheet.write_string_with_format(row_idx, c, rec.span(r), range_fmt)?;
                c += 1;
                // LEN
                let len_fmt = if in_ov {
                    &styles.rec_len_overlay
                } else if filler_leaf {
                    &styles.rec_len_filler
                } else {
                    &styles.rec_len
                };
                sheet.write_number_with_format(row_idx, c, r.byte_length as f64, len_fmt)?;
                c += 1;
                // TYPE badge
                sheet.write_string_with_format(row_idx, c, kind, styles.type_style(kind))?;
                c += 1;
                // PICTURE
                let pic_fmt = if in_ov {
                    &styles.rec_pic_overlay
                } else if filler_leaf {
                    &styles.rec_pic_filler
                } else {
                    &styles.rec_pic
                };
                sheet.write_string_with_format(
                    row_idx,
                    c,
                    if r.has_children { "—" } else { r.pic },
                    pic_fmt,
                )?;
                c += 1;
                // USAGE
                sheet.write_string_with_format(
                    row_idx,
                    c,
                    r.usage,
                    if in_ov {
                        &styles.rec_usage_overlay
                    } else {
                        &styles.rec_usage
                    },
                )?;
                c += 1;
                let text_fmt = if in_ov {
                    &styles.rec_text_overlay
                } else {
                    &styles.rec_text
                };
                // OCCURS
                sheet.write_string_with_format(row_idx, c, &r.occurs, text_fmt)?;
                c += 1;
                // REDEFINES
                sheet.write_string_with_format(
                    row_idx,
                    c,
                    redefines,
                    if !redefines.is_empty() {
                        &styles.rec_redef_tag
                    } else {
                        text_fmt
                    },
                )?;
                c += 1;
                // INITIAL VALUE, LEVEL 88 CONDITIONS, WHERE-USED
                sheet.write_string_with_format(row_idx, c, r.value, text_fmt)?;
                c += 1;
                sheet.write_string_with_format(row_idx, c, conditions(r), text_fmt)?;
                c += 1;
                sheet.write_string_with_format(row_idx, c, r.references.join("; "), text_fmt)?;

                while active_overlays.last().is_some_and(|o| o.end == i) {
                    let overlay = active_overlays.pop().unwrap();
                    if let Some((span, bytes)) = overlay.slack {
                        row_idx += 1;
                        sheet.set_row_height(row_idx, 20)?;
                        let slack_cells = [
                            T(&rec.layout.root.name),
                            T("—"),
                            T("TRAILING SLACK BYTES (unmapped)"),
                            T(&span),
                            N(bytes),
                            T("SLACK"),
                            T(&format!("{bytes}B slack")),
                            T("—"),
                            T(""),
                            T(overlay.target),
                            T(""),
                            T(""),
                            T(""),
                        ];
                        for (col, cell) in slack_cells[skip..].iter().enumerate() {
                            match cell {
                                T(t) => {
                                    sheet.write_string_with_format(
                                        row_idx,
                                        col as u16,
                                        *t,
                                        &styles.warning,
                                    )?;
                                }
                                N(n) => {
                                    sheet.write_number_with_format(
                                        row_idx,
                                        col as u16,
                                        *n as f64,
                                        &styles.warning,
                                    )?;
                                }
                            }
                        }
                    }
                }
            }
        }
        sheet.set_autofit_max_width(420).autofit();
    }
    Ok(())
}

mod comparison;
fn workbook(
    program: &ProgramAsg,
    resolved: &Resolved,
    rows: &[Row<'_>],
    jobs: &[crate::jcl::JclJob],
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
    let dsns = crate::jcl::program_dsns(program, jobs);
    let layouts = bindings.layouts(data, &dsns);
    let records = records(&layouts, rows);
    overview(&mut book, &program.program_id, &records, &styles)?;
    comparison::write(&mut book, &records, &transfers, &styles)?;
    record_tabs(&mut book, &records, &styles)?;
    full(&mut book, rows, &styles)?;
    Ok(book)
}

pub(in crate::dictionary) fn write(
    out: impl Write + Send,
    program: &ProgramAsg,
    resolved: &Resolved,
    rows: &[Row<'_>],
    jobs: &[crate::jcl::JclJob],
    warnings: &mut Vec<String>,
) -> io::Result<()> {
    workbook(program, resolved, rows, jobs, warnings)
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

#[test]
fn non_overview_sheets_use_slate_tailwind_format_without_autofilters() {
    use std::io::{Cursor, Read};
    let source = "       IDENTIFICATION DIVISION.
       PROGRAM-ID. SLATEXL.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT IN-FILE ASSIGN TO INF.
           SELECT OUT-FILE ASSIGN TO OUTF.
       DATA DIVISION.
       FILE SECTION.
       FD  IN-FILE.
       01  IN-REC.
           05 IN-ID PIC X(4).
       FD  OUT-FILE.
       01  OUT-REC.
           05 OUT-ID PIC X(4).
       WORKING-STORAGE SECTION.
       01  WS-HDR.
           05 WS-TAG PIC X(4).
       PROCEDURE DIVISION.
           OPEN INPUT IN-FILE OUTPUT OUT-FILE
           READ IN-FILE
           MOVE IN-ID TO OUT-ID
           WRITE OUT-REC
           CLOSE IN-FILE OUT-FILE
           GOBACK.";
    let program =
        cobol_rs::analyze_str(source, "slate.cbl", &cobol_rs::ParseOptions::default()).unwrap();
    let mut bytes = Vec::new();
    crate::dictionary::write(
        &program,
        source,
        false,
        crate::DictionaryFormat::Xlsx,
        false,
        &[],
        &mut bytes,
    )
    .unwrap();
    let mut archive = zip::ZipArchive::new(Cursor::new(bytes)).unwrap();
    let mut shared = String::new();
    archive
        .by_name("xl/sharedStrings.xml")
        .unwrap()
        .read_to_string(&mut shared)
        .unwrap();
    // Uppercase Slate headers and tree-guide structure appear in Full_Dictionary & IO_Diff.
    assert!(shared.contains("FIELD STRUCTURE"));
    assert!(shared.contains("STATUS"));
    assert!(shared.contains("├─ ") || shared.contains("└─ "));

    // Sheet order: Overview (sheet1), IO_Diff (sheet2), IN_... (sheet3), OUT_... (sheet4), Full_Dictionary (sheet5).
    for i in 1..=5 {
        let mut sheet_xml = String::new();
        archive
            .by_name(&format!("xl/worksheets/sheet{i}.xml"))
            .unwrap()
            .read_to_string(&mut sheet_xml)
            .unwrap();
        assert!(!sheet_xml.contains("<autoFilter"));
    }

    // Check style IDs of A1 on Overview (sheet1) vs IO_Diff (sheet2) and Full_Dictionary (sheet5).
    let mut styles_xml = String::new();
    archive
        .by_name("xl/styles.xml")
        .unwrap()
        .read_to_string(&mut styles_xml)
        .unwrap();
    assert!(styles_xml.contains("FF2563EB"));

    let mut header_style = |sheet_idx: usize, cell: &str| -> String {
        let mut s = String::new();
        archive
            .by_name(&format!("xl/worksheets/sheet{sheet_idx}.xml"))
            .unwrap()
            .read_to_string(&mut s)
            .unwrap();
        let needle = format!("r=\"{cell}\"");
        let pos = s.find(&needle).unwrap();
        let slice = &s[pos..pos + 40];
        let st = slice.find("s=\"").unwrap() + 3;
        let end = slice[st..].find('"').unwrap() + st;
        slice[st..end].to_owned()
    };
    let ov_s = header_style(1, "A1");
    let diff_left = header_style(2, "A1");
    let diff_center = header_style(2, "C1");
    let rec_center = header_style(3, "A1");
    let rec_left = header_style(3, "B1");
    let full_left = header_style(5, "A1");
    let full_center = header_style(5, "B1");
    assert_eq!(diff_left, rec_left);
    assert_eq!(full_left, rec_left);
    assert_eq!(diff_center, rec_center);
    assert_eq!(full_center, rec_center);
    assert_ne!(ov_s, rec_left);
}
