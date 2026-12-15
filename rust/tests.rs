use super::*;
use serde_json::{json, Value};

fn rows(source: &str, name: &str, hide: bool) -> Vec<Value> {
    let program = cobol_rs::analyze_str(source, name, &ParseOptions::default()).unwrap();
    let mut bytes = Vec::new();
    dictionary::write(&program, source, hide, DictionaryFormat::Json, &mut bytes).unwrap();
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

#[test]
fn source_identity_uses_the_input_file_not_program_id_or_stem() {
    let path = PathBuf::from("tests/fixtures/bank_of_z/cobol/GETCOMPY.cbl");
    let opts = ParseOptions {
        copybook_dirs: vec!["tests/fixtures/bank_of_z/copy".into()],
        ..Default::default()
    };
    let program = analyze_file(&path, &opts).unwrap();
    let mut bytes = Vec::new();
    dictionary::write(
        &program,
        &fs::read_to_string(path).unwrap(),
        false,
        DictionaryFormat::Json,
        &mut bytes,
    )
    .unwrap();
    let data: Value = serde_json::from_slice(&bytes).unwrap();
    let fields = &data["fields"];
    assert_eq!(fields[0]["is_from_copybook"], false);
    assert_eq!(fields[1]["source_file"], "GETCOMPY.cpy");
    assert_eq!(fields[1]["is_from_copybook"], true);
    assert_eq!(fields[1]["copy_line"], 31);
}

#[test]
fn packed_and_floating_types_on_a_renamed_main_file() {
    let fields = rows(
        include_str!("../tests/fixtures/TEST-DATA-DICT.cbl"),
        "different.cbl",
        false,
    );
    let fm = |name: &str| &fields.iter().find(|f| f["name"] == name).unwrap()["fm_type"];
    assert_eq!(fm("WS-COMP3-PACKED-ODD"), "PD");
    assert_eq!(fm("WS-COMP-1-FLOAT"), "FP");
    assert_eq!(fm("WS-COMP-2-FLOAT"), "FP");
    assert_eq!(fm("WS-COMP-HALFWORD"), "BI");
    assert!(fields.iter().all(|f| f["is_from_copybook"] == false));
}

#[test]
fn html_keeps_source_as_inert_json() {
    let source = "       IDENTIFICATION DIVISION.
       PROGRAM-ID. SAFE.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 TEXT-FIELD PIC X(9) VALUE '</script>'.
       PROCEDURE DIVISION.
       MAIN-PARA.
           DISPLAY TEXT-FIELD
           GOBACK.";
    let program = cobol_rs::analyze_str(source, "safe.cbl", &ParseOptions::default()).unwrap();
    let mut html = Vec::new();
    dictionary::write(&program, source, false, DictionaryFormat::Html, &mut html).unwrap();
    let html = String::from_utf8(html).unwrap();
    let json = html
        .split_once("type=\"application/json\">")
        .unwrap()
        .1
        .split_once("</script>")
        .unwrap()
        .0;
    let data: Value = serde_json::from_str(json).unwrap();
    assert_eq!(data["source"], source);
    assert_eq!(data["ws_bytes"], 9);
    assert_eq!(data["paragraph_locations"]["MAIN-PARA"]["start_line"], 7);
    assert_eq!(data["fields"][0]["references"], json!(["MAIN-PARA"]));
}
