use super::*;
use serde_json::{json, Value};

fn rows(source: &str, name: &str, hide: bool) -> Vec<Value> {
    let program = cobol_rs::analyze_str(source, name, &ParseOptions::default()).unwrap();
    let mut bytes = Vec::new();
    dictionary::write(
        &program,
        source,
        hide,
        DictionaryFormat::Json,
        false,
        &[],
        &mut bytes,
    )
    .unwrap();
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
    assert_eq!(fields[2]["parent_id"], fields[0]["id"]);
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
        false,
        &opts.copybook_dirs,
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
    dictionary::write(
        &program,
        source,
        false,
        DictionaryFormat::Html,
        false,
        &[],
        &mut html,
    )
    .unwrap();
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

fn graph_for(source: &str) -> graph::Graph {
    let program = cobol_rs::analyze_str(source, "graph.cbl", &ParseOptions::default()).unwrap();
    graph::build(&program)
}

#[test]
fn dispatch_targets_first_paragraph_and_keeps_out_of_range_fallthrough() {
    use graph::Kind::*;
    let graph = graph_for(include_str!(
        "../tests/grammar_probe/fixtures/SECTION-DISPATCH.cbl"
    ));
    let name = |id: &str| {
        graph
            .nodes
            .iter()
            .find(|node| node.id == id)
            .unwrap()
            .name
            .as_str()
    };
    let actual: Vec<_> = graph
        .edges
        .iter()
        .map(|edge| {
            (
                name(&edge.transfer.source),
                edge.transfer.edge_type,
                name(&edge.target),
            )
        })
        .collect();
    assert_eq!(
        actual,
        [
            ("MAIN-SEC", Fallthrough, "MAIN-PARA"),
            ("MAIN-PARA", Perform, "WORK-PARA"),
            ("MAIN-PARA", GoTo, "CHOICE-A"),
            ("MAIN-PARA", GoTo, "CHOICE-B"),
            ("WORK-PARA", Fallthrough, "CHOICE-A"),
        ]
    );
    assert_eq!(graph.edges[1].transfer.operand, "WORK-SEC");
    assert!(graph.unresolved.is_empty());
    assert_eq!(
        graph
            .analysis
            .fallthrough
            .iter()
            .copied()
            .collect::<Vec<_>>(),
        // WORK-SEC reaches CHOICE-A and GOBACK before the computed GO TO.
        [(0, 1), (3, 4)]
    );
    assert!(graph.analysis.returns.is_empty());
    assert_eq!(json!(graph.nodes[2].reachability), "unreachable");
}

#[test]
fn reachable_computed_goto_keeps_out_of_range_fallthrough() {
    use graph::Kind::*;
    let graph = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. GOTODP.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-X PIC 9.
       PROCEDURE DIVISION.
       MAIN-PARA.
           GO TO TARGET-A DEPENDING ON WS-X.
       FALLBACK.
           GOBACK.
       TARGET-A.
           GOBACK.",
    );
    assert!(
        graph.analysis.fallthrough.contains(&(0, 1)),
        "pushdown solver should record out-of-range fallthrough on reachable GO TO DEPENDING ON"
    );
    assert!(
        graph
            .edges
            .iter()
            .any(|e| e.transfer.edge_type == Fallthrough && e.transfer.operand == "FALLBACK"),
        "graph edges should include validated out-of-range fallthrough"
    );
}

#[test]
fn range_end_is_not_a_second_call_or_a_fixed_return_edge() {
    let g = graph_for(include_str!(
        "../tests/grammar_probe/fixtures/RANGE-EXEC.cbl"
    ));
    let ret = g.analysis.returns.first().unwrap();
    assert_eq!(
        (ret.caller, ret.call_line, ret.end, ret.resume_line),
        (0, 8, 3, Some(9))
    );
    assert_eq!(
        g.analysis.fallthrough.iter().copied().collect::<Vec<_>>(),
        [(1, 2), (2, 3)]
    );
    assert_eq!(g.nodes[0].successors, ["FIRST-PARA"]);
    assert_eq!(g.edges[0].transfer.edge_type, graph::Kind::PerformThru);
    assert_eq!(g.edges[0].transfer.thru.as_deref(), Some("LAST-PARA"));
    assert_eq!(g.nodes[1].successors, ["MIDDLE-PARA"]);
    assert_eq!(g.nodes[2].successors, ["LAST-PARA"]);
    assert!(g.nodes[3].successors.is_empty());
}

