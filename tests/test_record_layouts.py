"""
Unit, integration, and Python<->JS parity tests for deterministic
Input/Output Record Layouts (1-based COBOL/SDSF/File Manager positions),
READ INTO / WRITE FROM / MOVE Working-Storage associations,
REDEFINES & OCCURS track partitioning, and horizontal + vertical CSV exports.
"""

from __future__ import annotations

import csv
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from cobolscope import (
    DataDictionary,
    DataDictionaryGenerator,
    DataField,
    FileControlEntry,
    FileDescriptionEntry,
    ParagraphNode,
    ProgramModel,
    generate_data_dictionary,
)
from cobolscope.cli import parse_args
from cobolscope.models import (
    Condition88,
    MoveStatementNode,
    OpenStatementNode,
    ReadStatementNode,
    RewriteStatementNode,
    SourceLocation,
    WriteStatementNode,
)


def _build_batch_program() -> ProgramModel:
    """
    Constructs a realistic batch COBOL ProgramModel with:
      - IN-FILE: raw FD buffer (99B) + READ ... INTO WS-IN-REC (with COMP-3 & REDEFINES)
      - OUT-FILE: raw FD buffer (80B) + multiple WRITE ... FROM (WS-HDR-REC, WS-DTL-REC)
      - UPD-FILE: OPEN I-O + REWRITE ... FROM WS-UPD-REC inside a 01 container (level 05) + length mismatch
      - MOV-FILE: OPEN OUTPUT + raw FD buffer populated via MOVE WS-MOV-REC TO FD-MOV-RAW
      - MATRIX-FILE: structured FD record with OCCURS 12 TIMES
    """
    fd_in_raw = DataField(
        id="FD_IN_RAW",
        name="FD-IN-RAW",
        qualified_name="FD-IN-RAW",
        level=1,
        pic="X(99)",
        byte_offset=0,
        relative_offset=0,
        byte_length=99,
    )
    fd_out_raw = DataField(
        id="FD_OUT_RAW",
        name="FD-OUT-RAW",
        qualified_name="FD-OUT-RAW",
        level=1,
        pic="X(80)",
        byte_offset=0,
        relative_offset=0,
        byte_length=80,
    )
    fd_upd_raw = DataField(
        id="FD_UPD_RAW",
        name="FD-UPD-RAW",
        qualified_name="FD-UPD-RAW",
        level=1,
        pic="X(40)",
        byte_offset=0,
        relative_offset=0,
        byte_length=40,
    )
    fd_mov_raw = DataField(
        id="FD_MOV_RAW",
        name="FD-MOV-RAW",
        qualified_name="FD-MOV-RAW",
        level=1,
        pic="X(20)",
        byte_offset=0,
        relative_offset=0,
        byte_length=20,
    )
    fd_matrix_rec = DataField(
        id="FD_MATRIX_REC",
        name="FD-MATRIX-REC",
        qualified_name="FD-MATRIX-REC",
        level=1,
        byte_offset=0,
        relative_offset=0,
        byte_length=40,
        children=[
            DataField(
                id="MAT_KEY",
                name="MAT-KEY",
                qualified_name="FD-MATRIX-REC.MAT-KEY",
                level=5,
                pic="X(4)",
                byte_offset=0,
                relative_offset=0,
                byte_length=4,
            ),
            DataField(
                id="MAT_BUCKETS",
                name="MAT-BUCKETS",
                qualified_name="FD-MATRIX-REC.MAT-BUCKETS",
                level=5,
                occurs_min=12,
                occurs_max=12,
                byte_offset=4,
                relative_offset=4,
                byte_length=36,
                element_byte_length=3,
                children=[
                    DataField(
                        id="MAT_CODE",
                        name="MAT-CODE",
                        qualified_name="FD-MATRIX-REC.MAT-BUCKETS.MAT-CODE",
                        level=10,
                        pic="X(1)",
                        byte_offset=4,
                        relative_offset=0,
                        byte_length=1,
                    ),
                    DataField(
                        id="MAT_VAL",
                        name="MAT-VAL",
                        qualified_name="FD-MATRIX-REC.MAT-BUCKETS.MAT-VAL",
                        level=10,
                        pic="9(2)",
                        byte_offset=5,
                        relative_offset=1,
                        byte_length=2,
                    ),
                ],
            ),
        ],
    )

    ws_in_rec = DataField(
        id="WS_IN_REC",
        name="WS-IN-REC",
        qualified_name="WS-IN-REC",
        level=1,
        byte_offset=0,
        relative_offset=0,
        byte_length=99,
        location=SourceLocation(start_line=20, end_line=35),
        children=[
            DataField(
                id="WS_IN_ID",
                name="WS-IN-ID",
                qualified_name="WS-IN-REC.WS-IN-ID",
                level=5,
                pic="X(50)",
                byte_offset=0,
                relative_offset=0,
                byte_length=50,
                location=SourceLocation(start_line=21, end_line=21),
            ),
            DataField(
                id="WS_IN_BODY",
                name="WS-IN-BODY",
                qualified_name="WS-IN-REC.WS-IN-BODY",
                level=5,
                pic="X(48)",
                byte_offset=50,
                relative_offset=50,
                byte_length=48,
                location=SourceLocation(start_line=22, end_line=22),
            ),
            DataField(
                id="WS_IN_BODY_ALT",
                name="WS-IN-BODY-ALT",
                qualified_name="WS-IN-REC.WS-IN-BODY-ALT",
                level=5,
                redefines="WS-IN-BODY",
                byte_offset=50,
                relative_offset=50,
                byte_length=48,
                children=[
                    DataField(
                        id="WS_IN_AMT",
                        name="WS-IN-AMT",
                        qualified_name="WS-IN-REC.WS-IN-BODY-ALT.WS-IN-AMT",
                        level=10,
                        pic="S9(9)V99",
                        usage="COMP-3",
                        byte_offset=50,
                        relative_offset=50,
                        byte_length=6,
                    ),
                    DataField(
                        id="WS_IN_FILLER",
                        name="FILLER",
                        qualified_name="WS-IN-REC.WS-IN-BODY-ALT.FILLER",
                        level=10,
                        pic="X(42)",
                        is_filler=True,
                        byte_offset=56,
                        relative_offset=56,
                        byte_length=42,
                    ),
                ],
            ),
            DataField(
                id="WS_IN_STAT",
                name="WS-IN-STAT",
                qualified_name="WS-IN-REC.WS-IN-STAT",
                level=5,
                pic="X(1)",
                byte_offset=98,
                relative_offset=98,
                byte_length=1,
                conditions=[
                    Condition88(name="STAT-ACTIVE", values=["A", "Y"]),
                    Condition88(name="STAT-CLOSED", values=["C"]),
                ],
            ),
        ],
    )

    ws_hdr_rec = DataField(
        id="WS_HDR_REC",
        name="WS-HDR-REC",
        qualified_name="WS-HDR-REC",
        level=1,
        byte_offset=200,
        relative_offset=0,
        byte_length=80,
        children=[
            DataField(
                id="WS_HDR_TYPE",
                name="WS-HDR-TYPE",
                qualified_name="WS-HDR-REC.WS-HDR-TYPE",
                level=5,
                pic="X(1)",
                byte_offset=200,
                relative_offset=0,
                byte_length=1,
            ),
            DataField(
                id="WS_HDR_TITLE",
                name="WS-HDR-TITLE",
                qualified_name="WS-HDR-REC.WS-HDR-TITLE",
                level=5,
                pic='X(79)',
                byte_offset=201,
                relative_offset=1,
                byte_length=79,
            ),
        ],
    )

    ws_dtl_rec = DataField(
        id="WS_DTL_REC",
        name="WS-DTL-REC",
        qualified_name="WS-DTL-REC",
        level=1,
        byte_offset=300,
        relative_offset=0,
        byte_length=80,
        children=[
            DataField(
                id="WS_DTL_TYPE",
                name="WS-DTL-TYPE",
                qualified_name="WS-DTL-REC.WS-DTL-TYPE",
                level=5,
                pic="X(1)",
                byte_offset=300,
                relative_offset=0,
                byte_length=1,
            ),
            DataField(
                id="WS_DTL_DATA",
                name="WS-DTL-DATA",
                qualified_name="WS-DTL-REC.WS-DTL-DATA",
                level=5,
                pic="X(79)",
                byte_offset=301,
                relative_offset=1,
                byte_length=79,
            ),
        ],
    )

    ws_buffers = DataField(
        id="WS_BUFFERS",
        name="WS-BUFFERS",
        qualified_name="WS-BUFFERS",
        level=1,
        byte_offset=500,
        relative_offset=0,
        byte_length=50,
        children=[
            DataField(
                id="WS_UPD_REC",
                name="WS-UPD-REC",
                qualified_name="WS-BUFFERS.WS-UPD-REC",
                level=5,
                byte_offset=515,
                relative_offset=15,
                byte_length=35,  # Intentional mismatch vs FD_UPD_RAW (40B)
                children=[
                    DataField(
                        id="WS_UPD_KEY",
                        name="WS-UPD-KEY",
                        qualified_name="WS-BUFFERS.WS-UPD-REC.WS-UPD-KEY",
                        level=10,
                        pic="X(10)",
                        byte_offset=515,
                        relative_offset=0,
                        byte_length=10,
                    ),
                    DataField(
                        id="WS_UPD_VAL",
                        name="WS-UPD-VAL",
                        qualified_name="WS-BUFFERS.WS-UPD-REC.WS-UPD-VAL",
                        level=10,
                        pic="X(25)",
                        byte_offset=525,
                        relative_offset=10,
                        byte_length=25,
                    ),
                ],
            ),
        ],
    )

    ws_mov_rec = DataField(
        id="WS_MOV_REC",
        name="WS-MOV-REC",
        qualified_name="WS-MOV-REC",
        level=1,
        byte_offset=600,
        relative_offset=0,
        byte_length=20,
        children=[
            DataField(
                id="WS_MOV_CODE",
                name="WS-MOV-CODE",
                qualified_name="WS-MOV-REC.WS-MOV-CODE",
                level=5,
                pic="X(5)",
                byte_offset=600,
                relative_offset=0,
                byte_length=5,
            ),
            DataField(
                id="WS_MOV_TEXT",
                name="WS-MOV-TEXT",
                qualified_name="WS-MOV-REC.WS-MOV-TEXT",
                level=5,
                pic="X(15)",
                byte_offset=605,
                relative_offset=5,
                byte_length=15,
            ),
        ],
    )

    dd = DataDictionary(
        file_controls=[
            FileControlEntry(select_name="IN-FILE", assign_to="UT-S-INFILE"),
            FileControlEntry(select_name="OUT-FILE", assign_to="UT-S-OUTFILE"),
            FileControlEntry(select_name="UPD-FILE", assign_to="DA-I-UPDFILE"),
            FileControlEntry(select_name="MOV-FILE", assign_to="UT-S-MOVFILE"),
            FileControlEntry(select_name="MATRIX-FILE", assign_to="UT-S-MATFILE"),
        ],
        file_section=[
            FileDescriptionEntry(name="IN-FILE", select_name="IN-FILE", records=[fd_in_raw]),
            FileDescriptionEntry(name="OUT-FILE", select_name="OUT-FILE", records=[fd_out_raw]),
            FileDescriptionEntry(name="UPD-FILE", select_name="UPD-FILE", records=[fd_upd_raw]),
            FileDescriptionEntry(name="MOV-FILE", select_name="MOV-FILE", records=[fd_mov_raw]),
            FileDescriptionEntry(name="MATRIX-FILE", select_name="MATRIX-FILE", records=[fd_matrix_rec]),
        ],
        working_storage_section=[ws_in_rec, ws_hdr_rec, ws_dtl_rec, ws_buffers, ws_mov_rec],
    )

    p_main = ParagraphNode(
        name="1000-MAIN",
        statements=[
            OpenStatementNode(
                expression="OPEN INPUT IN-FILE MATRIX-FILE OUTPUT OUT-FILE EXTEND MOV-FILE I-O UPD-FILE",
            ),
            ReadStatementNode(
                file="IN-FILE",
                into="WS-IN-REC",
                source_field_ids=["FD_IN_RAW"],
                target_field_ids=["WS_IN_REC"],
            ),
            WriteStatementNode(
                record="FD-OUT-RAW",
                from_expr="WS-HDR-REC",
                source_field_ids=["WS_HDR_REC"],
                target_field_ids=["FD_OUT_RAW"],
            ),
            WriteStatementNode(
                record="FD-OUT-RAW",
                from_expr="WS-DTL-REC",
                source_field_ids=["WS_DTL_REC"],
                target_field_ids=["FD_OUT_RAW"],
            ),
            RewriteStatementNode(
                record="FD-UPD-RAW",
                from_expr="WS-UPD-REC",
                source_field_ids=["WS_UPD_REC"],
                target_field_ids=["FD_UPD_RAW"],
            ),
            MoveStatementNode(
                from_expr="WS-MOV-REC",
                to_targets=["FD-MOV-RAW"],
                source_field_ids=["WS_MOV_REC"],
                target_field_ids=["FD_MOV_RAW"],
            ),
        ],
    )

    return ProgramModel(
        program_id="REC001",
        data_dictionary=dd,
        paragraphs=[p_main],
    )


