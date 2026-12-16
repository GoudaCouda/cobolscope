use super::{file_manager_type, occurs, Field};
use cobol_rs::asg::{
    procedure_extractor::{resolved_blocks, Operation, ResolvedStatement},
    statement_asg::OpenMode,
};
use cobol_rs::{
    asg::data_extractor::{extract_data_division, ExtractedDataDivision},
    ProgramAsg,
};
use std::{
    collections::{HashMap, HashSet},
    io::{self, Write},
};

mod copybook;
pub(super) mod xlsx;

#[derive(Default, Clone, Copy, Eq, PartialEq, Ord, PartialOrd)]
enum Direction {
    Input,
    Both,
    Output,
    #[default]
    Unknown,
}
impl Direction {
    fn add(&mut self, other: Self) {
        if *self == Self::Unknown {
            *self = other;
        } else if other != Self::Unknown && other != *self {
            *self = Self::Both;
        }
    }
    fn label(self) -> &'static str {
        match self {
            Self::Input => "INPUT",
            Self::Output => "OUTPUT",
            Self::Both => "I-O",
            Self::Unknown => "UNKNOWN",
        }
    }
}

struct Layout<'a> {
    file: &'a str,
    direction: Direction,
    record: &'a Field,
    root: &'a Field,
    source: &'static str,
    siblings: &'a [Field],
    dsn: String,
}
impl<'a> Layout<'a> {
    fn source_label(&self) -> String {
        if self.source == "FD_RECORD" {
            self.source.into()
        } else {
            format!("{} (FD: {})", self.source, self.record.name)
        }
    }
    fn roots(&self) -> impl Iterator<Item = &'a Field> + '_ {
        std::iter::once(self.root).chain(
            self.siblings
                .iter()
                .filter(|s| s.redefines.as_deref() == Some(&self.root.name)),
        )
    }
}

#[derive(Default)]
struct FileUse<'a> {
    direction: Direction,
    direct: Vec<(&'a Field, &'a Field, &'static str)>,
    moves: Vec<(&'a Field, &'a Field, &'static str)>,
}

type Buffers<'a> = HashMap<&'a str, (&'a Field, &'a [Field])>;
fn index<'a>(fields: &'a [Field], map: &mut Buffers<'a>) {
    for f in fields {
        map.insert(&f.id, (f, fields));
        index(&f.children, map);
    }
}

struct Bindings<'a> {
    files: HashMap<String, usize>,
    records: HashMap<&'a str, (usize, &'a Field)>,
    buffers: Buffers<'a>,
    transfers: Option<HashMap<String, HashSet<String>>>,
    usage: Vec<FileUse<'a>>,
}

impl<'a> Bindings<'a> {
    fn new(data: &'a ExtractedDataDivision) -> Self {
        let mut bindings = Self {
            files: HashMap::new(),
            records: HashMap::new(),
            buffers: HashMap::new(),
            transfers: None,
            usage: Vec::new(),
        };
        for (i, (name, _, roots)) in data.file_section.iter().enumerate() {
            bindings.files.insert(name.to_ascii_uppercase(), i);
            bindings.usage.push(FileUse::default());
            for root in roots {
                bindings.records.insert(&root.id, (i, root));
            }
        }
        for roots in [&data.working_storage, &data.linkage, &data.local_storage] {
            index(roots, &mut bindings.buffers);
        }
        bindings
    }