#[test]
fn distinct_sites_do_not_create_false_static_bindings() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. SITES.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 TARGET-NAME PIC X(8).
       PROCEDURE DIVISION.
           PERFORM WORK-PARA
           PERFORM WORK-PARA
           IF TARGET-NAME = SPACE
              CALL 'FIXED'
              GOBACK
           ELSE
              CALL TARGET-NAME
              GO TO MISSING
           END-IF.
       WORK-PARA.
           PERFORM WORK-PARA
           GOBACK.",
    );
    assert_eq!(g.nodes.len(), 2);
    assert!(g.nodes[0].is_entry);
    assert_eq!(g.nodes[0].external_calls, ["FIXED"]);
    assert_eq!(g.nodes[0].calls.len(), 2);
    assert!(g.nodes[0].calls[1].dynamic);
    assert_eq!(g.unresolved.len(), 1);
    assert_eq!(g.unresolved[0].operand, "MISSING");
    let lines: Vec<_> = g.edges.iter().map(|e| e.transfer.line_number).collect();
    assert_eq!(lines, [7, 8, 17]);
    assert_eq!(g.edges[2].transfer.source, g.edges[2].target);
}

#[test]
fn declaratives_are_not_program_entry_or_ordinary_fallthrough() {
    let g = graph_for(include_str!("../tests/fixtures/TEST-GRAPH-EDGE-CASES.cbl"));
    let entry = g.nodes.iter().find(|n| n.is_entry).unwrap();
    assert_eq!(entry.name, "0000-START");
    assert_eq!(
        entry.successors,
        ["2000-CALC-SECTION", "4000-DISPATCH", "3000-ROUTINE"]
    );
    let handler = g.nodes.iter().find(|n| n.name == "ERROR-LOG-PARA").unwrap();
    assert!(handler.is_declarative && handler.called_by.is_empty());
}

#[test]
fn repeated_performs_resume_at_distinct_continuations() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. RETURNS.
       PROCEDURE DIVISION.
       MAIN.
           PERFORM WORKER
           PERFORM WORKER
           GOBACK.
       WORKER.
           EXIT.
       STRANDED.
           STOP RUN.",
    );
    let sites: Vec<_> = g
        .analysis
        .returns
        .iter()
        .map(|r| (r.caller, r.call_line, r.end, r.resume_line))
        .collect();
    assert_eq!(sites, [(0, 5, 1, Some(6)), (0, 6, 1, Some(7))]);
    assert!(g.analysis.fallthrough.is_empty());
    assert_eq!(json!(g.nodes[2].reachability), "unreachable");
}

#[test]
fn performed_sections_return_only_from_their_end() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. SECTIONS.
       PROCEDURE DIVISION.
       MAIN.
           PERFORM CALC
           PERFORM FINISH
           PERFORM AFTER-STOP.
       CALC SECTION.
       FIRST-PARA.
           DISPLAY 'X'.
       LAST-PARA.
           EXIT.
       FINISH SECTION.
           STOP RUN.
       AFTER-STOP.
           DISPLAY 'Y'.",
    );
    assert_eq!(g.analysis.returns.len(), 1);
    let ret = g.analysis.returns.first().unwrap();
    assert_eq!(g.nodes[ret.end].name, "LAST-PARA");
    assert_eq!(ret.resume_line, Some(6));
    assert_eq!(
        g.analysis.fallthrough.iter().copied().collect::<Vec<_>>(),
        [(1, 2)]
    );
    assert_eq!(json!(g.nodes.last().unwrap().reachability), "unreachable");
}

#[test]
fn exit_paragraph_in_perform_thru_does_not_fall_through_and_inherits_section_label() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. SECTEST.
       PROCEDURE DIVISION.
       MAIN.
           PERFORM GMOFH000 THRU GMOFH999
           PERFORM POPULATE-TIME-DATE
           GOBACK.
       GMOFH000.
           DISPLAY 'A'.
       GMOFH999.
           EXIT.
       POPULATE-TIME-DATE SECTION.
       PTD010.
           DISPLAY 'B'.
       PTD999.
           EXIT.",
    );
    assert!(g.nodes.iter().any(|n| n.label == "POPULATE-TIME-DATE"));
    assert!(
        !g.edges
            .iter()
            .any(|e| {
                e.transfer.source == "GMOFH999"
                    && e.transfer.edge_type == crate::graph::Kind::Fallthrough
            }),
        "PERFORM THRU exit paragraph must not emit a Fallthrough edge to the next section"
    );
}

#[test]
fn recursive_return_requires_a_base_case() {
    let source = "       IDENTIFICATION DIVISION.
       PROGRAM-ID. RECUR.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 FLAG-VALUE PIC X.
       PROCEDURE DIVISION.
       MAIN.
           PERFORM WORKER
           GO TO DONE-PARA.
       WORKER.
           IF FLAG-VALUE = 'Y'
               PERFORM WORKER
           END-IF.
       DONE-PARA.
           STOP RUN.";
    let g = graph_for(source);
    assert_eq!(g.analysis.returns.len(), 2);
    assert_eq!(json!(g.nodes[2].reachability), "reachable");
    let no_base = graph_for(
        &source
            .replace("IF FLAG-VALUE = 'Y'", "")
            .replace("PERFORM WORKER\n           END-IF.", "PERFORM WORKER."),
    );
    assert!(no_base.analysis.returns.is_empty());
    assert_eq!(json!(no_base.nodes[2].reachability), "unreachable");
}

