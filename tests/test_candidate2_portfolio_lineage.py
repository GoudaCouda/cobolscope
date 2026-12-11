"""
tests.test_candidate2_portfolio_lineage
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

End-to-end behavioral verification for Candidate 2:
- JCL GDG normalization, SET/&SYMBOL substitution, in-stream PROC...PEND expansion + DD overrides
- Dataset -> SELECT -> FD -> 01 Record -> Field lineage across Jobs (direct & SORT/utility-bridged)
- Inter-Program CALL ... USING -> PROCEDURE DIVISION USING ordinal binding & length-mismatch detection
- Cross-Program Copybook & canonical copybook_field_id inverted index across COPY REPLACING
- JCL cache schema versioning (JCL_SCHEMA_VERSION = 2)
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cobolscope.cache import CacheManager
from cobolscope.models import JCL_SCHEMA_VERSION, ProgramModel, split_gdg_dsn
from cobolscope.parser import parse, parse_jcl
from cobolscope.parser.jcl_parser import JclParser
from cobolscope.portfolio import link_portfolio


PROD_PROGRAM_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PRODPGM.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT TRANS-OUT ASSIGN TO UT-S-OUTDD.
       DATA DIVISION.
       FILE SECTION.
       FD  TRANS-OUT.
       01  FD-TRANS-REC.
           05 FD-ACCT-ID        PIC X(8).
           05 FD-BRANCH-CODE    PIC X(4).
           05 FD-SEQ-NUM        PIC 9(6).
       WORKING-STORAGE SECTION.
       01  WS-BUILD-REC.
           05 WS-ACCT-ID        PIC X(8) VALUE '00001234'.
           05 WS-BRANCH-CODE    PIC X(4) VALUE 'NYC1'.
           05 WS-SEQ-NUM        PIC 9(6) VALUE 42.
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN OUTPUT TRANS-OUT.
           MOVE WS-ACCT-ID TO FD-ACCT-ID.
           WRITE FD-TRANS-REC FROM WS-BUILD-REC.
           CLOSE TRANS-OUT.
           STOP RUN.
"""

CONS_PROGRAM_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. CONSPGM.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT TRANS-IN ASSIGN TO INDD.
       DATA DIVISION.
       FILE SECTION.
       FD  TRANS-IN.
       01  FD-IN-REC.
           05 IN-ACCT-ID        PIC X(8).
           05 IN-LOC-KEY        PIC X(10).
       WORKING-STORAGE SECTION.
       01  WS-WORK-ACCT         PIC X(8).
       01  WS-WORK-REC.
           05 WS-WORK-ID        PIC X(8).
           05 WS-WORK-KEY       PIC X(10).
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN INPUT TRANS-IN.
           READ TRANS-IN INTO WS-WORK-REC.
           MOVE IN-ACCT-ID TO WS-WORK-ACCT.
           CLOSE TRANS-IN.
           STOP RUN.
"""

CALLER_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. CALLPGM.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-CUST-ID           PIC X(12) VALUE 'CUST00000001'.
       01  WS-AMT               PIC 9(5)  VALUE 100.
       01  WS-STATUS            PIC XX    VALUE SPACES.
       01  WS-DYN-TARGET        PIC X(8)  VALUE 'SUBPGM'.
       PROCEDURE DIVISION.
       MAIN-PARA.
           CALL 'SUBPGM' USING WS-CUST-ID
                               BY CONTENT WS-AMT
                               BY REFERENCE WS-STATUS.
           CALL WS-DYN-TARGET USING WS-CUST-ID BY REFERENCE WS-AMT WS-STATUS.
           STOP RUN.
"""

CALLEE_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. SUBPGM.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-WORK-ID           PIC X(8).
       LINKAGE SECTION.
       01  LK-CUST-ID           PIC X(8).
       01  LK-AMT               PIC 9(5).
       01  LK-STATUS            PIC XX.
       PROCEDURE DIVISION USING LK-CUST-ID
                                BY VALUE LK-AMT
                                BY REFERENCE LK-STATUS.
       SUB-PARA.
           MOVE LK-CUST-ID TO WS-WORK-ID.
           MOVE 'OK' TO LK-STATUS.
           GOBACK.