    fn observe(&mut self, stmt: &ResolvedStatement, warnings: &mut Vec<String>) {
        use Direction::*;
        let mut warn = |detail: &str| {
            warnings.push(format!(
                "{}:{}: {}: {detail}",
                stmt.location.source_file.as_deref().unwrap_or("<unknown>"),
                stmt.location.start_line,
                stmt.verb
            ))
        };
        let mut file_index = |name: Option<&str>| {
            let index = name
                .and_then(|n| self.files.get(&n.to_ascii_uppercase()))
                .copied();
            if index.is_none() {
                warn(&format!("unresolved file {}", name.unwrap_or("<missing>")));
            }
            index
        };
        let sources = stmt.source_field_ids.iter().map(String::as_str);
        let targets = stmt.target_field_ids.iter().map(String::as_str);
        match &stmt.operation {
            Operation::Open(files) => {
                if files.is_empty() {
                    warn("no resolved file operands");
                    return;
                }
                for (mode, name) in files {
                    if let Some(i) = file_index(Some(name)) {
                        self.usage[i].direction.add(match mode {
                            OpenMode::Input => Input,
                            OpenMode::InputOutput => Both,
                            OpenMode::Output | OpenMode::Extend => Output,
                        });
                    }
                }
            }
            Operation::Delete { file } => {
                if let Some(i) = file_index(file.as_deref()) {
                    self.usage[i].direction.add(Both);
                }
            }
            Operation::Read { file, into } => {
                let Some(i) = file_index(file.as_deref()) else {
                    return;
                };
                self.usage[i].direction.add(Input);
                if let Some(name) = into {
                    let Some(&(buffer, _)) = targets.filter_map(|id| self.buffers.get(id)).next()
                    else {
                        warn(&format!("unresolved INTO buffer {name}"));
                        return;
                    };
                    let mut found = false;
                    for &(_, root) in sources
                        .filter_map(|id| self.records.get(id))
                        .filter(|(file, _)| *file == i)
                    {
                        self.usage[i].direct.push((root, buffer, "READ_INTO"));
                        found = true;
                    }
                    if !found {
                        warn("no file record resolved for READ INTO");
                    }
                }
            }
            Operation::Write {
                record,
                from,
                rewrite,
            } => {
                let Some(&(i, root)) = targets.filter_map(|id| self.records.get(id)).next() else {
                    warn(&format!(
                        "unresolved record {}",
                        record.as_deref().unwrap_or("<missing>")
                    ));
                    return;
                };
                let (mode, kind) = if *rewrite {
                    (Both, "REWRITE_FROM")
                } else {
                    (Output, "WRITE_FROM")
                };
                self.usage[i].direction.add(mode);
                if let Some(name) = from {
                    if let Some(&(buffer, _)) = sources.filter_map(|id| self.buffers.get(id)).next()
                    {
                        self.usage[i].direct.push((root, buffer, kind));
                    } else {
                        warn(&format!("no data item resolved for FROM {name}"));
                    }
                }
            }
            Operation::Move {
                reference_modified: false,
            } if !stmt.corresponding => {
                for src in sources {
                    for dst in targets.clone() {
                        if let Some(links) = &mut self.transfers {
                            links
                                .entry(src.to_owned())
                                .or_default()
                                .insert(dst.to_owned());
                        }
                        for (fd, ws, kind) in [(src, dst, "MOVE_FROM_FD"), (dst, src, "MOVE_TO_FD")]
                        {
                            if let (Some(&(i, root)), Some(&(buffer, _))) =
                                (self.records.get(fd), self.buffers.get(ws))
                            {
                                if root.children.is_empty() && !buffer.children.is_empty() {
                                    self.usage[i].moves.push((root, buffer, kind));
                                }
                            }
                        }
                    }
                }
            }
            Operation::Move { .. } | Operation::Call | Operation::Sql { .. } | Operation::Other => {
            }
        }
    }