#[test]
fn exhaustive_single_call_graphs_match_a_stack_interpreter() {
    use cobol_rs::asg::procedure::ParagraphAsg;
    use std::collections::BTreeSet;
    let mut program = cobol_rs::analyze_str(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. SMALL.
       PROCEDURE DIVISION.
       MAIN.
           PERFORM WORKER
           GOBACK.
       WORKER.
           EXIT.",
        "small.cbl",
        &ParseOptions::default(),
    )
    .unwrap();
    let prototype = program.procedure.paragraphs[0].clone();
    // Entry ends in GOBACK. A repeated active routine in this deterministic
    // subset can only recurse forever, so the interpreter never unwinds it.
    for n in 1usize..=4 {
        for mut code in 0..(n + 1).pow(n as u32) {
            let targets: Vec<_> = (0..n)
                .map(|_| {
                    let target = code % (n + 1);
                    code /= n + 1;
                    (target < n).then_some(target)
                })
                .collect();
            let mut stack = vec![0];
            let mut reached = BTreeSet::from([0]);
            let mut returns = BTreeSet::new();
            loop {
                let top = *stack.last().unwrap();
                if let Some(next) = targets[top] {
                    if !reached.insert(next) {
                        break;
                    }
                    stack.push(next);
                } else {
                    while let Some(child) = stack.pop() {
                        if let Some(&parent) = stack.last() {
                            returns.insert((parent, child));
                        }
                    }
                    break;
                }
            }
            program.procedure.paragraphs = targets
                .iter()
                .enumerate()
                .map(|(i, target)| {
                    let mut statements = Vec::new();
                    if let Some(j) = target {
                        let mut call = prototype.statements[0].clone();
                        call.details.target = Some(format!("P{j}"));
                        statements.push(call);
                    }
                    if i == 0 {
                        statements.push(prototype.statements[1].clone());
                    }
                    ParagraphAsg {
                        name: format!("P{i}"),
                        statements,
                        ..prototype.clone()
                    }
                })
                .collect();
            let g = graph::build(&program);
            let actual: BTreeSet<_> = g
                .nodes
                .iter()
                .enumerate()
                .filter_map(|(i, node)| (json!(node.reachability) == "reachable").then_some(i))
                .collect();
            assert_eq!(actual, reached, "{targets:?}");
            assert_eq!(
                g.analysis
                    .returns
                    .iter()
                    .map(|r| (r.caller, r.end))
                    .collect::<BTreeSet<_>>(),
                returns,
                "{targets:?}"
            );
        }
    }
}

#[test]
fn unresolved_jump_does_not_prove_dead_code() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. UNKNOWN-JUMP.
       PROCEDURE DIVISION.
       FIRST-PARA.
           GO TO MISSING-PARA.
       LAST-PARA.
           STOP RUN.",
    );
    assert_eq!(json!(g.nodes[1].reachability), "unknown");
    assert!(g.analysis.uncertain_lines.contains(&5));
}

#[test]
fn cics_abend_handlers_are_not_ordinary_dead_code() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. HANDLER.
       PROCEDURE DIVISION.
       START-PARA.
           EXEC CICS HANDLE ABEND LABEL(HANDLER-PARA) END-EXEC
           EXEC CICS RETURN END-EXEC.
       HANDLER-PARA.
           GOBACK.",
    );
    assert_eq!(g.nodes[0].io_summary["CICS"], 2);
    assert_eq!(json!(g.nodes[1].reachability), "unknown");
    assert!(g.analysis.uncertain_lines.contains(&5));
    assert!(g.analysis.fallthrough.is_empty());
}

#[test]
fn cross_range_diagnostic_points_to_the_transfer_only() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. CROSSING.
       PROCEDURE DIVISION.
       MAIN.
           PERFORM WORKER
           GOBACK.
       WORKER.
           GO TO OUTSIDE-PARA.
       OUTSIDE-PARA.
           DISPLAY 'OUTSIDE'
           GOBACK.",
    );
    assert_eq!(json!(g.analysis.uncertain_lines), json!([8]));
    assert!(g.analysis.returns.is_empty());
}

