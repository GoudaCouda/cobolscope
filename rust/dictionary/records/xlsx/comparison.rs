use super::{
    range,
    Cell::{N, T},
    Direction, HashMap, HashSet, Record, Result, Row, Styles, Table, Workbook,
};

type Transfers = HashMap<String, HashSet<String>>;

// Explicit transfers take precedence over length. Avoid arbitrary choices between tied outputs.
fn pairs<'a>(
    records: &'a [Record<'a>],
    links: &Transfers,
) -> Vec<(&'a Record<'a>, &'a Record<'a>, bool)> {
    let mut pairs = vec![];
    for input in records
        .iter()
        .filter(|r| matches!(r.layout.direction, Direction::Input | Direction::Both))
    {
        let targets: HashSet<_> = input
            .rows
            .iter()
            .filter_map(|r| links.get(r.id))
            .flatten()
            .map(String::as_str)
            .collect();
        let candidates: Vec<_> = records
            .iter()
            .filter(|r| {
                matches!(r.layout.direction, Direction::Output | Direction::Both)
                    && r.layout.root.id != input.layout.root.id
            })
            .collect();
        let mut scored = vec![];
        for output in &candidates {
            let hits = output
                .rows
                .iter()
                .filter(|r| targets.contains(r.id))
                .count();
            let a = input.layout.root.byte_length;
            let b = output.layout.root.byte_length;
            if hits > 0 || candidates.len() == 1 || (a > 0 && a == b) {
                scored.push(((hits, a == b), *output));
            }
        }
        scored.sort_by_key(|(score, _)| *score);
        if let Some((score, output)) = scored.pop() {
            if scored.last().is_none_or(|(next, _)| *next != score) {
                pairs.push((input, output, score.0 == 0));
            }
        }
    }
    pairs
}

struct Slot<'a> {
    row: &'a Row<'a>,
    start: i64,
    end: i64,
    input: bool,
}
fn slots<'a>(rec: &'a Record<'a>, input: bool, all: &mut Vec<Slot<'a>>) {
    let mut index = 0;
    while let Some(r) = rec.rows.get(index) {
        if r.level == 66 || r.redefines_depth > rec.rows[0].redefines_depth || r.byte_length <= 0 {
            index += r.child_count + 1;
        } else if r.has_children && r.occurs.is_empty() {
            index += 1;
        } else {
            let start = rec.start(r);
            all.push(Slot {
                row: r,
                start,
                end: start + r.byte_length - 1,
                input,
            });
            index += 1 + r.child_count;
        }
    }
}

#[derive(Default)]
struct Side {
    count: usize,
    start: i64,
    end: i64,
    len: i64,
    name: String,
    pic: String,
    fm: &'static str,
    usage: String,
}
impl Side {
    fn add(&mut self, s: &Slot<'_>) {
        let row = s.row;
        if self.count == 0 {
            self.start = s.start;
            self.fm = row.fm_type;
            self.usage = row.usage.to_string();
        } else {
            self.name.push_str(" + ");
            self.pic.push_str(" / ");
            self.fm = "AN";
        }
        self.count += 1;
        self.end = self.end.max(s.end);
        self.len += row.byte_length;
        self.name.push_str(row.name);
        self.pic.push_str(if row.pic.is_empty() {
            row.usage
        } else {
            row.pic
        });
    }
    fn span(&self) -> String {
        if self.count == 0 {
            String::new()
        } else {
            range(self.start, self.end)
        }
    }
    fn change(&self, b: &Self) -> (&'static str, String) {
        if self.count == 0 {
            return ("ADDED", format!("Added ({}B at Pos {})", b.len, b.span()));
        }
        if b.count == 0 {
            return (
                "REMOVED",
                format!("Removed ({}B at Pos {})", self.len, self.span()),
            );
        }
        if (self.start, self.end) != (b.start, b.end) {
            return (
                "MOVED_OR_RESIZED",
                format!(
                    "Pos {} ({}B) -> Pos {} ({}B)",
                    self.span(),
                    self.len,
                    b.span(),
                    b.len
                ),
            );
        }
        if self.count > 1 || b.count > 1 {
            return (
                "REGROUPED",
                format!(
                    "Regrouped ({} in -> {} out, Pos {})",
                    self.count,
                    b.count,
                    self.span()
                ),
            );
        }
        if self.pic != b.pic || self.fm != b.fm || self.usage != b.usage {
            return (
                "TYPE_CHANGED",
                format!("{} ({}) -> {} ({})", self.pic, self.fm, b.pic, b.fm),
            );
        }
        ("UNCHANGED", "Unchanged".into())
    }
}

pub(super) fn write(
    book: &mut Workbook,
    records: &[Record<'_>],
    links: &Transfers,
    styles: &Styles,
) -> Result<()> {
    let comparisons = pairs(records, links);
    if comparisons.is_empty() {
        return Ok(());
    }
    let mut table = Table::new(
        book,
        "IO_Diff",
        &[
            "Input Record",
            "Output Record",
            "Status",
            "In Pos",
            "In Len",
            "Input Field",
            "Input PIC",
            "In Type",
            "Out Pos",
            "Out Len",
            "Output Field",
            "Output PIC",
            "Out Type",
            "Change Summary",
        ],
    )?;
    for (input, output, inferred) in comparisons {
        let mut all = vec![];
        slots(input, true, &mut all);
        slots(output, false, &mut all);
        all.sort_by_key(|s| s.start);
        let mut remaining = all.iter().peekable();
        // Sweep one connected span of overlapping fields at a time, including all splits/merges.
        while let Some(first) = remaining.peek() {
            let mut end = first.end;
            let (mut a, mut b) = (Side::default(), Side::default());
            while let Some(s) = remaining.next_if(|s| s.start <= end) {
                end = end.max(s.end);
                if s.input {
                    a.add(s)
                } else {
                    b.add(s)
                }
            }
            let (status, mut summary) = a.change(&b);
            if inferred {
                summary.push_str(" (inferred pair)");
            }
            table.push(
                &[
                    T(&input.layout.root.name),
                    T(&output.layout.root.name),
                    T(status),
                    T(&a.span()),
                    if a.count > 0 { N(a.len) } else { T("") },
                    T(&a.name),
                    T(&a.pic),
                    T(a.fm),
                    T(&b.span()),
                    if b.count > 0 { N(b.len) } else { T("") },
                    T(&b.name),
                    T(&b.pic),
                    T(b.fm),
                    T(&summary),
                ],
                if status == "UNCHANGED" {
                    &styles.muted
                } else {
                    &styles.warning
                },
            )?;
        }
    }
    table.finish()
}
