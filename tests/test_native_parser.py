"""Regression tests for the default native cobol-rs parser integration."""

import json
import shutil
from pathlib import Path

import pytest

from cobolscope import ProgramModel, generate_data_dictionary
from cobolscope.cache import CacheManager
from cobolscope.cli import main
from cobolscope.graph import build_procedure_cfg, generate_call_graph
from cobolscope.parser.runner import find_native_parser, parse, parse_batch
from tests.harness.asg_auditor import AsgSemanticAuditor

FIXTURES = Path(__file__).parent / "grammar_probe" / "fixtures"
LAYOUT_FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def native_parser():
    return find_native_parser()


@pytest.mark.parametrize(
    ("name", "expected_program_id", "expect_paragraphs"),
    [
        ("HELLO", "hello", False),
        ("COPYDEMO", "COPYDEMO", False),
        ("NATIVE-SLICE", "NATIVE-SLICE", True),
        ("COPY-TREE", "COPY-TREE", True),
        ("CONTINUED-COPY", "CONTINUED-COPY", True),
        ("COPY-FORMS", "COPY-FORMS", True),
    ],
)
def test_native_ir_core_fixtures(native_parser, name, expected_program_id, expect_paragraphs):
    source = FIXTURES / f"{name}.cbl"
    ir = parse(source, copybook_dirs=[FIXTURES], native_parser=native_parser)
    assert ir["irSchemaVersion"] == 3
    assert ir["programId"] == expected_program_id
    model = ProgramModel.from_dict(ir)
    if expect_paragraphs:
        assert model.paragraphs


def test_native_getcompy_ir_and_audit(native_parser):
    bank = LAYOUT_FIXTURES / "bank_of_z"
    source = bank / "cobol" / "GETCOMPY.cbl"
    ir = parse(source, copybook_dirs=[bank / "copy"], native_parser=native_parser)
    model = ProgramModel.from_dict(ir)
    assert model.program_id == "GETCOMPY"
    assert not AsgSemanticAuditor(model, str(source)).audit_all()


def test_native_data_sql_and_includes(native_parser, tmp_path):
    source = FIXTURES / "DATA-SQL.cbl"
    (tmp_path / "SQLCA.cpy").write_text("       01 MUST-NOT-EXPAND PIC X.\n", encoding="ascii")
    copybook_dirs = [tmp_path, FIXTURES]
    native = parse(source, copybook_dirs=copybook_dirs, native_parser=native_parser)
    declarations = native["dataDictionary"]["sqlDeclarations"]
    assert [d["location"]["sourceFile"] for d in declarations] == ["DBDECL.dclgen", "DATA-SQL.cbl", "DATA-SQL.cbl"]
    assert [d["section"] for d in declarations] == ["WORKING_STORAGE", "WORKING_STORAGE", "LOCAL_STORAGE"]
    assert "INCLUDE SQLCA" in declarations[1]["rawSql"]
    assert "INCLUDE MISSING-MEMBER" in declarations[2]["rawSql"]
    assert ProgramModel.from_dict(native).get_db2_accesses()


def test_native_rejects_sql_include_cycles(native_parser, tmp_path):
    (tmp_path / "DBDECL.dclgen").write_text("           EXEC SQL INCLUDE OTHER-MEMBER END-EXEC.\n", encoding="ascii")
    (tmp_path / "OTHER-MEMBER.cpy").write_text("           EXEC SQL INCLUDE DBDECL END-EXEC.\n", encoding="ascii")
    with pytest.raises(RuntimeError, match="cyclic EXEC SQL INCLUDE DBDECL"):
        parse(FIXTURES / "DATA-SQL.cbl", copybook_dirs=[tmp_path], native_parser=native_parser)