#[test]
fn routine_roles_respect_precedence_and_count_nested_operations() {
    let graph = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. ROLES.
       PROCEDURE DIVISION.
       START-HERE.
           PERFORM CHECK-RECORDS.
       CHECK-RECORDS.
           IF 1 = 1
               READ CUSTOMER-FILE
               WRITE CUSTOMER-REC
               REWRITE CUSTOMER-REC
               CALL 'LOGIT'
           END-IF.
       CHECK-SUBSYSTEM.
           EXEC CICS SYNCPOINT END-EXEC.
       REPORT-DB2.
           EXEC SQL COMMIT END-EXEC.
       LOOKUP-PRICE.
           DISPLAY 'A'.
       CALCULATE.
           DISPLAY 'READ WRITE ERROR'.
       FINISH-WORK.
           GOBACK.
       ERROR-RECOVERY SECTION.
       INIT-DB2.
           DISPLAY 'ERROR'.
       DONE-HERE.
           EXIT.",
    );
    let nodes = json!(graph.nodes);
    let roles: Vec<_> = nodes
        .as_array()
        .unwrap()
        .iter()
        .map(|n| n["node_type"].as_str().unwrap())
        .collect();
    assert_eq!(
        roles,
        [
            "MAIN_DRIVER",
            "FILE_IO",
            "DATABASE_IO",
            "DATABASE_IO",
            "TABLE_LOOKUP",
            "BUSINESS_LOGIC",
            "TERMINATION",
            "ERROR_HANDLING",
            "ROUTINE_EXIT"
        ]
    );
    assert_eq!(
        nodes[1]["io_summary"],
        json!({"READ":1,"WRITE":1,"REWRITE":1,"CALL":1})
    );
    assert_eq!(nodes[2]["io_summary"], json!({"CICS":1}));
    assert_eq!(nodes[3]["io_summary"], json!({"SQL":1}));
    assert!(nodes[5]["io_summary"].is_null());
}

#[test]
fn chart_preserves_branch_destinations_and_stopping_paths() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. PATHS.
       PROCEDURE DIVISION.
       START-HERE.
           IF 1 = 1
               DISPLAY 'YES'
           ELSE
               STOP RUN
           END-IF
           PERFORM 2 TIMES
               DISPLAY 'BODY'
           END-PERFORM
           GOBACK.",
    );
    let flow = &g.nodes[0].flow;
    let paths = |line| {
        let step = flow
            .iter()
            .find(|s| s.line == line && s.verb != "REPEAT")
            .unwrap();
        step.branches
            .iter()
            .map(|b| (b.via.as_str(), flow[b.to.unwrap()].line))
            .collect::<Vec<_>>()
    };
    assert_eq!(flow[0].line, 5);
    assert_eq!(paths(5), [("true", 6), ("false", 8)]);
    assert_eq!(paths(6), [("", 10)]);
    assert!(paths(8).is_empty());
    assert_eq!(paths(10), [("body", 11)]);
    let back = &flow[flow.iter().find(|s| s.line == 11).unwrap().branches[0]
        .to
        .unwrap()];
    assert_eq!(back.verb, "REPEAT");
    assert_eq!(
        back.branches
            .iter()
            .map(|b| (b.via.as_str(), flow[b.to.unwrap()].line))
            .collect::<Vec<_>>(),
        [("repeat", 11), ("done", 13)]
    );
    assert!(paths(13).is_empty());
}

#[test]
fn chart_keeps_computed_jump_exits_distinct_from_normal_completion() {
    let g = graph_for(include_str!(
        "../tests/grammar_probe/fixtures/SECTION-DISPATCH.cbl"
    ));
    let flow = &g.nodes.iter().find(|n| n.name == "MAIN-PARA").unwrap().flow;
    assert_eq!(flow[0].branches[0].via, "if returns");
    assert_eq!(flow[0].branches[0].to, Some(1));
    assert_eq!(
        json!(flow[1].branches),
        json!([
            {"via":"CHOICE-A","to":null},{"via":"CHOICE-B","to":null},{"via":"out of range","to":2}
        ])
    );
}

#[test]
fn evaluate_and_read_paths_rejoin_only_after_nonterminal_arms() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. ARMS.
       PROCEDURE DIVISION.
       START-HERE.
           EVALUATE TRUE
             WHEN 1 = 2 STOP RUN
             WHEN 1 = 3 DISPLAY 'NEXT'
             WHEN OTHER DISPLAY 'DEFAULT'
           END-EVALUATE
           READ INPUT-FILE
             AT END GOBACK
           END-READ
           DISPLAY 'DONE'.",
    );
    let flow = &g.nodes[0].flow;
    let destinations = |line| {
        let step = flow.iter().find(|s| s.line == line).unwrap();
        step.branches
            .iter()
            .map(|b| flow.get(b.to.unwrap()).map(|s| s.line))
            .collect::<Vec<_>>()
    };
    assert_eq!(destinations(5), [Some(8), Some(6), Some(7)]);
    assert!(destinations(6).is_empty());
    assert_eq!(destinations(7), [Some(10)]);
    assert_eq!(destinations(8), [Some(10)]);
    assert_eq!(destinations(10), [Some(13), Some(11)]);
    assert!(destinations(11).is_empty());
    assert_eq!(destinations(13), [None]);
}