    fn layouts(
        self,
        data: &'a ExtractedDataDivision,
        dsns: &HashMap<String, String>,
    ) -> Vec<Layout<'a>> {
        let mut result = Vec::new();
        for ((file, _, roots), usage) in data.file_section.iter().zip(self.usage) {
            let dsn = dsns
                .get(&file.to_ascii_uppercase())
                .cloned()
                .unwrap_or_default();
            let direction = usage.direction;
            let mut seen = HashSet::new();
            let mut hidden = HashSet::new();
            let bound: HashSet<_> = usage.direct.iter().map(|(r, _, _)| &r.id).collect();
            let fallback = usage.moves.iter().filter(|(record, _, source)| {
                !bound.contains(&record.id)
                    && match direction {
                        Direction::Both => true,
                        Direction::Input => *source == "MOVE_FROM_FD",
                        Direction::Output => *source == "MOVE_TO_FD",
                        Direction::Unknown => false,
                    }
            });
            let mut associated = Vec::new();
            for &(record, root, source) in usage.direct.iter().chain(fallback) {
                if !seen.insert((&record.id, &root.id, source)) {
                    continue;
                }
                if !root.children.is_empty() {
                    hidden.insert(&record.id);
                }
                let siblings = self.buffers[root.id.as_str()].1;
                associated.push(Layout {
                    file,
                    direction,
                    record,
                    root,
                    source,
                    siblings,
                    dsn: dsn.clone(),
                });
            }
            for root in roots {
                if root.children.is_empty() && hidden.contains(&root.id) {
                    continue;
                }
                result.push(Layout {
                    file,
                    direction,
                    record: root,
                    root,
                    source: "FD_RECORD",
                    siblings: roots,
                    dsn: dsn.clone(),
                });
            }
            result.extend(associated);
        }
        result.sort_by_key(|l| l.direction);
        result
    }
}

pub(super) fn write(
    program: &ProgramAsg,
    hide: bool,
    cpy: bool,
    jobs: &[crate::jcl::JclJob],
    out: impl Write,
) -> io::Result<()> {
    let data = extract_data_division(&program.data, &program.source_map.primary_source_file);
    if data.file_section.is_empty() {
        return Ok(());
    }
    let mut bindings = Bindings::new(&data);
    let mut warnings = Vec::new();
    for block in resolved_blocks(&program.procedure, &data) {
        for stmt in &block.statements {
            bindings.observe(stmt, &mut warnings);
        }
    }
    for warning in warnings {
        eprintln!("{}: {warning}", program.program_id);
    }
    let dsns = crate::jcl::program_dsns(program, jobs);
    let layouts = bindings.layouts(&data, &dsns);
    if cpy {
        copybook::write(out, &program.program_id, &layouts)
    } else {
        csv(out, &layouts, hide)
    }
}

fn csv(out: impl Write, layouts: &[Layout<'_>], hide: bool) -> io::Result<()> {
    let mut writer = csv::Writer::from_writer(out);
    if !layouts.is_empty() {
        writer.write_record([
            "Direction",
            "File (FD)",
            "Record",
            "Source",
            "Ref",
            "Level",
            "Field Name",
            "Type",
            "Start",
            "End",
            "Length",
            "Picture",
            "Usage",
            "Redefines",
            "Occurs",
            "Level 88 Conditions",
            "DSN",
        ])?;
    }
    for l in layouts {
        let source = l.source_label();
        let mut number = 0;
        for root in l.roots() {
            let mut stack = vec![(root, 0)];
            while let Some((f, depth)) = stack.pop() {
                if hide && f.is_filler {
                    continue;
                }
                stack.extend(f.children.iter().rev().map(|c| (c, depth + 1)));
                number += 1;
                let offset = (f.byte_offset - root.byte_offset).max(0);
                let conditions = f
                    .conditions88
                    .iter()
                    .map(|c| {
                        format!(
                            "{}={}",
                            c.name.as_deref().unwrap_or_default(),
                            c.values.join(",")
                        )
                    })
                    .collect::<Vec<_>>()
                    .join("; ");
                writer.write_record([
                    l.direction.label(),
                    l.file,
                    &l.root.name,
                    &source,
                    &number.to_string(),
                    &format!("{:02}", f.level),
                    &format!("{}{}", "  ".repeat(depth), f.name),
                    file_manager_type(f),
                    &(offset + 1).to_string(),
                    &(offset + f.byte_length.max(1)).to_string(),
                    &f.byte_length.to_string(),
                    f.pic.as_deref().unwrap_or_default(),
                    &f.usage,
                    f.redefines.as_deref().unwrap_or_default(),
                    &occurs(f),
                    &conditions,
                    &l.dsn,
                ])?;
            }
        }
    }
    writer.flush()
}