@pytest.mark.parametrize("source", [
    LAYOUT_FIXTURES / "TEST-DATA-DICT.cbl",
    LAYOUT_FIXTURES / "TEST-COMPLEX-LAYOUT.cbl",
    FIXTURES / "NATIVE-ALIASES.cbl",
])
def test_native_layout_and_dictionary_generation(native_parser, source):
    ir = parse(source, native_parser=native_parser)
    model = ProgramModel.from_dict(ir)
    csv_out = generate_data_dictionary(model, format="csv")
    assert csv_out.strip()
    assert not AsgSemanticAuditor(model, str(source)).audit_all()


@pytest.mark.parametrize(("source", "entry", "db2_tables"), [
    (FIXTURES / "QUALIFIED-FLOW.cbl", "MAIN-PARA", []),
    (FIXTURES / "SECTION-DISPATCH.cbl", "MAIN-PARA", []),
    (FIXTURES / "RANGE-EXEC.cbl", "MAIN-PARA", ["INVENTORY"]),
    (LAYOUT_FIXTURES / "TEST-GRAPH-EDGE-CASES.cbl", "0000-START", []),
])
def test_native_procedure_analysis_and_cfg(native_parser, source, entry, db2_tables):
    ir = parse(source, native_parser=native_parser)
    model = ProgramModel.from_dict(ir)
    paragraph = model.get_paragraph(entry)
    assert paragraph is not None
    cfg = build_procedure_cfg(model.program_id, paragraph)
    assert cfg.program_id == model.program_id
    accesses = model.get_db2_accesses()
    assert [table for access in accesses for table in access.tables] == db2_tables
    assert generate_call_graph(model, format="dot")
    assert not AsgSemanticAuditor(model, str(source)).audit_all()


@pytest.mark.parametrize(("before", "after"), [
    ("FILE STATUS IS WS-FILE-STATUS", "FILE STATUS IS UNKNOWN-STATUS"),
    ("ERROR PROCEDURE ON CUST-FILE", "ERROR PROCEDURE ON UNKNOWN-FILE"),
    ("ENTRY 'ALTENTRY' USING LK-PARAM", "ENTRY 'ALTENTRY' USING WS-PARAM"),
])
def test_native_unresolved_file_and_entry_references(native_parser, tmp_path, before, after):
    source = tmp_path / "file-edge.cbl"
    program = (LAYOUT_FIXTURES / "TEST-GRAPH-EDGE-CASES.cbl").read_text(encoding="ascii")
    assert before in program
    source.write_text(program.replace(before, after, 1), encoding="ascii")
    ir = parse(source, native_parser=native_parser)
    assert ir["irSchemaVersion"] == 3


def test_native_reversed_range(native_parser, tmp_path):
    source = tmp_path / "reversed-range.cbl"
    program = (FIXTURES / "RANGE-EXEC.cbl").read_text(encoding="ascii")
    source.write_text(program.replace("FIRST-PARA THRU LAST-PARA", "LAST-PARA THRU FIRST-PARA", 1), encoding="ascii")
    ir = parse(source, native_parser=native_parser)
    assert ir["irSchemaVersion"] == 3


@pytest.mark.parametrize("fmt", ["FIXED", "VARIABLE", "TANDEM"])
def test_native_rejects_unclosed_exec(native_parser, tmp_path, fmt):
    source = tmp_path / "unclosed-exec.cbl"
    program = (FIXTURES / "RANGE-EXEC.cbl").read_text(encoding="ascii")
    source.write_text(program.replace("           END-EXEC.\n       MIDDLE", "\n       MIDDLE", 1), encoding="ascii")
    with pytest.raises(RuntimeError, match="missing END_EXEC|EXEC block requires END-EXEC"):
        parse(source, format=fmt, native_parser=native_parser)


@pytest.mark.parametrize(("before", "after"), [
    ("CHOICE-B\n                 DEPENDING", "UNKNOWN-PARA\n                 DEPENDING"),
    ("DEPENDING ON WS-CHOICE.", "DEPENDING ON UNKNOWN-FIELD."),
])
def test_native_unresolved_computed_transfer(native_parser, tmp_path, before, after):
    source = tmp_path / "dispatch-edge.cbl"
    program = (FIXTURES / "SECTION-DISPATCH.cbl").read_text(encoding="ascii")
    assert before in program
    source.write_text(program.replace(before, after, 1), encoding="ascii")
    ir = parse(source, native_parser=native_parser)
    assert ir["irSchemaVersion"] == 3