#[test]
fn range_loop_retests_before_resuming_the_next_statement() {
    let g = graph_for(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. RETEST.
       PROCEDURE DIVISION.
       START-HERE.
           PERFORM TASK-PARA
             UNTIL 1 = 2
           GOBACK.
       TASK-PARA.
           DISPLAY 'BODY'.",
    );
    assert_eq!(g.analysis.returns.len(), 1);
    assert_eq!(g.analysis.returns.first().unwrap().resume_line, Some(7));
    let chart = &g.nodes[0].flow;
    let target = |i: usize, label: &str| {
        chart[i]
            .branches
            .iter()
            .find(|b| b.via == label)
            .unwrap()
            .to
            .unwrap()
    };
    let call = target(0, "body");
    let test = target(call, "if returns");
    assert_eq!(chart[test].verb, "REPEAT");
    assert_eq!(target(test, "repeat"), call);
    assert_eq!(target(test, "done"), target(0, "skip"));
    assert_eq!(chart[target(test, "done")].line, 7);
}

#[test]
fn field_access_keeps_qualified_reads_writes_and_sql_hosts_separate() {
    let source = include_str!("../tests/grammar_probe/fixtures/QUALIFIED-FLOW.cbl");
    let fields = rows(source, "graph.cbl", false);
    let g = graph_for(source);
    let left = fields[1]["id"].as_str().unwrap();
    let right = fields[3]["id"].as_str().unwrap();
    let main = &g.nodes[0].access;
    assert!(main.source_field_ids.contains(left));
    assert!(main.source_field_ids.contains(right));
    assert_eq!(json!(main.target_field_ids), json!([right]));
    assert_eq!(json!(g.nodes[1].access.source_field_ids), json!([left]));
    assert!(g.nodes[1].access.target_field_ids.is_empty());

    let source = "       IDENTIFICATION DIVISION.
       PROGRAM-ID. SIMPLE.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 VAL-A PIC X.
       01 VAL-B PIC X.
       PROCEDURE DIVISION.
           MOVE VAL-A TO VAL-B.
       READ-DB SECTION.
           EXEC SQL SELECT ':VAL-B' INTO :VAL-A FROM T END-EXEC.";
    let g = graph_for(source);
    let fields = rows(source, "graph.cbl", false);
    assert_eq!(
        json!(g.nodes[0].access.source_field_ids),
        json!([fields[0]["id"]])
    );
    assert_eq!(
        json!(g.nodes[0].access.target_field_ids),
        json!([fields[1]["id"]])
    );
    assert_eq!(
        json!(g.nodes[1].access.sql_host_ids),
        json!([fields[0]["id"]])
    );
    assert!(g.nodes[1].access.target_field_ids.is_empty());
    assert_eq!(fields[1]["references"], json!(["(procedure entry)"]));
}

#[test]
fn copybook_snapshots_use_mapped_files_and_original_text() {
    let root = PathBuf::from("tests/grammar_probe/fixtures");
    let options = ParseOptions {
        copybook_dirs: vec![root.clone()],
        ..Default::default()
    };
    for (name, member) in [
        ("COPY-FORMS.cbl", "FORMS-ROW.cpy"),
        ("COPY-TREE.cbl", "LEAF.cpy"),
    ] {
        let program = analyze_file(&root.join(name), &options).unwrap();
        let copies = source::copybooks(&program, &options.copybook_dirs);
        assert_eq!(
            copies[member],
            fs::read_to_string(root.join(member)).unwrap()
        );
        assert!(!copies.contains_key(name));
        assert!(!copies.contains_key("QUALIFIED-FLOW.cbl"));
        assert!(source::copybooks(&program, &[]).is_empty());
    }
}

#[test]
fn copied_paragraphs_keep_members_and_section_qualified_access() {
    let mut resolver = cobol_rs::MemoryCopybookResolver::new();
    resolver.insert(
        "LEFTMOD",
        "LEFTMOD.cpy",
        "       WORK-PARA.\n           DISPLAY LEFT-VALUE.",
    );
    resolver.insert(
        "RIGHTMOD",
        "RIGHTMOD.cpy",
        "       WORK-PARA.\n           DISPLAY RIGHT-VALUE.",
    );
    let opts = ParseOptions {
        copybook_resolver: Some(std::sync::Arc::new(resolver)),
        ..Default::default()
    };
    let program = cobol_rs::analyze_str(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. PARTS.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 LEFT-VALUE PIC X.
       01 RIGHT-VALUE PIC X.
       PROCEDURE DIVISION.
       LEFT-SEC SECTION.
           COPY LEFTMOD.
       RIGHT-SEC SECTION.
           COPY RIGHTMOD.",
        "MAIN.cbl",
        &opts,
    )
    .unwrap();
    let graph = graph::build(&program);
    let locs = json!(html::paragraph_locations(&program));
    assert!(locs.get("WORK-PARA").is_none());
    for (i, side) in ["LEFT", "RIGHT"].iter().enumerate() {
        let node = &graph.nodes[i];
        let file = format!("{side}MOD.cpy");
        assert_eq!(node.source_file.as_ref(), Some(&file));
        assert_eq!(node.flow[0].source_file.as_ref(), Some(&file));
        assert_eq!(node.flow[0].line, 2);
        assert_eq!(locs[format!("{side}-SEC > WORK-PARA")]["source_file"], file);
        let reads = &node.access.source_field_ids;
        assert_eq!(reads.len(), 1);
        assert!(reads.first().unwrap().ends_with(&format!("{side}-VALUE")));
    }
}