"""

SHARED_COPYBOOK = """\
       01  :TAG:-SHARED-REC.
           05 :TAG:-RECORD-KEY      PIC X(10).
           05 :TAG:-AMOUNT          PIC 9(7)V99 COMP-3.
"""

COPY_PGM_1_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. COPYONE.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       COPY SHARECPY REPLACING ==:TAG:== BY ==ONE==.
       PROCEDURE DIVISION.
       MAIN-PARA.
           MOVE 'KEY1' TO ONE-RECORD-KEY.
           STOP RUN.
"""

COPY_PGM_2_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. COPYTWO.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       COPY SHARECPY REPLACING ==:TAG:== BY ==TWO==.
       PROCEDURE DIVISION.
       MAIN-PARA.
           MOVE 'KEY2' TO TWO-RECORD-KEY.
           STOP RUN.
"""


class Candidate2PortfolioLineageTests(unittest.TestCase):
    def _parse_program(
        self,
        tmp_path: Path,
        filename: str,
        source: str,
        copybook_dirs: list[str | Path] | None = None,
    ) -> ProgramModel:
        src_file = tmp_path / filename
        src_file.write_text(source, encoding="utf-8")
        raw = parse(
            str(src_file),
            copybook_dirs=copybook_dirs,
            format="FIXED",
            ignore_syntax_errors=False,
        )
        return ProgramModel.from_dict(raw)

    def test_gdg_split_and_jcl_instream_proc_symbol_expansion(self) -> None:
        self.assertEqual(split_gdg_dsn("PROD.ACCT.TRANS(+1)"), ("PROD.ACCT.TRANS", "+1"))
        self.assertEqual(split_gdg_dsn("PROD.ACCT.TRANS(0)"), ("PROD.ACCT.TRANS", "0"))
        self.assertEqual(split_gdg_dsn("SYS1.PROCLIB(MYMEM)"), ("SYS1.PROCLIB(MYMEM)", None))

        jcl = """//BATCH01  JOB (100),'PROC TEST',CLASS=A
//         SET ENV=PROD
//         SET TEMP=SHOULD_NOT_TOUCH_DOUBLE_AMP
//MYPROC   PROC HLQ=&ENV,CUST=DEFAULT
//PS1      EXEC PGM=PRODPGM,PARM='&CUST'
//INDD     DD DSN=&HLQ..RAW.INPUT(+1),DISP=SHR
//OUTDD    DD DSN=&&TEMPWORK,DISP=(NEW,PASS)
//PS2      EXEC PGM=CONSPGM
//INDD     DD DSN=&&TEMPWORK,DISP=(OLD,DELETE)
//OUT2     DD DSN=&HLQ..FINAL.OUT(0),DISP=SHR
//         PEND
//STEP10   EXEC MYPROC,CUST=ACME
//PS1.INDD DD DSN=OVR.&ENV..INPUT,DISP=SHR
"""
        job = JclParser(jcl, filename="BATCH01.jcl").parse()
        self.assertEqual(len(job.steps), 2)

        ps1 = job.get_step("STEP10.PS1")
        self.assertIsNotNone(ps1)
        assert ps1 is not None
        self.assertEqual(ps1.proc_name, "MYPROC")
        self.assertEqual(ps1.parm, "ACME")

        ps1_indd = ps1.get_dd("INDD")
        self.assertIsNotNone(ps1_indd)
        assert ps1_indd is not None
        self.assertEqual(ps1_indd.dsn, "OVR.PROD.INPUT")
        self.assertEqual(ps1_indd.base_dsn, "OVR.PROD.INPUT")

        ps1_out = ps1.get_dd("OUTDD")
        self.assertIsNotNone(ps1_out)
        assert ps1_out is not None
        self.assertEqual(ps1_out.dsn, "&&TEMPWORK")

        ps2 = job.get_step("PS2")
        self.assertIsNotNone(ps2)
        assert ps2 is not None
        self.assertEqual(ps2.name, "STEP10.PS2")
        ps2_out = ps2.get_dd("OUT2")
        self.assertIsNotNone(ps2_out)
        assert ps2_out is not None
        self.assertEqual(ps2_out.dsn, "PROD.FINAL.OUT(0)")
        self.assertEqual(ps2_out.base_dsn, "PROD.FINAL.OUT")
        self.assertEqual(ps2_out.gdg_generation, "0")

    def test_end_to_end_dataset_record_field_lineage_and_sort_utility_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            prod_pgm = self._parse_program(tmp_path, "PRODPGM.cbl", PROD_PROGRAM_SRC)
            cons_pgm = self._parse_program(tmp_path, "CONSPGM.cbl", CONS_PROGRAM_SRC)

            jcl_src = """//DAILY    JOB (900),'E2E LINEAGE',CLASS=A