@pytest.mark.parametrize(("before", "after"), [
    ("WS-CODE OF LEFT-REC TO", "WS-CODE OF UNKNOWN-REC TO"),
    ("               END-IF", "               STOP RUN"),
    ("           DISPLAY WS-CODE OF LEFT-REC.", "           CONTINUE."),
])
def test_native_qualified_flow_variants(native_parser, tmp_path, before, after):
    source = tmp_path / "flow-edge.cbl"
    program = (FIXTURES / "QUALIFIED-FLOW.cbl").read_text(encoding="ascii")
    assert before in program
    source.write_text(program.replace(before, after, 1), encoding="ascii")
    ir = parse(source, native_parser=native_parser)
    assert ir["irSchemaVersion"] == 3


def test_native_reports_layout_size_overflow(native_parser, tmp_path):
    source = tmp_path / "overflow.cbl"
    source.write_text(
        (FIXTURES / "NATIVE-SLICE.cbl").read_text(encoding="ascii").replace(
            "PIC X(5).", "PIC X(1000000) OCCURS 3000 TIMES.",
        ),
        encoding="ascii",
    )
    with pytest.raises(RuntimeError, match="working storage exceeds size limit"):
        parse(source, copybook_dirs=[FIXTURES], native_parser=native_parser)


def test_native_rejects_copy_cycles_and_ambiguous_files(native_parser, tmp_path):
    source = FIXTURES / "COPY-TREE.cbl"
    wrapper = tmp_path / "WRAPPER.cpy"
    leaf = tmp_path / "LEAF.cpy"
    wrapper.write_text("           COPY LEAF.\n", encoding="ascii")
    leaf.write_text("           COPY WRAPPER.\n", encoding="ascii")
    with pytest.raises(RuntimeError, match="LEAF.cpy:1: cyclic COPY WRAPPER"):
        parse(source, copybook_dirs=[tmp_path], native_parser=native_parser)

    (tmp_path / "LEAF.copy").write_text("           05 WS-DETAIL PIC X.\n", encoding="ascii")
    with pytest.raises(RuntimeError, match="WRAPPER.cpy:1: ambiguous copybook LEAF"):
        parse(source, copybook_dirs=[tmp_path], native_parser=native_parser)


def test_native_ambiguous_unqualified_operand(native_parser, tmp_path):
    source = tmp_path / "ambiguous.cbl"
    source.write_text(
        (FIXTURES / "COPY-TREE.cbl").read_text(encoding="ascii").replace("STOP RUN.", "DISPLAY WS-DETAIL."),
        encoding="ascii",
    )
    ir = parse(source, copybook_dirs=[FIXTURES], native_parser=native_parser)
    assert ir["irSchemaVersion"] == 3


def test_native_rejects_mismatched_continuation_quote(native_parser, tmp_path):
    source = tmp_path / "bad-continuation.cbl"
    source.write_text(
        (FIXTURES / "CONTINUED-COPY.cbl").read_text(encoding="ascii").replace("' WORLD'", '" WORLD"'),
        encoding="ascii",
    )
    with pytest.raises(RuntimeError, match="COBOL syntax error|literal continuation requires its opening quote"):
        parse(source, copybook_dirs=[FIXTURES], native_parser=native_parser)


def test_native_rejects_replacement_that_produces_invalid_field_name(native_parser, tmp_path):
    source = tmp_path / "bad-replacing.cbl"
    source.write_text(
        (FIXTURES / "CONTINUED-COPY.cbl").read_text(encoding="ascii").replace("==WS-FINAL==", "==TWO WORDS=="),
        encoding="ascii",
    )
    with pytest.raises(RuntimeError):
        parse(source, copybook_dirs=[FIXTURES], native_parser=native_parser)