#[test]
fn markdown_keeps_literals_in_cells_and_preserves_qualified_fields() {
    let source = "       IDENTIFICATION DIVISION.
       PROGRAM-ID. FIELD-REPORT.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 CUSTOMER-REC.
          05 TITLE-FIELD PIC X(12) VALUE 'A|<img>B'.
          05 FLAG-VALUE PIC X.
             88 IS-VALID VALUE 'Y'.
       PROCEDURE DIVISION.
       REPORT-PARA.
           DISPLAY TITLE-FIELD
           GOBACK.";
    let program = cobol_rs::analyze_str(source, "reports.cbl", &ParseOptions::default()).unwrap();
    let mut bytes = vec![];
    dictionary::write(
        &program,
        source,
        false,
        DictionaryFormat::Markdown,
        false,
        &[],
        &mut bytes,
    )
    .unwrap();
    let report = String::from_utf8(bytes).unwrap();
    assert!(report.contains("Total Data Items | 3"));
    let row = report
        .lines()
        .find(|s| s.contains("CUSTOMER-REC.TITLE-FIELD"))
        .unwrap();
    assert_eq!(row.matches('|').count(), 11);
    assert!(row.contains("A&#124;&#60;img&#62;B"));
    assert!(row.contains("REPORT-PARA"));
    assert!(report.contains("88 IS-VALID"));
}

fn record_export(source: &str, format: DictionaryFormat, hide: bool) -> String {
    let program = cobol_rs::analyze_str(source, "io.cbl", &ParseOptions::default()).unwrap();
    let mut out = Vec::new();
    dictionary::write(&program, source, hide, format, false, &[], &mut out).unwrap();
    String::from_utf8(out).unwrap()
}

const RECORD_IO: &str = include_str!("../tests/fixtures/TEST-RECORD-IO.cbl");

#[test]
fn entry_and_nested_file_operations_bind_only_the_affected_record() {
    let source = RECORD_IO.replace("       MAIN-PARA.", "").replace(
        "01  OUT-BUF PIC X(10).",
        "01  OUT-BUF PIC X(10).\n       01  OTHER-BUF PIC X(10).",
    );
    let csv = record_export(&source, DictionaryFormat::RecordCsv, true);
    assert!(csv.contains("INPUT,IN-FILE,DETAIL-REC,READ_INTO (FD: IN-BUF)"));
    assert!(csv.contains("OUTPUT,OUT-FILE,REPORT-REC,WRITE_FROM (FD: OUT-BUF)"));
    assert!(csv.contains("OUTPUT,OUT-FILE,OTHER-BUF,FD_RECORD"));
    assert!(csv.contains("OUTPUT,LOG-FILE,LOG-LINE,FD_RECORD"));
    assert!(!csv.contains(",OUT-BUF,FD_RECORD"));
    assert!(!csv.contains("FILLER"));
    let copy = record_export(&source, DictionaryFormat::Copybook, true);
    assert!(copy.contains("05  FILLER PIC XX."));
    assert!(copy.contains("88  MATCHED VALUE 'a' THRU 'c' 'z'."));
    assert!(copy.contains("USAGE COMP-3."));
}

#[test]
fn raw_buffer_moves_are_directional_and_direct_bindings_take_precedence() {
    let source = RECORD_IO
        .split("       MAIN-PARA.")
        .next()
        .unwrap()
        .to_owned()
        + "
           OPEN INPUT IN-FILE EXTEND OUT-FILE
           READ IN-FILE
           MOVE IN-BUF TO DETAIL-REC
           MOVE REPORT-REC TO OUT-BUF
           MOVE OUT-BUF TO DETAIL-REC
           STOP RUN.";
    let csv = record_export(&source, DictionaryFormat::RecordCsv, false);
    assert!(csv.contains("INPUT,IN-FILE,DETAIL-REC,MOVE_FROM_FD"));
    assert!(csv.contains("OUTPUT,OUT-FILE,REPORT-REC,MOVE_TO_FD"));
    assert!(!csv.contains("OUT-FILE,DETAIL-REC"));
    assert!(csv.contains("UNKNOWN,LOG-FILE,LOG-LINE"));
    let update = source.replace(
        "STOP RUN.",
        "REWRITE OUT-BUF FROM REPORT-REC\n           STOP RUN.",
    );
    let csv = record_export(&update, DictionaryFormat::RecordCsv, false);
    assert!(csv.contains("I-O,OUT-FILE,REPORT-REC,REWRITE_FROM"));
    assert!(!csv.contains("MOVE_TO_FD"));
}

