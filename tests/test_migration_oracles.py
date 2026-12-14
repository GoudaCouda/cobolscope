"""Source-derived migration checks with decoded artifacts and seeded discrepancies."""

import json
from copy import deepcopy
from itertools import product
from pathlib import Path

import pytest

from cobolscope.cache import CacheManager
from cobolscope.dictionary import DataDictionaryGenerator
from cobolscope.graph import CallGraphGenerator
from cobolscope.models import ParagraphNode, PerformStatementNode, ProgramModel
from cobolscope.parser import parse
from cobolscope.portal import generate_portal
from cobolscope.reachability import PushdownReachabilityAnalyzer
from tests.harness.gnucobol_runner import GnuCobolRunner
from tests.harness.migration_oracles import facts, verify


TESTS = Path(__file__).parent
EXPECTED = json.loads((TESTS / "fixtures/migration/expected.json").read_text(encoding="utf-8"))
SOURCE = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. ORACLE-CASE.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 REC.
           05 FILLER PIC X.
           05 FILLER PIC X.
           05 ITEM PIC X(2).
       PROCEDURE DIVISION.
       0000-ENTRY.
           DISPLAY ITEM
           PERFORM WORKER
           GOBACK.
       WORKER.
           DISPLAY ITEM.
"""


@pytest.fixture(scope="module")
def reference(tmp_path_factory):
    work = tmp_path_factory.mktemp("oracle")
    source = work / "oracle.cbl"
    source.write_text(SOURCE, encoding="ascii")
    model = ProgramModel.from_dict(parse(source))
    return work, model


@pytest.fixture(scope="module")
def observed(reference):
    work, model = reference
    dictionary = DataDictionaryGenerator(model, hide_fillers=False)
    paths = {ext: work / f"result.{ext}" for ext in ("csv", "xlsx", "json", "html")}
    paths["csv"].write_text(dictionary.to_csv(), encoding="utf-8")
    paths["xlsx"].write_bytes(dictionary.to_xlsx_bytes())
    paths["json"].write_text(CallGraphGenerator(model).to_json(), encoding="utf-8")
    manifest = {"programs": {"ORACLE-CASE": {"data_dictionary": dictionary.to_portal_dict(include_xlsx=False)}}}
    generate_portal(manifest, output_path=paths["html"])
    decoded = {ext: facts(path) for ext, path in paths.items()}

    headers, *records = decoded["csv"]["rows"]
    csv_rows = [dict(zip(headers, record, strict=True)) for record in records]
    layout = [[r["Field Name"], *[int(r[column]) for column in
              ("Byte Offset", "Byte Length", "Start Pos", "End Pos")]] for r in csv_rows]
    verify({"layout": EXPECTED["layout"]}, {"layout": layout})

    # Full_Dictionary locations are one-based and names include hierarchy indentation.
    cells = decoded["xlsx"]["sheets"]["Full_Dictionary"]
    workbook_rows = {}
    for address, _, value in cells:
        row, col = int(address[1:]), address[0]
        workbook_rows.setdefault(row, {})[col] = value
    columns = {label: col for col, label in workbook_rows.pop(1).items()}
    expected_cells = [[n, length, start, end] for n, _, length, start, end in EXPECTED["layout"]]
    actual_cells = [
        [row[columns["Field Name"]].strip(), *[int(row[columns[header]]) for header in
         ("Byte Length", "Start Pos", "End Pos")]]
        for row in workbook_rows.values()
    ]
    verify({"rows": expected_cells}, {"rows": actual_cells})

    # Full manifest round-trip checks the transport. Source facts independently check its rows.
    html = decoded["html"]
    assert html["manifest"] == manifest
    assert html["links"] == [["script", "src", "assets/vendor.bundle.js"]]
    payload = html["manifest"]["programs"]["ORACLE-CASE"]["data_dictionary"]
    rows = payload["dictionary_rows"]
    assert [[r["name"], r["start_line"]] for r in rows] == EXPECTED["locations"]

    graph = decoded["json"]["json"]
    reaches = PushdownReachabilityAnalyzer(model).analyze()
    returns = [[t.source_paragraph, t.target_paragraph, t.target_stmt_idx, t.stack_depth]
               for t in reaches.state_transitions if t.kind == "RETURN_PERFORM"]
    return {
        "layout": layout,
        "locations": [[r["name"], r["start_line"]] for r in rows],
        "edges": [[e["source"], e["target"], e["edge_type"], e["line_number"]] for e in graph["edges"]],
        "returns": returns,
        "entry": graph["entry_point"],
        "nodes": sorted(graph["nodes"]),
    }


@pytest.fixture(scope="module")
def rejection(reference):
    work, _ = reference
    source = work / "bad.cbl"
    good = (TESTS / "grammar_probe/fixtures/RANGE-EXEC.cbl").read_text(encoding="ascii")
    source.write_text(good, encoding="ascii")
    assert parse(source)["programId"] == "RANGE-EXEC"
    source.write_text(good.replace("           END-EXEC.\n       MIDDLE", "\n       MIDDLE", 1), encoding="ascii")
    with pytest.raises(RuntimeError, match=r"missing END_EXEC|EXEC block requires END-EXEC"):
        parse(source)
    return {"status": "rejected", "category": "unclosed-exec"}


@pytest.fixture(scope="module")
def copybook_widths(reference):
    work, _ = reference
    source = work / "cache-case.cbl"
    source.write_text(SOURCE.replace(
        "       01 REC.\n           05 FILLER PIC X.\n           05 FILLER PIC X.\n           05 ITEM PIC X(2).",
        "       COPY ITEM.",
    ), encoding="ascii")
    copybook = work / "ITEM.cpy"
    cache = CacheManager(cache_dir=work / "cache", enabled=True)
    copybook.write_text("       01 ITEM PIC X(4).\n", encoding="ascii")
    original = parse(source, copybook_dirs=[work], cache_manager=cache)
    assert parse(source, copybook_dirs=[work], cache_manager=cache) == original
    copybook.write_text("       01 ITEM PIC X(8).\n", encoding="ascii")
    updated = parse(source, copybook_dirs=[work], cache_manager=cache)
    assert updated == parse(source, copybook_dirs=[work])
    return tuple(ir["dataDictionary"]["workingStorageBytes"] for ir in (original, updated))


def test_listing_duplicate_definitions():
    listing = GnuCobolRunner.parse_listing_output("""SIZE TYPE LVL NAME PICTURE
      WORKING-STORAGE SECTION