//STEP01   EXEC PGM=PRODPGM
//OUTDD    DD DSN=BANK.TRANS.GDG(+1),DISP=(NEW,CATLG)
//STEP02   EXEC PGM=SORT
//SORTIN   DD DSN=BANK.TRANS.GDG(0),DISP=SHR
//SORTOUT  DD DSN=BANK.TRANS.SORTED,DISP=(NEW,CATLG)
//SYSIN    DD *
  SORT FIELDS=(1,8,CH,A)
/*
//STEP03   EXEC PGM=CONSPGM
//INDD     DD DSN=BANK.TRANS.SORTED,DISP=SHR
"""
            job = JclParser(jcl_src, filename="DAILY.jcl").parse()
            portfolio = link_portfolio([prod_pgm, cons_pgm], [job])

            self.assertEqual(portfolio.summary.total_datasets, 2)
            self.assertGreater(len(portfolio.utility_bridges), 0)

            gdg_lineage = portfolio.trace_dataset_lineage("BANK.TRANS.GDG(+1)")
            self.assertIsNotNone(gdg_lineage)
            assert gdg_lineage is not None
            self.assertEqual(gdg_lineage.dsn, "BANK.TRANS.GDG")
            self.assertEqual(gdg_lineage.observed_dsns, ["BANK.TRANS.GDG(+1)", "BANK.TRANS.GDG(0)"])
            self.assertEqual(gdg_lineage.producers[0].select_name, "TRANS-OUT")
            self.assertEqual(gdg_lineage.producers[0].fd_name, "TRANS-OUT")
            self.assertTrue(len(gdg_lineage.producers[0].record_field_ids) == 1)

            # Should flow through SORT to CONSPGM's IN-ACCT-ID (exact) and IN-LOC-KEY (partial overlaps)
            exact_edges = [
                e for e in gdg_lineage.field_flows
                if e.producer_field_name == "FD-ACCT-ID" and e.consumer_field_name == "IN-ACCT-ID"
            ]
            self.assertEqual(len(exact_edges), 1)
            acct_edge = exact_edges[0]
            self.assertEqual(acct_edge.match_kind, "EXACT_OFFSET_MATCH")
            self.assertEqual(acct_edge.relative_offset, 0)
            self.assertEqual(acct_edge.byte_length, 8)
            self.assertFalse(acct_edge.length_mismatch)
            self.assertEqual(acct_edge.via_utility_steps, ["DAILY.STEP02(SORT)"])
            self.assertTrue(len(acct_edge.producer_upstream_field_ids) >= 1)
            self.assertTrue(any("WS-WORK-ACCT" in fid for fid in acct_edge.consumer_downstream_field_ids))

            partial_edges = [
                e for e in gdg_lineage.field_flows
                if e.consumer_field_name == "IN-LOC-KEY"
            ]
            prod_overlap_names = {e.producer_field_name for e in partial_edges}
            self.assertEqual(prod_overlap_names, {"FD-BRANCH-CODE", "FD-SEQ-NUM"})
            self.assertTrue(all(e.match_kind == "PARTIAL_OVERLAP_SLICE" for e in partial_edges))
            self.assertTrue(all(e.length_mismatch for e in partial_edges))

            sorted_lineage = portfolio.trace_dataset_lineage("BANK.TRANS.SORTED")
            self.assertIsNotNone(sorted_lineage)
            assert sorted_lineage is not None
            self.assertEqual(len(sorted_lineage.utility_bridges), 1)
            self.assertGreaterEqual(len(sorted_lineage.field_flows), 3)

    def test_inter_program_call_ordinal_bindings_and_length_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            caller = self._parse_program(tmp_path, "CALLPGM.cbl", CALLER_SRC)
            callee = self._parse_program(tmp_path, "SUBPGM.cbl", CALLEE_SRC)

            portfolio = link_portfolio([caller, callee], [])
            outgoing = portfolio.get_program_calls("CALLPGM", direction="outgoing")
            self.assertEqual(len(outgoing), 2)

            static_call = next(c for c in outgoing if not c.is_dynamic)
            self.assertEqual(static_call.callee_program_id, "SUBPGM")
            self.assertTrue(static_call.is_resolved)
            self.assertFalse(static_call.parameter_count_mismatch)
            self.assertEqual(len(static_call.parameter_bindings), 3)

            p0, p1, p2 = static_call.parameter_bindings
            # Ordinal 0: 12 bytes -> 8 bytes truncation risk
            self.assertEqual(p0.ordinal, 0)
            self.assertEqual(p0.caller_field_name, "WS-CUST-ID")
            self.assertEqual(p0.callee_field_name, "LK-CUST-ID")
            self.assertEqual(p0.caller_byte_length, 12)
            self.assertEqual(p0.callee_byte_length, 8)
            self.assertTrue(p0.length_mismatch)
            self.assertTrue(p0.truncation_risk)

            # Ordinal 1: BY CONTENT
            self.assertEqual(p1.mode, "BY_CONTENT")
            self.assertFalse(p1.has_return_flow)

            # Ordinal 2: BY REFERENCE modified by callee ('MOVE "OK" TO LK-STATUS')
            self.assertEqual(p2.mode, "BY_REFERENCE")
            self.assertTrue(p2.callee_modifies_parameter)
            self.assertTrue(p2.has_return_flow)

            dyn_call = next(c for c in outgoing if c.is_dynamic)
            self.assertEqual(dyn_call.callee_program_id, "SUBPGM")
            self.assertTrue(dyn_call.is_resolved)

            incoming = portfolio.get_program_calls("SUBPGM", direction="incoming")
            self.assertEqual(len(incoming), 2)

    def test_copybook_inverted_index_and_jcl_cache_versioning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cpy_dir = tmp_path / "cpy"
            cpy_dir.mkdir(parents=True, exist_ok=True)
            (cpy_dir / "SHARECPY.cpy").write_text(SHARED_COPYBOOK, encoding="utf-8")

            p1 = self._parse_program(tmp_path, "COPYONE.cbl", COPY_PGM_1_SRC, copybook_dirs=[str(cpy_dir)])
            p2 = self._parse_program(tmp_path, "COPYTWO.cbl", COPY_PGM_2_SRC, copybook_dirs=[str(cpy_dir)])

            portfolio = link_portfolio([p1, p2], [])

            by_book = portfolio.get_copybook_usages("SHARECPY")
            self.assertEqual({inst.program_id for inst in by_book}, {"COPYONE", "COPYTWO"})

            # Line 2 of SHARECPY is RECORD-KEY; REPLACING changed local names ONE-RECORD-KEY vs TWO-RECORD-KEY
            by_field = portfolio.get_copybook_usages("SHARECPY:L2")
            self.assertEqual(len(by_field), 2)
            self.assertEqual({inst.field_name for inst in by_field}, {"ONE-RECORD-KEY", "TWO-RECORD-KEY"})

            # Verify JCL cache v2 roundtrip
            jcl_file = tmp_path / "CACHEJOB.jcl"
            jcl_file.write_text(
                "//CACHEJOB JOB (1),'TEST'\n//S1 EXEC PGM=COPYONE\n//IN1 DD DSN=BANK.GDG(-1),DISP=SHR\n",
                encoding="utf-8",
            )
            cm = CacheManager(tmp_path / ".cache")
            parsed1 = parse_jcl(jcl_file, cache_manager=cm)
            v_files = list((tmp_path / ".cache" / "jcl").glob(f"*_v{JCL_SCHEMA_VERSION}.json"))
            self.assertEqual(len(v_files), 1)
            parsed2 = parse_jcl(jcl_file, cache_manager=cm)
            self.assertEqual(parsed1.steps[0].dd_statements[0].base_dsn, "BANK.GDG")
            self.assertEqual(parsed2.steps[0].dd_statements[0].gdg_generation, "-1")


if __name__ == "__main__":
    unittest.main()