#[test]
fn copybook_wraps_at_token_boundaries_and_keeps_overlay_storage() {
    let source = RECORD_IO
        .replace("88 MATCHED VALUE 'a' THRU 'c' 'z'.",
            "88 MATCHED VALUE 'a' 'b' 'c' 'd' 'e' 'f' 'g'\n                  'h' 'i' 'j' 'k' 'l' 'm' 'n'.")
        .replace("01  REPORT-REC.", "01  OTHER-VIEW REDEFINES DETAIL-REC PIC X(10).\n       01  REPORT-REC.");
    let copy = record_export(&source, DictionaryFormat::Copybook, false);
    assert!(copy.lines().all(|line| line.len() <= 72));
    let normalized = copy.split_whitespace().collect::<Vec<_>>().join(" ");
    assert!(normalized
        .contains("88 MATCHED VALUE 'a' 'b' 'c' 'd' 'e' 'f' 'g' 'h' 'i' 'j' 'k' 'l' 'm' 'n'."));
    assert!(normalized.contains("01 OTHER-VIEW REDEFINES DETAIL-REC PIC X(10)."));
}

#[test]
fn workbook_pairs_require_unique_evidence_and_store_literal_cells() {
    use std::io::{Cursor, Read};
    let sample = RECORD_IO
        .replace("MOVE DETAIL-REC TO REPORT-REC", "CONTINUE")
        .replace("CONTENT-A PIC X(10).", "CONTENT-A PIC X(10) VALUE '=1+1'.")
        .replace(
            "REDEFINES CONTENT-A PIC 9(10)",
            "REDEFINES CONTENT-A PIC 9(6)",
        );
    let program = cobol_rs::analyze_str(&sample, "report.cbl", &ParseOptions::default()).unwrap();
    let mut output = Vec::new();
    dictionary::write(
        &program,
        &sample,
        true,
        DictionaryFormat::Xlsx,
        false,
        &[],
        &mut output,
    )
    .unwrap();
    let mut book = zip::ZipArchive::new(Cursor::new(output)).unwrap();
    let mut xml = String::new();
    book.by_name("xl/workbook.xml")
        .unwrap()
        .read_to_string(&mut xml)
        .unwrap();
    assert!(!xml.contains("IO_Diff"));
    assert!(!xml.contains("Redefines_Overlays"));
    xml.clear();
    book.by_name("xl/sharedStrings.xml")
        .unwrap()
        .read_to_string(&mut xml)
        .unwrap();
    assert!(!xml.contains("[Alt: REDEFINES"));
    assert!(xml.contains("TRAILING SLACK BYTES"));
    assert!(xml.contains("=1+1"));
    assert!(!xml.contains("FILLER</t>"));
}

#[test]
fn repeated_expansions_keep_their_own_primary_directives() {
    for (name, expected) in [("COPY-TREE", [6, 8]), ("COPY-FORMS", [8, 12])] {
        let root = PathBuf::from("tests/grammar_probe/fixtures");
        let file = root.join(format!("{name}.cbl"));
        let program = analyze_file(
            &file,
            &ParseOptions {
                copybook_dirs: vec![root],
                ..Default::default()
            },
        )
        .unwrap();
        let mut out = Vec::new();
        dictionary::write(
            &program,
            "",
            false,
            DictionaryFormat::Json,
            false,
            &[],
            &mut out,
        )
        .unwrap();
        let dict: Value = serde_json::from_slice(&out).unwrap();
        let mut sites: Vec<_> = dict["fields"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|r| r["copy_line"].as_u64())
            .collect();
        sites.sort();
        assert_eq!(sites, expected);
    }
}

#[test]
fn ambiguous_sql_hosts_never_pick_a_first_declaration() {
    let source = "       IDENTIFICATION DIVISION.
       PROGRAM-ID. SQLBOUND.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 A-REC.
           05 WS-KEY PIC X.
       01 B-REC.
           05 WS-KEY PIC X.
       PROCEDURE DIVISION.
       LOOKUP-ROW.
           EXEC SQL
             SELECT COL INTO :WS-KEY FROM T WHERE K = :B-REC.WS-KEY
           END-EXEC
           GOBACK.";
    let p = cobol_rs::analyze_str(source, "query.cbl", &ParseOptions::default()).unwrap();
    let resolved = references::resolve(&p, true, false);
    assert_eq!(resolved.warnings.len(), 1);
    assert!(resolved.warnings[0].contains("ambiguous SQL host :WS-KEY"));
    assert!(!resolved
        .by_field
        .contains_key(&resolved.data.working_storage[0].children[0].id));
    assert_eq!(
        resolved.by_field[&resolved.data.working_storage[1].children[0].id],
        ["LOOKUP-ROW"]
    );
}

