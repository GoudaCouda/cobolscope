use super::*;
use serde_json::{json, Value};

fn rows(source: &str, name: &str, hide: bool) -> Vec<Value> {
    let program = cobol_rs::analyze_str(source, name, &ParseOptions::default()).unwrap();
    let mut bytes = Vec::new();
    dictionary::write(&program, source, hide, &mut bytes).unwrap();
    serde_json::from_slice::<Value>(&bytes).unwrap()["fields"]
        .as_array()
        .unwrap()
        .clone()
}

#[test]
fn qualified_names_keep_distinct_nested_references() {
    let fields = rows(
        include_str!("../tests/grammar_probe/fixtures/QUALIFIED-FLOW.cbl"),
        "QUALIFIED-FLOW.cbl",
        false,
    );
    let codes: Vec<_> = fields.iter().filter(|f| f["name"] == "WS-CODE").collect();
    assert_eq!(codes.len(), 2);
    assert_eq!(codes[0]["qualified_name"], "LEFT-REC.WS-CODE");
    assert_eq!(codes[0]["references"], json!(["MAIN-PARA", "LOG-PARA"]));
    assert_eq!(codes[1]["references"], json!(["MAIN-PARA"]));
    assert_eq!(codes[0]["conditions_88"][0]["name"], "WS-READY");
}

#[test]
fn group_move_projects_only_overlapping_bytes_and_keeps_hidden_storage() {
    let source = "       IDENTIFICATION DIVISION.
       PROGRAM-ID. PROJECTED.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 SOURCE-REC.
           05 PART-A PIC XX.
           05 FILLER PIC X.
           05 PART-B PIC XX.
       01 DEST-REC.
           05 PART-C PIC XXX.
       PROCEDURE DIVISION.
       MAIN-PARA.
           MOVE SOURCE-REC TO DEST-REC
           STOP RUN.";
    let fields = rows(source, "PROJECTED.cbl", true);
    assert_eq!(fields.len(), 5);
    assert_eq!(fields[0]["child_count"], 2);
    assert_eq!(fields[1]["references"], json!(["MAIN-PARA"]));
    assert_eq!(fields[2]["start_pos"], 4);
    assert_eq!(fields[2]["references"], json!([]));
    assert_eq!(fields[2]["tree_guides"], json!(["elbow"]));
    assert_eq!(fields[4]["references"], json!(["MAIN-PARA"]));
}

#[test]
fn sql_hosts_and_indicators_exclude_quoted_text() {
    let fields = rows(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. HOSTS.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-RESULT PIC X.
       01 WS-IND PIC S9(4) COMP.
       01 WS-OTHER PIC X.
       PROCEDURE DIVISION.
       LOOKUP-PARA.
           EXEC SQL
             SELECT ':WS-OTHER' INTO :WS-RESULT :WS-IND FROM T
           END-EXEC
           GOBACK.",
        "HOSTS.cbl",
        false,
    );
    assert_eq!(fields[0]["references"], json!(["LOOKUP-PARA"]));
    assert_eq!(fields[1]["references"], json!(["LOOKUP-PARA"]));
    assert_eq!(fields[2]["references"], json!([]));
}
