//! Presentation hints only. Flow and symbol resolution never consume these labels.
use super::{terminal, Routine, StatementAsg};
use serde::Serialize;
use std::collections::BTreeMap;

#[derive(Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Role {
    MainDriver,
    RoutineExit,
    ErrorHandling,
    Termination,
    Initialization,
    DatabaseIo,
    TableLookup,
    FileIo,
    BusinessLogic,
}

#[derive(Default)]
pub(super) struct Profile {
    pub operations: BTreeMap<&'static str, usize>,
    search: bool,
    stops: bool,
}

impl Profile {
    pub fn observe(&mut self, stmt: &StatementAsg, rules: &crate::rules::EffectiveRules<'_>) {
        let operation = match stmt.stmt_type.as_str() {
            "READ" => "READ",
            "WRITE" => "WRITE",
            "REWRITE" => "REWRITE",
            "DELETE" => "DELETE",
            "OPEN" => "OPEN",
            "CLOSE" => "CLOSE",
            "START" => "START",
            "CALL" => "CALL",
            "EXEC_SQL" => "SQL",
            "EXEC_SQLIMS" => "SQLIMS",
            "EXEC_CICS" => {
                // The parser can group several adjacent commands into one statement.
                let commands = super::cics_commands(stmt).count();
                *self.operations.entry("CICS").or_default() += commands.max(1);
                return;
            }
            verb => {
                self.search |= verb == "SEARCH";
                self.stops |= matches!(verb, "STOP" | "GOBACK") && terminal(stmt, rules);
                return;
            }
        };
        *self.operations.entry(operation).or_default() += 1;
    }

    pub fn role(
        &self,
        routine: &Routine<'_>,
        entry: bool,
        count: usize,
        rules: &crate::rules::EffectiveRules<'_>,
    ) -> Role {
        use Role::*;
        if entry {
            return MainDriver;
        }
        if rules.is_terminal_routine(routine.name) {
            return ErrorHandling;
        }
        let name = routine.name.to_ascii_uppercase();
        let section = routine.section.unwrap_or_default().to_ascii_uppercase();
        let labels = [name.as_str(), section.as_str()];
        let contains = |text: &str| labels.iter().any(|s| s.contains(text));
        let has = |tokens: &[&str]| {
            labels
                .iter()
                .any(|s| s.split(['-', '_']).any(|word| tokens.contains(&word)))
        };
        let phrase = |text: &str| {
            labels.iter().any(|s| {
                s.match_indices(text).any(|(i, _)| {
                    let after = i + text.len();
                    (i == 0 || s[..i].ends_with(['-', '_']))
                        && (after == s.len() || s[after..].starts_with(['-', '_']))
                })
            })
        };
        let driver = |s: &str| {
            let prefix = s.split(['-', '_']).next().unwrap_or_default();
            matches!(prefix, "MAIN" | "DRIVER" | "MAINLINE" | "ENTRY")
                || s == "PREMIERE"
                || (prefix.len() >= 3
                    && matches!(prefix.trim_start_matches('0'), "" | "10" | "100"))
        };
        let plain_exit = matches!(routine.body, [stmt] if stmt.stmt_type == "EXIT"
            && stmt.raw_text.trim().trim_end_matches('.').eq_ignore_ascii_case("EXIT"));
        if name.ends_with("-EXIT") || name.ends_with("_EXIT") || name.ends_with("99") || plain_exit
        {
            RoutineExit
        } else if contains("ERROR")
            || contains("ABEND")
            || has(&[
                "ERR",
                "EXCEPTION",
                "RECOVERY",
                "TRAP",
                "DIAG",
                "FATAL",
                "KILL",
                "CANCEL",
            ])
        {
            ErrorHandling
        } else if !contains("EXIT")
            && (labels.into_iter().any(driver) || name.contains("ALT-ENTRY"))
        {
            MainDriver
        } else if (self.stops && count <= 10)
            || contains("GET-ME-OUT")
            || phrase("WRAP-UP")
            || phrase("CLOSE-PROCESS")
            || has(&["WRAPUP", "CLEANUP", "SHUTDOWN", "FINISH"])
        {
            Termination
        } else if phrase("START-UP")
            || has(&[
                "HSKP",
                "HOUSEKEEP",
                "INIT",
                "OPEN",
                "SETUP",
                "STARTUP",
                "PREP",
            ])
        {
            Initialization
        } else if ["SQL", "SQLIMS", "CICS"]
            .iter()
            .any(|k| self.operations.contains_key(k))
            || phrase("UPDATE-DB")
            || has(&[
                "ADABAS", "SQL", "CICS", "DB2", "IMS", "FIND", "SELECT", "INSERT",
            ])
        {
            DatabaseIo
        } else if self.search || has(&["TBL", "TABLE", "SEARCH", "LOOKUP", "GENTBL", "DECODE"]) {
            TableLookup
        } else if self.operations.keys().any(|&k| k != "CALL")
            || has(&[
                "READ", "WRITE", "REWRITE", "DELETE", "FETCH", "GET", "PUT", "CLOSE", "FILE",
                "REPORT", "HEADING", "DETAIL",
            ])
        {
            FileIo
        } else {
            BusinessLogic
        }
    }
}