#[test]
fn file_manager_codes_follow_storage_on_independent_declarations() {
    let fields = rows(
        "       IDENTIFICATION DIVISION.
       PROGRAM-ID. STORAGETEST.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 RATE-A USAGE COMP-1.
       01 RATE-B USAGE COMP-2.
       01 WS-U-TIME PIC S9(15) COMP-3.
       01 CNT-BIN PIC S9(8) BINARY.
       PROCEDURE DIVISION.
           GOBACK.",
        "storage.cbl",
        false,
    );
    let observed: Vec<_> = fields
        .iter()
        .map(|r| {
            (
                r["fm_type"].as_str().unwrap(),
                r["byte_length"].as_u64().unwrap(),
            )
        })
        .collect();
    assert_eq!(observed, [("FP", 4), ("FP", 8), ("PD", 8), ("BI", 4)]);
}

#[test]
fn corresponding_projects_by_name_for_all_three_verbs() {
    for operation in [
        "ADD CORRESPONDING SRC-REC TO DST-REC",
        "SUBTRACT CORRESPONDING SRC-REC FROM DST-REC",
        "MOVE CORRESPONDING SRC-REC TO DST-REC",
    ] {
        let fields = rows(
            &format!(
                "       IDENTIFICATION DIVISION.
       PROGRAM-ID. REORDER.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 SRC-REC.
           05 WS-EXTRA PIC 99.
           05 WS-KEY PIC 99.
       01 DST-REC.
           05 WS-KEY PIC 99.
       PROCEDURE DIVISION.
       MAIN-PARA.
           {operation}
           GOBACK."
            ),
            "op.cbl",
            false,
        );
        assert_eq!(fields[1]["references"], json!([]), "{operation}");
        assert_eq!(fields[2]["references"], json!(["MAIN-PARA"]), "{operation}");
        assert_eq!(fields[4]["references"], json!(["MAIN-PARA"]), "{operation}");
    }
}

#[test]
fn rules_runtime_module_terminates_path_only_when_configured() {
    let source = "       IDENTIFICATION DIVISION.
       PROGRAM-ID. ABENDMOD.
       PROCEDURE DIVISION.
       MAIN-PARA.
           CALL 'CEE3ABD'.
       AFTER-CALL.
           GOBACK.";
    let program = cobol_rs::analyze_str(source, "abend.cbl", &ParseOptions::default()).unwrap();

    // Without --rules, conservative semantics do not treat CALL 'CEE3ABD' as terminal.
    let default_graph = serde_json::to_value(graph::build(&program)).unwrap();
    assert_eq!(default_graph["nodes"][1]["reachability"], "reachable");
    assert_eq!(default_graph["edges"].as_array().unwrap().len(), 1);

    // With --rules, CALL 'CEE3ABD' terminates MAIN-PARA.
    let rules = crate::rules::Rules::from_yaml("runtime_modules: [CEE3ABD]\n").unwrap();
    let ruled_graph =
        serde_json::to_value(graph::build_with_rules(&program, Some(&rules))).unwrap();
    assert_eq!(ruled_graph["nodes"][1]["reachability"], "unreachable");
    assert!(ruled_graph["edges"].as_array().unwrap().is_empty());
}

#[test]
fn rules_primitives_and_paragraph_overrides_govern_termination_and_role() {
    let source = "       IDENTIFICATION DIVISION.
       PROGRAM-ID. RULEPROG.
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM 999-ABEND
           DISPLAY 'AFTER'
           EXIT PROGRAM.
       AFTER-EXIT.
           GOBACK.
       999-ABEND.
           DISPLAY 'ERR'.";
    let program = cobol_rs::analyze_str(source, "ruleprog.cbl", &ParseOptions::default()).unwrap();

    // 999-ABEND marked terminal by strict rule -> PERFORM does not return, AFTER-EXIT unreachable.
    let rules = crate::rules::Rules::from_yaml(
        "paragraph_names:\n  strict: [999-ABEND]\nstatement_rules:\n  syntax_primitives:\n    exit_program: false\n",
    )
    .unwrap();
    let g1 = serde_json::to_value(graph::build_with_rules(&program, Some(&rules))).unwrap();
    assert_eq!(g1["nodes"][2]["node_type"], "ERROR_HANDLING");
    assert!(g1["analysis"]["returns"].as_array().unwrap().is_empty());

    // Overriding 999-ABEND as non-terminal restores PERFORM return, and exit_program: false lets MAIN-PARA fall through to AFTER-EXIT.
    let override_rules = crate::rules::Rules::from_yaml(
        "paragraph_names:\n  strict: [999-ABEND]\nstatement_rules:\n  syntax_primitives:\n    exit_program: false\nprograms:\n  RULEPROG:\n    non_terminal_paragraphs: [999-ABEND]\n",
    )
    .unwrap();
    let g2 =
        serde_json::to_value(graph::build_with_rules(&program, Some(&override_rules))).unwrap();
    assert_eq!(g2["analysis"]["returns"].as_array().unwrap().len(), 1);
    assert_eq!(g2["nodes"][1]["reachability"], "reachable");
    assert!(
        g2["analysis"]["uncertain_lines"]
            .as_array()
            .unwrap()
            .is_empty(),
        "exit_program: false must not mark EXIT PROGRAM as uncertain"
    );
}