@pytest.mark.parametrize("replacement", [
    "==WS-TEMPLATE PIC== BY ==WS-FINAL PIC==.",
    "==WS-TEMPLATE== BY ==WS-FINAL==\n000007                   ==UNUSED== BY ==OTHER==.",
], ids=["phrase", "multiple-pairs"])
def test_native_copy_replacements(native_parser, tmp_path, replacement):
    source = tmp_path / "copy-replacements.cbl"
    program = (FIXTURES / "CONTINUED-COPY.cbl").read_text(encoding="ascii")
    source.write_text(program.replace("==WS-TEMPLATE== BY ==WS-FINAL==.", replacement), encoding="ascii")
    native = parse(source, copybook_dirs=[FIXTURES], native_parser=native_parser)
    names = {f["name"] for f in native["dataDictionary"]["workingStorageSection"]}
    assert "WS-FINAL" in names


def test_native_batch_keeps_same_stem_results_distinct(native_parser, tmp_path):
    first = tmp_path / "a" / "same.cbl"
    second = tmp_path / "b" / "same.cbl"
    invalid = tmp_path / "bad.cbl"
    for source, fixture in [(first, "HELLO"), (second, "NATIVE-SLICE")]:
        source.parent.mkdir()
        shutil.copyfile(FIXTURES / f"{fixture}.cbl", source)
    invalid.write_text("       unsupported", encoding="utf-8")
    out = tmp_path / "out"
    logs = []
    results = parse_batch(
        [first, second, invalid],
        out,
        copybook_dirs=[FIXTURES],
        native_parser=native_parser,
        on_progress=lambda channel, line: logs.append((channel, line)),
    )
    assert set(results) == {str(first), str(second)}
    assert {json.loads(path.read_text())["programId"] for path in results.values()} == {"hello", "NATIVE-SLICE"}
    assert any(channel == "stderr" and "bad.cbl" in line for channel, line in logs)


def test_native_cli_without_external_tools_on_path(tmp_path, monkeypatch):
    source = FIXTURES / "NATIVE-SLICE.cbl"
    expected = parse(source, copybook_dirs=[FIXTURES])
    monkeypatch.setenv("PATH", "")
    args = ["-I", str(FIXTURES)]
    output = tmp_path / "output.json"
    assert main([str(source), "--output", str(output), *args]) == 0
    assert json.loads(output.read_text(encoding="utf-8")) == expected
    batch = tmp_path / "batch"
    batch.mkdir()
    shutil.copyfile(source, batch / source.name)
    batch_output = tmp_path / "batch-output"
    assert main([str(batch), "--output", str(batch_output), *args]) == 0
    ir_files = list((batch_output / "ir").glob("*.json"))
    assert len(ir_files) == 1
    assert json.loads(ir_files[0].read_text(encoding="utf-8")) == expected


def test_native_reports_missing_copybook(native_parser):
    with pytest.raises(RuntimeError, match="copybook SAMPLE not found"):
        parse(FIXTURES / "COPYDEMO.cbl", native_parser=native_parser)


@pytest.mark.parametrize("name", ["DELACC", "XFRFUN"])
def test_native_multiline_declarations(native_parser, name):
    bank = LAYOUT_FIXTURES / "bank_of_z"
    source = bank / "cobol" / f"{name}.cbl"
    native = parse(source, copybook_dirs=[bank / "copy"], native_parser=native_parser)
    model = ProgramModel.from_dict(native)
    assert model.program_id == name
    assert not AsgSemanticAuditor(model, str(source)).audit_all()


def test_native_justified_declaration(native_parser, tmp_path):
    source = tmp_path / "justified.cbl"
    source.write_text(
        (FIXTURES / "NATIVE-SLICE.cbl").read_text(encoding="utf-8").replace("PIC X(5).", "PIC X(5) JUSTIFIED."),
        encoding="utf-8",
    )
    native = parse(source, copybook_dirs=[FIXTURES], native_parser=native_parser)
    field = next(field for field in native["dataDictionary"]["workingStorageSection"] if field["name"] == "WS-TEXT")
    assert field["isJustified"] is True