class TestRecordLayouts(unittest.TestCase):
    def test_direction_classification_ws_associations_and_positions(self):
        model = _build_batch_program()
        layouts = model.get_record_layouts(
            file_mappings=[
                {
                    "fd_name": "IN-FILE",
                    "select_name": "IN-FILE",
                    "dd_name": "INFILE",
                    "dsn": "PROD.CUST.IN",
                    "io_type": "INPUT",
                }
            ]
        )

        by_key = {(rl.fd_name, rl.record_name, rl.layout_source): rl for rl in layouts}

        # 1. IN-FILE raw buffer marked as raw, WS-IN-REC associated via READ_INTO
        fd_in = by_key[("IN-FILE", "FD-IN-RAW", "FD_RECORD")]
        self.assertTrue(fd_in.is_raw_buffer)
        self.assertEqual(fd_in.direction, "INPUT")
        self.assertIn("OPEN INPUT", fd_in.direction_sources)
        self.assertIn("READ", fd_in.direction_sources)
        self.assertIn("JCL:INPUT", fd_in.direction_sources)
        self.assertEqual(fd_in.dsns, ["PROD.CUST.IN"])

        ws_in = by_key[("IN-FILE", "WS-IN-REC", "READ_INTO")]
        self.assertFalse(ws_in.is_raw_buffer)
        self.assertEqual(ws_in.direction, "INPUT")
        self.assertEqual(ws_in.associated_fd_record, "FD-IN-RAW")
        self.assertEqual(ws_in.byte_length, 99)
        self.assertFalse(ws_in.length_mismatch)

        # Verify 1-based COBOL/SDSF/File Manager positions + REDEFINES overlay
        self.assertEqual(len(ws_in.tracks), 2)
        primary = ws_in.tracks[0]
        self.assertEqual(primary.track_kind, "PRIMARY")
        self.assertEqual(
            [(s.field_name, s.pos_range, s.byte_length) for s in primary.slots],
            [
                ("WS-IN-ID", "1-50", 50),
                ("WS-IN-BODY", "51-98", 48),
                ("WS-IN-STAT", "99", 1),
            ],
        )

        redef_track = ws_in.tracks[1]
        self.assertEqual(redef_track.track_kind, "REDEFINES")
        self.assertEqual(redef_track.redefines_target, "WS-IN-BODY")
        self.assertEqual(
            [(s.field_name, s.pos_range, s.byte_length) for s in redef_track.slots],
            [
                ("WS-IN-AMT", "51-56", 6),
                ("FILLER", "57-98", 42),
            ],
        )

        # 2. Multi-record WRITE FROM on OUT-FILE
        ws_hdr = by_key[("OUT-FILE", "WS-HDR-REC", "WRITE_FROM")]
        ws_dtl = by_key[("OUT-FILE", "WS-DTL-REC", "WRITE_FROM")]
        self.assertEqual(ws_hdr.direction, "OUTPUT")
        self.assertEqual(ws_dtl.direction, "OUTPUT")
        self.assertEqual(
            [(s.field_name, s.pos_range) for s in ws_hdr.tracks[0].slots],
            [("WS-HDR-TYPE", "1"), ("WS-HDR-TITLE", "2-80")],
        )

        # 3. Level 05 WS sub-record via REWRITE FROM + length mismatch detection
        ws_upd = by_key[("UPD-FILE", "WS-UPD-REC", "REWRITE_FROM")]
        self.assertEqual(ws_upd.direction, "I-O")
        self.assertTrue(ws_upd.length_mismatch)
        self.assertEqual(ws_upd.fd_byte_length, 40)
        self.assertEqual(ws_upd.byte_length, 35)
        # Level 05 WS sub-record inside WS-BUFFERS must start at Pos 1!
        self.assertEqual(
            [(s.field_name, s.pos_range) for s in ws_upd.tracks[0].slots],
            [("WS-UPD-KEY", "1-10"), ("WS-UPD-VAL", "11-35")],
        )

        # 4. MOVE fallback for opaque raw FD buffer
        ws_mov = by_key[("MOV-FILE", "WS-MOV-REC", "MOVE_TO_FD")]
        self.assertEqual(ws_mov.direction, "OUTPUT")
        self.assertIn("OPEN EXTEND", ws_mov.direction_sources)

        # 5. OCCURS element breakdown track
        mat = by_key[("MATRIX-FILE", "FD-MATRIX-REC", "FD_RECORD")]
        self.assertEqual(mat.direction, "INPUT")
        self.assertEqual(len(mat.tracks), 2)
        self.assertEqual(
            [(s.field_name, s.pos_range) for s in mat.tracks[0].slots],
            [("MAT-KEY", "1-4"), ("MAT-BUCKETS", "5-40")],
        )
        self.assertEqual(mat.tracks[1].track_kind, "OCCURS_ELEMENT")
        self.assertEqual(
            [(s.field_name, s.pos_range) for s in mat.tracks[1].slots],
            [("MAT-CODE", "1"), ("MAT-VAL", "2-3")],
        )

    def test_python_and_js_csv_exact_parity(self):
        model = _build_batch_program()
        gen = DataDictionaryGenerator(
            model,
            file_mappings=[
                {
                    "fd_name": "IN-FILE",
                    "select_name": "IN-FILE",
                    "dd_name": "INFILE",
                    "dsn": "PROD.CUST.IN",
                    "io_type": "INPUT",
                }
            ],
        )

        html_out = gen.to_html()
        self.assertIn('id="recordLayoutsCard"', html_out)
        self.assertIn('id="btnExportRecordLayoutsCsv"', html_out)
        self.assertIn('id="btnExportDictCsv"', html_out)
        self.assertIn('id="embeddedRecordLayouts"', html_out)
        self.assertIn('id="embeddedDictionaryRows"', html_out)
        self.assertIn("byte-slot", html_out)

        # Verify horizontal record CSV structure in Python
        rec_csv_all = gen.to_record_layout_csv()
        rec_csv_in = gen.to_record_layout_csv(direction="INPUT")
        rec_csv_out = gen.to_record_layout_csv(direction="OUTPUT")
        self.assertIn("Direction: INPUT", rec_csv_in)
        self.assertNotIn("Direction: OUTPUT", rec_csv_in)
        self.assertIn("Direction: OUTPUT", rec_csv_out)
        self.assertNotIn("Direction: INPUT", rec_csv_out)
        self.assertIn("Pos 1-50,Pos 51-98,Pos 99", rec_csv_in)
        self.assertIn("=== REDEFINES OVERLAY ===", rec_csv_in)
        self.assertIn("=== OCCURS ELEMENT ===", rec_csv_in)

        # Verify vertical CSV parses cleanly
        parsed_vert = list(csv.DictReader(io.StringIO(gen.to_csv())))
        self.assertEqual(len(parsed_vert), len(gen.rows))

        # Exact byte-for-byte parity with table.js.j2 under Node.js
        ctx = gen._build_context()
        table_js = Path("cobolscope/templates/data_dictionary/table.js.j2").resolve()
        with tempfile.TemporaryDirectory() as tmp_dir:
            driver = Path(tmp_dir) / "parity_check.js"
            payload_path = Path(tmp_dir) / "payload.json"
            payload_path.write_text(
                json.dumps({
                    "dictionary_rows": ctx["dictionary_rows"],
                    "record_layouts": ctx["record_layouts"],
                }),
                encoding="utf-8",
            )
            driver.write_text(
                f"""
const fs = require("fs");
const mod = require({json.dumps(str(table_js))});
const payload = JSON.parse(fs.readFileSync({json.dumps(str(payload_path))}, "utf-8"));
console.log(JSON.stringify({{
  dictCsv: mod.formatDataDictionaryCsv(payload.dictionary_rows),
  recCsvAll: mod.formatRecordLayoutsCsv(payload.record_layouts, {{ direction: "ALL", includeRawBuffers: false }}),
  recCsvIn: mod.formatRecordLayoutsCsv(payload.record_layouts, {{ direction: "INPUT", includeRawBuffers: false }}),
  recCsvOut: mod.formatRecordLayoutsCsv(payload.record_layouts, {{ direction: "OUTPUT", includeRawBuffers: false }}),
}}));
""",
                encoding="utf-8",
            )
            proc = subprocess.run(["node", str(driver)], capture_output=True, text=True, check=True)
            out = json.loads(proc.stdout)

        self.assertEqual(out["dictCsv"], gen.to_csv())
        self.assertEqual(out["recCsvAll"], rec_csv_all)
        self.assertEqual(out["recCsvIn"], rec_csv_in)
        self.assertEqual(out["recCsvOut"], rec_csv_out)

    def test_cli_and_generate_data_dictionary_record_csv(self):
        model = _build_batch_program()
        args = parse_args(["PROG.cbl", "--dict", "--dict-format", "record_csv"])
        self.assertEqual(args.dict_format, "record_csv")

        out = generate_data_dictionary(model, format="record_csv")
        self.assertIn("=== RECORD LAYOUT ===", out)
        self.assertIn("Pos 1-50", out)


if __name__ == "__main__":
    unittest.main()
