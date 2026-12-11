"""
Behavioral tests for Candidate 1: Deepened Canonical IR dataflow, Memory Alias,
Condition-88 / literal value domain, copybook provenance, FD-to-SELECT linking,
and ProgramModel interface.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cobolscope.cache import IR_SCHEMA_VERSION, CacheManager, compute_config_hash
from cobolscope.models import (
    AnyStatementNode,
    CallStatementNode,
    DataField,
    MemoryAliasKind,
    ProgramModel,
)
from cobolscope.parser import parse

SAMPLE_COPYBOOK = """\
       01  {PREFIX}-REC.
           05  {PREFIX}-CUST-ID         PIC X(8)    VALUE '00000000'.
           05  {PREFIX}-AMT             PIC S9(7)V99 COMP-3.
           05  {PREFIX}-STATUS          PIC X(1)    VALUE 'N'.
               88  {PREFIX}-ACTIVE                  VALUE 'A'.
               88  {PREFIX}-TIER                    VALUE '1' THRU '3'.
"""

SAMPLE_FIXED_COBOL = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. CAND1PGM.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT IN-CUST-FILE ASSIGN TO CUSTDD.
           SELECT OUT-CUST-FILE ASSIGN TO OUTDD.
       DATA DIVISION.
       FILE SECTION.
       FD  IN-CUST-FILE.
       01  FD-IN-RECORD.
           05  FD-IN-ID                 PIC X(8).
           05  FD-IN-AMT                PIC S9(7)V99 COMP-3.
           05  FD-IN-FLAG               PIC X(1).
       FD  OUT-CUST-FILE.
       01  FD-OUT-RECORD.
           05  FD-OUT-ID                PIC X(8).
           05  FD-OUT-AMT               PIC S9(7)V99 COMP-3.
           05  FD-OUT-FLAG              PIC X(1).
       WORKING-STORAGE SECTION.
       01  WS-WORK-GROUP.
           05  WS-A                     PIC 9(4)    VALUE 10.
           05  WS-B                     PIC 9(4)    VALUE 20.
           05  WS-C                     PIC 9(6).
           05  WS-REM                   PIC 9(4).
           05  WS-CODE                  PIC X(1).
               88  CODE-ACTIVE                      VALUE 'A'.
               88  CODE-RANGE                       VALUE '1' THRU '5'.
           05  WS-BUF                   PIC X(20).
           05  WS-BUF-OVERLAY REDEFINES WS-BUF.
               10  WS-OV-HEAD           PIC X(8).
               10  WS-OV-TAIL           PIC X(12).
           05  WS-PART-1                PIC X(4).
           05  WS-PART-2                PIC X(4).
           05  WS-OUT-STR               PIC X(30).
           66  WS-PARTS-ALIAS RENAMES WS-PART-1 THRU WS-PART-2.
       01  WS-CORR-SRC.
           05  CORR-KEY                 PIC X(8).
           05  CORR-VAL                 PIC 9(5).
       01  WS-CORR-TGT.
           05  CORR-KEY                 PIC X(8).
           05  CORR-VAL                 PIC 9(5).
       01  WS-IN-BUFFER.
           05  BUF-CUST-ID              PIC X(8).
           05  BUF-AMT                  PIC S9(7)V99 COMP-3.
           05  BUF-FLAG                 PIC X(1).
       01  WS-OUT-BUFFER.
           05  OUT-CUST-ID              PIC X(8).
           05  OUT-AMT                  PIC S9(7)V99 COMP-3.
           05  OUT-FLAG                 PIC X(1).
       01  WS-IDX-COUNTER               PIC 9(4) COMP.
       01  WS-TALLY-CNT                 PIC 9(4).
       01  WS-CALLEE-PGM                PIC X(8)    VALUE 'SUBPROG1'.
       01  WS-ARG-1                     PIC X(10).
       01  WS-ARG-2                     PIC 9(5) COMP-3.
       LINKAGE SECTION.
       01  LK-PARAM-1                   PIC X(10).
       01  LK-PARAM-2                   PIC 9(5) COMP-3.
       PROCEDURE DIVISION USING LK-PARAM-1 BY VALUE LK-PARAM-2.
       MAIN-SEC SECTION.
       1000-ARITH-FLOW.
           ADD WS-A TO WS-B
           ADD WS-A WS-B GIVING WS-C
           SUBTRACT WS-A FROM WS-B
           SUBTRACT WS-A FROM WS-B GIVING WS-C
           MULTIPLY WS-A BY WS-B
           MULTIPLY WS-A BY WS-B GIVING WS-C
           DIVIDE WS-A INTO WS-B
           DIVIDE WS-B BY WS-A GIVING WS-C REMAINDER WS-REM
           COMPUTE WS-C = WS-A + WS-B * 2
           .
       2000-STRING-SET-INSPECT.
           STRING WS-PART-1 WS-PART-2 DELIMITED BY SIZE
               INTO WS-OUT-STR
           UNSTRING WS-BUF DELIMITED BY '-'
               INTO WS-PART-1 WS-PART-2
               TALLYING IN WS-TALLY-CNT
           SET CODE-ACTIVE TO TRUE
           SET WS-IDX-COUNTER UP BY 1
           INSPECT WS-BUF TALLYING WS-TALLY-CNT FOR ALL 'X'
           INSPECT WS-OUT-STR REPLACING ALL 'A' BY 'B'
           .
       3000-IO-AND-GROUP-FLOW.
           READ IN-CUST-FILE INTO WS-IN-BUFFER
           MOVE WS-IN-BUFFER TO WS-OUT-BUFFER
           MOVE CORRESPONDING WS-CORR-SRC TO WS-CORR-TGT
           MOVE 'Z' TO WS-CODE
           MOVE WS-BUF(3:5) TO WS-PART-1
           MOVE CORR-KEY OF WS-CORR-SRC TO CORR-KEY OF WS-CORR-TGT
           IF WS-CODE = 'P' OR CODE-ACTIVE
               WRITE FD-OUT-RECORD FROM WS-OUT-BUFFER
           END-IF
           REWRITE FD-OUT-RECORD FROM WS-OUT-BUFFER
           CALL WS-CALLEE-PGM USING BY REFERENCE WS-ARG-1
                                    BY CONTENT WS-ARG-2
           GOBACK
           .
"""

