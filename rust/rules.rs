use regex::{Regex, RegexBuilder};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, HashSet},
    fs, io,
    path::Path,
};

fn default_true() -> bool {
    true
}

fn default_runtime_modules() -> Vec<String> {
    ["CEE3ABD", "ILBOABN0", "ABNDPROC", "ABORT", "CANCL"]
        .into_iter()
        .map(str::to_owned)
        .collect()
}

fn default_strict_paragraphs() -> Vec<String> {
    [
        "999-ABEND",
        "999-ABEND-EXIT",
        "9999-ABEND",
        "ABEND-ROUTINE",
        "ABEND-HANDLING",
        "FATAL-ERROR",
    ]
    .into_iter()
    .map(str::to_owned)
    .collect()
}

fn default_paragraph_patterns() -> Vec<String> {
    [
        r"^.*-ABEND(?:-EXIT)?$",
        r"^.*-FATAL(?:-ERROR)?$",
        r"^.*-KILL$",
        r"^.*-ABORT$",
        r"^.*-CANCEL$",
    ]
    .into_iter()
    .map(str::to_owned)
    .collect()
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ParagraphNamingRules {
    #[serde(default = "default_strict_paragraphs")]
    pub strict: Vec<String>,
    #[serde(default = "default_paragraph_patterns")]
    pub patterns: Vec<String>,
}

impl Default for ParagraphNamingRules {
    fn default() -> Self {
        Self {
            strict: default_strict_paragraphs(),
            patterns: default_paragraph_patterns(),
        }
    }
}

#[derive(Debug, Clone, Copy, Deserialize, Serialize, PartialEq, Eq)]
pub struct SyntaxPrimitives {
    #[serde(default = "default_true")]
    pub stop_run: bool,
    #[serde(default = "default_true")]
    pub goback: bool,
    #[serde(default = "default_true")]
    pub exit_program: bool,
    #[serde(default = "default_true")]
    pub exec_cics_return: bool,
    #[serde(default = "default_true")]
    pub exec_cics_abend: bool,
}

impl Default for SyntaxPrimitives {
    fn default() -> Self {
        Self {
            stop_run: true,
            goback: true,
            exit_program: true,
            exec_cics_return: true,
            exec_cics_abend: true,
        }
    }
}

#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct StatementRules {
    #[serde(default)]
    pub syntax_primitives: SyntaxPrimitives,
}

#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct ProgramOverrideRules {
    #[serde(default)]
    pub terminal_paragraphs: Vec<String>,
    #[serde(default)]
    pub non_terminal_paragraphs: Vec<String>,
    #[serde(default)]
    pub runtime_modules: Vec<String>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
struct RawRules {
    #[serde(default)]
    version: Option<String>,
    #[serde(default = "default_runtime_modules")]
    runtime_modules: Vec<String>,
    #[serde(default)]
    paragraph_names: ParagraphNamingRules,
    #[serde(default)]
    statement_rules: StatementRules,
    #[serde(default)]
    programs: BTreeMap<String, ProgramOverrideRules>,
}

impl Default for RawRules {
    fn default() -> Self {
        Self {
            version: None,
            runtime_modules: default_runtime_modules(),
            paragraph_names: ParagraphNamingRules::default(),
            statement_rules: StatementRules::default(),
            programs: BTreeMap::new(),
        }
    }
}

#[derive(Debug, Clone)]
pub struct Rules {
    raw: RawRules,
    compiled_patterns: Vec<Regex>,
    programs_upper: BTreeMap<String, ProgramOverrideRules>,
    fingerprint: [u8; 32],
}

impl Rules {
    pub fn from_file(path: &Path) -> io::Result<Self> {
        let text = fs::read_to_string(path)?;
        Self::from_yaml(&text).map_err(|e| {
            io::Error::new(
                io::ErrorKind::InvalidData,
                format!("{}: {e}", path.display()),
            )
        })
    }

    pub fn from_yaml(yaml: &str) -> Result<Self, String> {
        let raw: RawRules = serde_yaml_ng::from_str::<Option<RawRules>>(yaml)
            .map_err(|e| format!("invalid YAML rules: {e}"))?
            .unwrap_or_default();
        let mut compiled_patterns = Vec::with_capacity(raw.paragraph_names.patterns.len());
        for pattern in &raw.paragraph_names.patterns {
            let compiled = RegexBuilder::new(pattern)
                .case_insensitive(true)
                .build()
                .map_err(|e| format!("invalid paragraph pattern '{pattern}': {e}"))?;
            compiled_patterns.push(compiled);
        }
        let mut programs_upper = BTreeMap::new();
        for (id, ov) in &raw.programs {
            let key = id.trim().to_ascii_uppercase();
            if key.is_empty() {
                return Err("programs override contains an empty program ID".into());
            }
            if programs_upper.insert(key.clone(), ov.clone()).is_some() {
                return Err(format!(
                    "duplicate case-insensitive program override '{key}'"
                ));
            }
        }
        let canonical = serde_json::to_vec(&raw).map_err(|e| e.to_string())?;
        let fingerprint = *blake3::hash(&canonical).as_bytes();
        Ok(Self {
            raw,
            compiled_patterns,
            programs_upper,
            fingerprint,
        })
    }

    pub fn fingerprint(&self) -> &[u8; 32] {
        &self.fingerprint
    }
}

pub struct EffectiveRules<'a> {
    primitives: SyntaxPrimitives,
    runtime_modules: HashSet<String>,
    strict_paragraphs: HashSet<String>,
    excluded_paragraphs: HashSet<String>,
    patterns: &'a [Regex],
}

