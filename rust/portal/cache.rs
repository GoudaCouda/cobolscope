// Only successful program units are reusable. Re-run the pinned preprocessor
// on every lookup so include order, SQL INCLUDE, wrappers and resolution
// errors have exactly the same semantics as a clean parse.
use super::{Options, Summary};
use blake3::{Hash, Hasher};
use cobol_rs::{
    preprocessor::{preprocess_file, PreprocessParams},
    ParseOptions,
};
use std::{
    collections::HashSet,
    fs,
    io::{self, Write},
    path::{Path, PathBuf},
    sync::atomic::{AtomicU64, Ordering},
    thread,
};

pub(super) struct Cache<'a> {
    dir: &'a Path,
    build: Hash,
}
#[derive(PartialEq)]
pub(super) struct Slot {
    path: PathBuf,
    key: Hash,
}

impl<'a> Cache<'a> {
    pub fn open(
        dir: &'a Path,
        options: &Options<'_>,
        jcl_digest: Option<[u8; 32]>,
    ) -> io::Result<Self> {
        fs::create_dir_all(dir)?;
        // The executable covers the parser revision, compiled features and renderer.
        let mut build = Hasher::new();
        build.update_reader(fs::File::open(std::env::current_exe()?)?)?;
        serde_json::to_writer(
            &mut build,
            &(
                options.hide_fillers,
                options.graphs,
                options.include_xlsx,
                options.parser.ignore_syntax_errors,
                format!("{:?}", options.parser.format),
                options.rules.map(|r| r.fingerprint().as_slice()),
                jcl_digest.as_ref().map(|d| d.as_slice()),
            ),
        )?;
        Ok(Self {
            dir,
            build: build.finalize(),
        })
    }

    pub fn clear(&self) -> io::Result<usize> {
        self.prune(&HashSet::new())
    }

    pub fn prune(&self, active: &HashSet<PathBuf>) -> io::Result<usize> {
        let mut removed = 0;
        for entry in fs::read_dir(self.dir)? {
            let entry = entry?;
            let path = entry.path();
            if entry.file_type()?.is_file()
                && path.extension().is_some_and(|ext| ext == "unit")
                && !active.contains(&path)
            {
                fs::remove_file(&path)?;
                removed += 1;
            }
        }
        Ok(removed)
    }

    pub fn prepare(&self, path: &Path, parser: &ParseOptions) -> Option<Slot> {
        // Match cobol-rs's native stack for recursive expansion. On failure
        // let analyze_file supply its normal diagnostic and partial result.
        thread::scope(|scope| {
            thread::Builder::new()
                .stack_size(16 * 1024 * 1024)
                .spawn_scoped(scope, || self.fingerprint(path, parser))
                .ok()?
                .join()
                .ok()?
        })
    }

    pub(super) fn fingerprint(&self, path: &Path, parser: &ParseOptions) -> Option<Slot> {
        let mut warnings = Vec::new();
        let slot = self.fingerprint_with_warnings(path, parser, &mut warnings);
        for warning in warnings {
            eprintln!("{warning}");
        }
        slot
    }

    pub(super) fn fingerprint_with_warnings(
        &self,
        path: &Path,
        parser: &ParseOptions,
        warnings: &mut Vec<String>,
    ) -> Option<Slot> {
        let params = PreprocessParams {
            format: parser.format,
            directories: &parser.copybook_dirs,
            extensions: &parser.copybook_extensions,
            ignore_syntax_errors: parser.ignore_syntax_errors,
            resolver: parser.copybook_resolver.as_deref(),
        };
        let prep = preprocess_file(path, &params).ok()?;
        let map = prep.source_map;
        let sources = crate::source::mapped_copybooks_with_warnings(
            &map,
            &parser.copybook_dirs,
            &map.primary_source_file,
            warnings,
        );
        let mut h = Hasher::new_keyed(self.build.as_bytes());
        h.update(blake3::hash(&fs::read(path).ok()?).as_bytes());
        h.update(blake3::hash(prep.code.as_bytes()).as_bytes());
        serde_json::to_writer(&mut h, &(&map.primary_source_file, sources)).ok()?;
        for e in map.entries {
            serde_json::to_writer(
                &mut h,
                &(
                    e.prep_start_line,
                    e.prep_end_line,
                    e.source_file,
                    e.orig_start_line,
                    e.orig_end_line,
                    e.include_line,
                ),
            )
            .ok()?;
        }
        let location = blake3::hash(
            std::path::absolute(path)
                .ok()?
                .as_os_str()
                .as_encoded_bytes(),
        );
        Some(Slot {
            path: self.dir.join(format!("{}.unit", location.to_hex())),
            key: h.finalize(),
        })
    }
}

impl Slot {
    pub fn path(&self) -> &Path {
        &self.path
    }

    // File format: digest of input key + payload, one JSON summary line, then the exact unit script.
    // A mismatch (including truncation or corruption) is a miss. Use a trusted private cache.
    pub fn read(&self) -> Option<(Summary, Vec<u8>)> {
        let mut bytes = fs::read(&self.path).ok()?;
        let (digest, body) = bytes.split_at_checked(32)?;
        if blake3::keyed_hash(self.key.as_bytes(), body).as_bytes() != digest {
            return None;
        }
        let end = body.iter().position(|&b| b == b'\n')?;
        let summary = serde_json::from_slice(&body[..end]).ok()?;
        bytes.drain(..32 + end + 1);
        Some((summary, bytes))
    }

    pub fn store(&self, summary: &Summary, script: &[u8]) -> io::Result<()> {
        let mut header = serde_json::to_vec(summary)?;
        header.push(b'\n');
        let mut h = Hasher::new_keyed(self.key.as_bytes());
        h.update(&header).update(script);
        static NEXT_TMP: AtomicU64 = AtomicU64::new(0);
        let tmp = self.path.with_extension(format!(
            "{}.{}.tmp",
            std::process::id(),
            NEXT_TMP.fetch_add(1, Ordering::Relaxed)
        ));
        let mut file = fs::File::create_new(&tmp)?;
        let result = (|| {
            file.write_all(h.finalize().as_bytes())?;
            file.write_all(&header)?;
            file.write_all(script)?;
            file.flush()?;
            drop(file);
            fs::rename(&tmp, &self.path)
        })();
        if result.is_err() {
            let _ = fs::remove_file(tmp);
        }
        result
    }
}