00002 GROUP          01   LEFT-RECORD
00002 ALPHANUMERIC   05   ITEM X(2)
00003 GROUP          01   RIGHT-RECORD
00003 ALPHANUMERIC   05   ITEM X(3)
NAME DEFINED REFERENCES
LEFT-RECORD  10 not referenced
ITEM         11 not referenced
RIGHT-RECORD 20 not referenced
ITEM         21 not referenced
""")
    assert [(f.qualified_name, f.line_num, f.byte_offset, f.byte_length) for f in listing.fields] == [
        ("LEFT-RECORD", 10, 0, 2),
        ("LEFT-RECORD.ITEM", 11, 0, 2),
        ("RIGHT-RECORD", 20, 2, 3),
        ("RIGHT-RECORD.ITEM", 21, 2, 3),
    ]


def _stack_oracle(targets):
    """Interpret one optional call per paragraph, ending the program at entry falloff."""
    node, pc = 0, 0
    stack = []
    visited = set()
    returns = set()
    calls = set()
    while True:
        visited.add(node)
        target = targets[node]
        if pc == 0 and target is not None and len(stack) < 2:
            stack.append((node, 1))
            calls.add((node, target))
            node, pc = target, 0
        elif not stack:
            return visited, calls, returns
        else:
            caller, pc = stack.pop()
            returns.add((node, caller, pc, len(stack)))
            node = caller


def test_bounded_call_graphs():
    # Enumerate every labelled graph in this subset (out-degree zero or one).
    for size in range(1, 5):
        names = ["0000-ENTRY", *(f"P-{index}" for index in range(1, size))]
        indices = {name: index for index, name in enumerate(names)}
        for targets in product([None, *range(size)], repeat=size):
            paragraphs = []
            for node, target in enumerate(targets):
                statements = [] if target is None else [PerformStatementNode(target=names[target])]
                paragraphs.append(ParagraphNode(name=names[node], statements=statements))
            observed = PushdownReachabilityAnalyzer(
                ProgramModel(program_id="BOUNDED", paragraphs=[*paragraphs[1:], paragraphs[0]]),
                max_stack_depth=2,
            ).analyze()
            actual = (
                {indices[name] for name in observed.reachable_paragraphs},
                {(indices[a], indices[b]) for a, b in observed.validated_perform_edges},
                {(indices[t.source_paragraph], indices[t.target_paragraph], t.target_stmt_idx, t.stack_depth)
                 for t in observed.state_transitions if t.kind == "RETURN_PERFORM"},
            )
            assert actual == _stack_oracle(targets), targets


def test_valid_spacing_and_consistent_rename(reference):
    work, model = reference
    alternative = work / "renamed.cbl"
    alternative.write_text(SOURCE.replace("WORKER", "TASK-PARA").replace("PIC X", "PIC    X"), encoding="ascii")
    renamed = ProgramModel.from_dict(parse(alternative))
    original_graph = CallGraphGenerator(model).graph
    renamed_graph = CallGraphGenerator(renamed).graph
    assert [(e.source, e.target, e.line_number) for e in original_graph.edges] == [
        (e.source, e.target.replace("TASK-PARA", "WORKER"), e.line_number) for e in renamed_graph.edges
    ]
    assert [(r.name, r.byte_offset, r.byte_length) for r in DataDictionaryGenerator(model).rows] == [
        (r.name, r.byte_offset, r.byte_length) for r in DataDictionaryGenerator(renamed).rows
    ]


@pytest.mark.parametrize("fault", ["shift", "duplicate", "return", "drop", "unexpected_accept", "stale", "location"])
def test_negative_controls(observed, rejection, copybook_widths, fault):
    # The case first reconciles with independent expectations, then changes exactly one fact.
    expected = {key: EXPECTED[key] for key in observed}
    verify(expected, observed)
    mutant = deepcopy(observed)
    match fault:
        case "shift":
            mutant["layout"][3][1] += 1
        case "duplicate":
            mutant["layout"][2] = mutant["layout"][1]
        case "return":
            mutant["returns"][0][2] += 1
        case "drop":
            mutant["layout"].pop()
        case "unexpected_accept":
            expected = {"invalid": EXPECTED["invalid"]}
            verify(expected, {"invalid": rejection})
            mutant = {"invalid": {"status": "accepted"}}
        case "stale":
            expected = {"updated_storage_bytes": EXPECTED["updated_storage_bytes"]}
            original_width, updated_width = copybook_widths
            verify(expected, {"updated_storage_bytes": updated_width})
            mutant = {"updated_storage_bytes": original_width}
        case "location":
            mutant["locations"][3][1] += 1
    with pytest.raises(AssertionError):
        verify(expected, mutant)