SAMPLE_COPY_HOST_COBOL = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. CPYHOST.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-COPY-1.
           COPY CUSTBOOK REPLACING ==:PFX:== BY ==IN==.
       01  WS-COPY-2.
           COPY CUSTBOOK REPLACING ==:PFX:== BY ==OUT==.
       PROCEDURE DIVISION.
       MAIN-PARA.
           MOVE IN-CUST-ID TO OUT-CUST-ID
           GOBACK.
"""

COPYBOOK_TEMPLATE = """\
       05  :PFX:-CUST-ID                PIC X(8).
       05  :PFX:-AMT                    PIC S9(5)V99 COMP-3.
"""


class TestCandidate1DataflowAndAliases(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = Path(tempfile.mkdtemp(prefix="cobolscope_cand1_"))
        cls.src_file = cls.temp_dir / "CAND1PGM.cbl"
        cls.src_file.write_text(SAMPLE_FIXED_COBOL, encoding="utf-8")
        raw = parse(str(cls.src_file), format="FIXED", ignore_syntax_errors=False)
        cls.model = ProgramModel.from_dict(raw)

    @classmethod
    def tearDownClass(cls) -> None:
        import shutil
        if cls.temp_dir.exists():
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def _find_stmt(self, para_name: str, verb: str, substr: str = "") -> AnyStatementNode:
        para = self.model.get_paragraph(para_name)
        assert para is not None, f"Paragraph {para_name} not found"
        for root in para.statements:
            for stmt in root.walk_tree():
                if stmt.type == verb and (not substr or substr in (stmt.raw_text or "")):
                    return stmt
        raise AssertionError(f"Statement {verb} ({substr}) not found in {para_name}")

    def _field(self, name: str) -> DataField:
        field = self.model.find_field(name)
        assert field is not None, f"Field {name} not found"
        return field

    def _field_id(self, name: str) -> str:
        field = self._field(name)
        assert field.id is not None, f"Field {name} has no id"
        return field.id

    def test_schema_version_and_fd_select_name(self):
        self.assertEqual(self.model.ir_schema_version, IR_SCHEMA_VERSION)
        fds = {fd.name.upper(): fd for fd in self.model.data_dictionary.file_section}
        self.assertIn("IN-CUST-FILE", fds)
        self.assertEqual(fds["IN-CUST-FILE"].select_name, "IN-CUST-FILE")
        self.assertEqual(fds["IN-CUST-FILE"].assign_to, "CUSTDD")
        self.assertEqual(fds["OUT-CUST-FILE"].select_name, "OUT-CUST-FILE")
        self.assertEqual(fds["OUT-CUST-FILE"].assign_to, "OUTDD")

    def test_pic_numeric_geometry(self):
        ws_a = self._field("WS-A")
        self.assertEqual(ws_a.integer_digits, 4)
        self.assertEqual(ws_a.scale_digits, 0)
        self.assertFalse(ws_a.is_signed)

        fd_amt = self._field("FD-IN-AMT")
        self.assertEqual(fd_amt.integer_digits, 7)
        self.assertEqual(fd_amt.scale_digits, 2)
        self.assertTrue(fd_amt.is_signed)

    def test_arithmetic_targets_and_sources(self):
        ws_a = self._field_id("WS-A")
        ws_b = self._field_id("WS-B")
        ws_c = self._field_id("WS-C")
        ws_rem = self._field_id("WS-REM")

        add_to = self._find_stmt("1000-ARITH-FLOW", "ADD", "ADD WS-A TO WS-B")
        self.assertIn(ws_a, add_to.source_field_ids)
        self.assertIn(ws_b, add_to.source_field_ids)
        self.assertIn(ws_b, add_to.target_field_ids)

        add_giving = self._find_stmt("1000-ARITH-FLOW", "ADD", "GIVING WS-C")
        self.assertIn(ws_a, add_giving.source_field_ids)
        self.assertIn(ws_b, add_giving.source_field_ids)
        self.assertIn(ws_c, add_giving.target_field_ids)
        self.assertNotIn(ws_b, add_giving.target_field_ids)

        sub_from = self._find_stmt("1000-ARITH-FLOW", "SUBTRACT", "SUBTRACT WS-A FROM WS-B")
        self.assertIn(ws_a, sub_from.source_field_ids)
        self.assertIn(ws_b, sub_from.target_field_ids)

        mul_giving = self._find_stmt("1000-ARITH-FLOW", "MULTIPLY", "GIVING WS-C")
        self.assertIn(ws_a, mul_giving.source_field_ids)
        self.assertIn(ws_b, mul_giving.source_field_ids)
        self.assertIn(ws_c, mul_giving.target_field_ids)

        div_rem = self._find_stmt("1000-ARITH-FLOW", "DIVIDE", "REMAINDER WS-REM")
        self.assertIn(ws_a, div_rem.source_field_ids)
        self.assertIn(ws_b, div_rem.source_field_ids)
        self.assertIn(ws_c, div_rem.target_field_ids)
        self.assertIn(ws_rem, div_rem.target_field_ids)

        comp = self._find_stmt("1000-ARITH-FLOW", "COMPUTE")
        self.assertIn(ws_a, comp.source_field_ids)
        self.assertIn(ws_b, comp.source_field_ids)
        self.assertIn(ws_c, comp.target_field_ids)

    def test_string_unstring_set_and_inspect_targets(self):
        p1 = self._field_id("WS-PART-1")
        p2 = self._field_id("WS-PART-2")
        out_str = self._field_id("WS-OUT-STR")
        ws_buf = self._field_id("WS-BUF")
        ws_code = self._field_id("WS-CODE")
        ws_idx = self._field_id("WS-IDX-COUNTER")
        ws_tally = self._field_id("WS-TALLY-CNT")

        str_stmt = self._find_stmt("2000-STRING-SET-INSPECT", "STRING")
        self.assertIn(p1, str_stmt.source_field_ids)
        self.assertIn(p2, str_stmt.source_field_ids)
        self.assertIn(out_str, str_stmt.target_field_ids)

        unstr = self._find_stmt("2000-STRING-SET-INSPECT", "UNSTRING")
        self.assertIn(ws_buf, unstr.source_field_ids)
        self.assertIn(p1, unstr.target_field_ids)
        self.assertIn(p2, unstr.target_field_ids)
        self.assertIn(ws_tally, unstr.target_field_ids)

        set_88 = self._find_stmt("2000-STRING-SET-INSPECT", "SET", "CODE-ACTIVE")
        self.assertIn(ws_code, set_88.target_field_ids)
        self.assertIn("CODE-ACTIVE", set_88.condition_88_names)
        self.assertIn("A", set_88.literal_values)

        set_by = self._find_stmt("2000-STRING-SET-INSPECT", "SET", "UP BY")
        self.assertIn(ws_idx, set_by.target_field_ids)
        self.assertIn(ws_idx, set_by.source_field_ids)

        insp_tally = self._find_stmt("2000-STRING-SET-INSPECT", "INSPECT", "TALLYING")
        self.assertIn(ws_buf, insp_tally.source_field_ids)
        self.assertIn(ws_tally, insp_tally.target_field_ids)

        insp_rep = self._find_stmt("2000-STRING-SET-INSPECT", "INSPECT", "REPLACING")
        self.assertIn(out_str, insp_rep.target_field_ids)

    def test_qualified_refmod_read_into_and_group_projection(self):
        fd_in_id = self._field_id("FD-IN-ID")
        buf_cust_id = self._field_id("BUF-CUST-ID")
        out_cust_id = self._field_id("OUT-CUST-ID")
        corr_src_key = self._field_id("CORR-KEY OF WS-CORR-SRC")
        corr_tgt_key = self._field_id("CORR-KEY OF WS-CORR-TGT")
        corr_src_val = self._field_id("CORR-VAL OF WS-CORR-SRC")
        corr_tgt_val = self._field_id("CORR-VAL OF WS-CORR-TGT")
        ws_buf_id = self._field_id("WS-BUF")

        self.assertNotEqual(corr_src_key, corr_tgt_key)

        # Qualified MOVE resolves exact source & target fields
        qual_move = self._find_stmt("3000-IO-AND-GROUP-FLOW", "MOVE", "CORR-KEY OF WS-CORR-SRC")
        self.assertEqual(qual_move.source_field_ids, [corr_src_key])
        self.assertEqual(qual_move.target_field_ids, [corr_tgt_key])

        # Reference modification captured on WS-BUF(3:5)
        refmod_move = self._find_stmt("3000-IO-AND-GROUP-FLOW", "MOVE", "WS-BUF(3:5)")
        self.assertTrue(len(refmod_move.ref_modifications) >= 1)
        rm = refmod_move.ref_modifications[0]
        self.assertEqual(rm.field_id, ws_buf_id)
        self.assertEqual(rm.offset_expr, "3")
        self.assertEqual(rm.length_expr, "5")

        # READ INTO + MOVE group projections trace FD-IN-ID -> BUF-CUST-ID -> OUT-CUST-ID
        df_fd_in = self.model.get_field_dataflow(fd_in_id)
        self.assertTrue(
            any(e.target_field_id == buf_cust_id and e.verb == "READ" and e.is_projected_from_group for e in df_fd_in.outgoing),
            f"Expected projected READ edge from FD-IN-ID to BUF-CUST-ID, got {df_fd_in.outgoing}",
        )

        df_out_cust = self.model.get_field_dataflow(out_cust_id)
        self.assertTrue(
            any(e.source_field_id == buf_cust_id and e.verb == "MOVE" and e.is_projected_from_group for e in df_out_cust.incoming),
            f"Expected projected MOVE edge from BUF-CUST-ID to OUT-CUST-ID, got {df_out_cust.incoming}",
        )

        # MOVE CORRESPONDING projected CORR-VAL -> CORR-VAL
        df_corr_val = self.model.get_field_dataflow(corr_src_val)
        self.assertTrue(
            any(e.target_field_id == corr_tgt_val and e.is_projected_from_group for e in df_corr_val.outgoing),
            f"Expected MOVE CORRESPONDING edge to CORR-VAL OF WS-CORR-TGT, got {df_corr_val.outgoing}",
        )

    def test_memory_aliases_and_renames_bounds(self):
        ren = self._field("WS-PARTS-ALIAS")
        assert ren.id is not None
        part1_id = self._field_id("WS-PART-1")
        part2_id = self._field_id("WS-PART-2")
        work_group_id = self._field_id("WS-WORK-GROUP")

        self.assertEqual(ren.level, 66)
        self.assertEqual(ren.byte_length, 8)
        self.assertEqual(ren.renames_from_field_id, part1_id)
        self.assertEqual(ren.renames_thru_field_id, part2_id)

        ren_aliases = self.model.get_memory_aliases(ren.id)
        ren_targets = {m.field_id: m.kind for m in ren_aliases}
        self.assertEqual(ren_targets.get(part1_id), MemoryAliasKind.RENAMES_SPAN)
        self.assertEqual(ren_targets.get(part2_id), MemoryAliasKind.RENAMES_SPAN)
        self.assertEqual(ren_targets.get(work_group_id), MemoryAliasKind.RENAMES_SPAN)

        part1_aliases = {m.field_id: m.kind for m in self.model.get_memory_aliases("WS-PART-1")}
        self.assertEqual(part1_aliases.get(ren.id), MemoryAliasKind.RENAMES_SPAN)

        buf_aliases = self.model.get_memory_aliases("WS-BUF")
        by_name = {m.field_name: m.kind for m in buf_aliases}
        self.assertEqual(by_name.get("WS-WORK-GROUP"), MemoryAliasKind.PARENT_GROUP)
        self.assertEqual(by_name.get("WS-BUF-OVERLAY"), MemoryAliasKind.REDEFINES_OVERLAY)
        self.assertEqual(by_name.get("WS-OV-HEAD"), MemoryAliasKind.REDEFINES_OVERLAY)
        self.assertEqual(by_name.get("WS-PART-1"), MemoryAliasKind.SIBLING_OFFSET_SHIFT)

        grp_aliases = self.model.get_memory_aliases("WS-WORK-GROUP")
        self.assertTrue(any(m.field_name == "WS-BUF" and m.kind == MemoryAliasKind.CHILD_FIELD for m in grp_aliases))

    def test_value_domain_and_get_field_references_fix(self):
        domain = self.model.get_field_value_domain("WS-CODE")
        self.assertEqual(len(domain.conditions_88), 2)
        self.assertIn("A", domain.assigned_literals)
        self.assertIn("Z", domain.assigned_literals)
        self.assertIn("P", domain.compared_literals)
        self.assertIn("A", domain.compared_literals)

        # Structured Condition88 interval check (1 THRU 5)
        range_c88 = next(c for c in domain.conditions_88 if c.name == "CODE-RANGE")
        self.assertTrue(len(range_c88.value_intervals) >= 1)
        self.assertEqual(range_c88.value_intervals[0].from_value, "1")
        self.assertEqual(range_c88.value_intervals[0].thru_value, "5")

        # Fixed get_field_references() must return ParagraphNode objects even inside SECTIONs
        refs = self.model.get_field_references("WS-A")
        ref_names = [p.name for p in refs]
        self.assertIn("1000-ARITH-FLOW", ref_names)

    def test_procedure_using_and_call_arguments(self):
        self.assertEqual(len(self.model.using_parameters), 2)
        self.assertEqual(self.model.using_parameters[0].ordinal, 0)
        self.assertEqual(self.model.using_parameters[0].name, "LK-PARAM-1")
        self.assertEqual(self.model.using_parameters[0].mode, "BY_REFERENCE")
        self.assertEqual(self.model.using_parameters[0].field_id, self._field_id("LK-PARAM-1"))

        self.assertEqual(self.model.using_parameters[1].ordinal, 1)
        self.assertEqual(self.model.using_parameters[1].name, "LK-PARAM-2")
        self.assertEqual(self.model.using_parameters[1].mode, "BY_VALUE")
        self.assertEqual(self.model.using_parameters[1].field_id, self._field_id("LK-PARAM-2"))

        call_stmt = self._find_stmt("3000-IO-AND-GROUP-FLOW", "CALL")
        assert isinstance(call_stmt, CallStatementNode)
        self.assertEqual(len(call_stmt.call_arguments), 2)
        self.assertEqual(call_stmt.call_arguments[0].mode, "BY_REFERENCE")
        self.assertEqual(call_stmt.call_arguments[0].field_id, self._field_id("WS-ARG-1"))
        self.assertEqual(call_stmt.call_arguments[1].mode, "BY_CONTENT")
        self.assertEqual(call_stmt.call_arguments[1].field_id, self._field_id("WS-ARG-2"))

    def test_copybook_provenance_and_multi_inclusion_disambiguation(self):
        copy_dir = self.temp_dir / "copy"
        copy_dir.mkdir(exist_ok=True)
        (copy_dir / "CUSTBOOK.cpy").write_text(COPYBOOK_TEMPLATE, encoding="utf-8")
        host_src = self.temp_dir / "CPYHOST.cbl"
        host_src.write_text(SAMPLE_COPY_HOST_COBOL, encoding="utf-8")

        raw = parse(str(host_src), copybook_dirs=[str(copy_dir)], format="FIXED", ignore_syntax_errors=False)
        model = ProgramModel.from_dict(raw)

        in_id = model.find_field("IN-CUST-ID")
        out_id = model.find_field("OUT-CUST-ID")
        assert in_id is not None
        assert out_id is not None
        self.assertNotEqual(in_id.id, out_id.id)
        self.assertEqual(in_id.copybook_field_id, "CUSTBOOK:L1")
        self.assertEqual(out_id.copybook_field_id, "CUSTBOOK:L1")

    def test_cache_schema_version_invalidation(self):
        h_v1 = compute_config_hash({"format": "FIXED", "ir_schema_version": 1})
        h_v2 = compute_config_hash({"format": "FIXED"})
        self.assertNotEqual(h_v1, h_v2)

        cm = CacheManager(cache_dir=self.temp_dir / "cas", enabled=True)
        ir_path = self.temp_dir / "ir_dump.json"
        ir_path.write_text(json.dumps({"programId": "TEST"}), encoding="utf-8")
        cm.store_cached_ir(self.src_file, ir_path, {"format": "FIXED", "ir_schema_version": 1})
        self.assertIsNone(cm.get_cached_ir(self.src_file, {"format": "FIXED"}))
        cm.store_cached_ir(self.src_file, ir_path, {"format": "FIXED"})
        self.assertIsNotNone(cm.get_cached_ir(self.src_file, {"format": "FIXED"}))