@pytest.mark.parametrize("fmt", ["FIXED", "VARIABLE", "TANDEM"])
def test_native_source_formats(native_parser, fmt):
    source = FIXTURES / "HELLO.cbl"
    native = parse(source, format=fmt, native_parser=native_parser)
    assert native["format"] == fmt
    assert native["programId"] == "hello"


@pytest.mark.parametrize(
    "rel_path",
    [
        "cobol/CRDTAGY1.cbl",
        "cobol/CRDTAGY2.cbl",
        "cobol/CRDTAGY3.cbl",
        "cobol/CRDTAGY4.cbl",
        "cobol/CRDTAGY5.cbl",
        "cobol/CREACC.cbl",
        "cobol/DBCRFUN.cbl",
        "cobol/DELACC.cbl",
        "cobol/DELCUS.cbl",
        "cobol/GETCOMPY.cbl",
        "cobol/GETSCODE.cbl",
        "cobol/INQACC.cbl",
        "cobol/INQACCCU.cbl",
        "cobol/INQACCS.cbl",
        "cobol/INQCUST.cbl",
        "cobol/INQTRAND.cbl",
        "cobol/INQTRANL.cbl",
        "cobol/UPDACC.cbl",
        "cobol/UPDCUST.cbl",
        "cobol/XFRFUN.cbl",
        "cobol_2/ABNDPROC.cbl",
    ],
)
def test_native_bank_of_z_corpus(native_parser, rel_path):
    bank = LAYOUT_FIXTURES / "bank_of_z"
    source = bank / rel_path
    ir = parse(source, copybook_dirs=[bank / "copy"], native_parser=native_parser)
    model = ProgramModel.from_dict(ir)
    assert model.program_id
    assert not AsgSemanticAuditor(model, str(source)).audit_all()


@pytest.mark.parametrize(
    "name",
    [
        "BANKDATA",
        "BNK1CCA",
        "BNK1CCS",
        "BNK1CRA",
        "BNK1DAC",
        "BNK1DCS",
        "BNK1TFN",
        "BNK1UAC",
        "BNKMENU",
        "CRECUST",
    ],
)
def test_native_bank_of_z_rejected_programs(native_parser, name):
    bank = LAYOUT_FIXTURES / "bank_of_z"
    source = bank / "cobol_2" / f"{name}.cbl"
    with pytest.raises(RuntimeError):
        parse(source, copybook_dirs=[bank / "copy"], native_parser=native_parser)


def test_native_cache_behavior(native_parser, tmp_path):
    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()
    copybook = copy_dir / "ITEM.cpy"
    copybook.write_text("       01 WS-ITEM PIC X(4).\n", encoding="utf-8")
    source = tmp_path / "PROG.cbl"
    source.write_text(
        "       IDENTIFICATION DIVISION.\n"
        "       PROGRAM-ID. PROG.\n"
        "       DATA DIVISION.\n"
        "       WORKING-STORAGE SECTION.\n"
        "       COPY ITEM.\n"
        "       PROCEDURE DIVISION.\n"
        "           STOP RUN.\n",
        encoding="utf-8",
    )
    cache = CacheManager(cache_dir=tmp_path / ".cache", enabled=True)
    first = parse(source, copybook_dirs=[copy_dir], cache_manager=cache, native_parser=native_parser)
    second = parse(source, copybook_dirs=[copy_dir], cache_manager=cache, native_parser=native_parser)
    assert second == first
    # Modifying copybook invalidates the cache entry.
    copybook.write_text("       01 WS-ITEM PIC X(8).\n", encoding="utf-8")
    updated = parse(source, copybook_dirs=[copy_dir], cache_manager=cache, native_parser=native_parser)
    assert updated["dataDictionary"]["workingStorageBytes"] == 8