impl EffectiveRules<'static> {
    /// Conservative built-in semantics when no `--rules` file is supplied.
    pub fn conservative() -> Self {
        Self {
            primitives: SyntaxPrimitives::default(),
            runtime_modules: HashSet::new(),
            strict_paragraphs: HashSet::new(),
            excluded_paragraphs: HashSet::new(),
            patterns: &[],
        }
    }
}

impl<'a> EffectiveRules<'a> {
    pub fn for_program(rules: Option<&'a Rules>, program_id: &str) -> Self {
        let Some(rules) = rules else {
            return EffectiveRules::conservative();
        };
        let key = program_id.trim().to_ascii_uppercase();
        let ov = rules.programs_upper.get(&key);
        let normalize = |s: &String| s.trim().to_ascii_uppercase();
        let excluded_paragraphs = ov
            .map(|o| o.non_terminal_paragraphs.iter().map(normalize).collect())
            .unwrap_or_default();
        let mut strict_paragraphs: HashSet<String> = rules
            .raw
            .paragraph_names
            .strict
            .iter()
            .map(normalize)
            .collect();
        if let Some(o) = ov {
            strict_paragraphs.extend(o.terminal_paragraphs.iter().map(normalize));
        }
        let mut runtime_modules: HashSet<String> =
            rules.raw.runtime_modules.iter().map(normalize).collect();
        if let Some(o) = ov {
            runtime_modules.extend(o.runtime_modules.iter().map(normalize));
        }
        Self {
            primitives: rules.raw.statement_rules.syntax_primitives,
            runtime_modules,
            strict_paragraphs,
            excluded_paragraphs,
            patterns: &rules.compiled_patterns,
        }
    }

    pub fn primitives(&self) -> SyntaxPrimitives {
        self.primitives
    }

    pub fn is_terminal_routine(&self, name: &str) -> bool {
        let clean = name.trim().to_ascii_uppercase();
        if self.excluded_paragraphs.contains(&clean) {
            return false;
        }
        self.strict_paragraphs.contains(&clean) || self.patterns.iter().any(|p| p.is_match(&clean))
    }

    pub fn is_runtime_abend_module(&self, module: &str) -> bool {
        let clean = module
            .trim()
            .trim_matches(['\'', '"'])
            .trim()
            .to_ascii_uppercase();
        self.runtime_modules.contains(&clean)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn conservative_defaults_apply_no_naming_or_runtime_heuristics() {
        let eff = EffectiveRules::for_program(None, "ANYPGM");
        assert!(eff.primitives().stop_run);
        assert!(eff.primitives().goback);
        assert!(eff.primitives().exit_program);
        assert!(!eff.is_terminal_routine("999-ABEND"));
        assert!(!eff.is_runtime_abend_module("CEE3ABD"));
    }

    #[test]
    fn yaml_rules_apply_defaults_overrides_and_non_terminal_precedence() {
        let yaml = r#"
version: "1.0"
runtime_modules:
  - CEE3ABD
  - CUSTOMABN
paragraph_names:
  strict:
    - 999-ABEND
  patterns:
    - "^.*-FATAL$"
statement_rules:
  syntax_primitives:
    exit_program: false
programs:
  myprog:
    terminal_paragraphs:
      - 888-STOP
    non_terminal_paragraphs:
      - 999-ABEND
      - SAFE-FATAL
    runtime_modules:
      - PROGABN
"#;
        let rules = Rules::from_yaml(yaml).unwrap();
        let eff = EffectiveRules::for_program(Some(&rules), "MYPROG");
        assert!(!eff.primitives().exit_program);
        assert!(eff.primitives().goback);
        assert!(eff.is_runtime_abend_module("CEE3ABD"));
        assert!(eff.is_runtime_abend_module("'PROGABN'"));
        assert!(eff.is_terminal_routine("888-STOP"));
        // Excluded overrides both strict and pattern rules.
        assert!(!eff.is_terminal_routine("999-ABEND"));
        assert!(!eff.is_terminal_routine("SAFE-FATAL"));
        assert!(eff.is_terminal_routine("REAL-FATAL"));

        let other = EffectiveRules::for_program(Some(&rules), "OTHER");
        assert!(other.is_terminal_routine("999-ABEND"));
        assert!(!other.is_terminal_routine("888-STOP"));
        assert!(!other.is_runtime_abend_module("PROGABN"));
    }

    #[test]
    fn invalid_yaml_or_regex_fails_fast_and_fingerprints_distinguish_rules() {
        assert!(Rules::from_yaml("runtime_modules: [unclosed").is_err());
        assert!(Rules::from_yaml("paragraph_names:\n  patterns:\n    - '[unclosed'\n").is_err());
        let a = Rules::from_yaml("runtime_modules: [CEE3ABD]\n").unwrap();
        let b = Rules::from_yaml("runtime_modules: [OTHER]\n").unwrap();
        assert_ne!(a.fingerprint(), b.fingerprint());
    }

    #[test]
    fn duplicate_case_insensitive_program_keys_fail_and_empty_yaml_uses_defaults() {
        let dup = "programs:\n  myprog:\n    terminal_paragraphs: [A]\n  MYPROG:\n    terminal_paragraphs: [B]\n";
        assert!(Rules::from_yaml(dup).is_err());
        for empty in ["", "# comment only\n", "---\n...\n", "null\n"] {
            let rules = Rules::from_yaml(empty).unwrap();
            let eff = EffectiveRules::for_program(Some(&rules), "ANY");
            assert!(eff.is_runtime_abend_module("CEE3ABD"));
        }
    }
}
