"""
tests/test_dialect_and_error_diagnostics.py
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Tests verifying:
1. Dialect archaic syntax normalization (e.g. 'DATA RECORDS IS' and 'DATA RECORD ARE')
   allows programs like TU0534P0 to parse successfully without requiring --ignore-errors.
2. Error diagnostics reporting provides descriptive line/column details and never returns 'err null'.
"""

from pathlib import Path
import tempfile
import unittest

from cobolscope.parser.runner import parse
from cobolscope.pipeline.engine import AnalysisPipeline
from cobolscope.pipeline.models import PipelineConfig


class TestDialectAndErrorDiagnostics(unittest.TestCase):
    """Validates dialect normalization and non-null error diagnostics."""

    def test_data_records_is_normalization(self):
        """Validates that 'DATA RECORDS IS' and 'DATA RECORD ARE' parse cleanly."""
        cobol_code = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. RECNORM.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT TEST-FILE ASSIGN TO 'TEST.DAT'.
           SELECT OUT-FILE ASSIGN TO 'OUT.DAT'.
       DATA DIVISION.
       FILE SECTION.
       FD  TEST-FILE
           RECORD CONTAINS 80 CHARACTERS
           LABEL RECORDS ARE STANDARD
           DATA RECORDS IS TEST-REC.
       01  TEST-REC                      PIC X(80).
       FD  OUT-FILE
           RECORD CONTAINS 80 CHARACTERS
           LABEL RECORDS ARE STANDARD
           DATA RECORD ARE OUT-REC.
       01  OUT-REC                       PIC X(80).
       WORKING-STORAGE SECTION.
       01  WS-FLAG                       PIC X VALUE 'Y'.
       PROCEDURE DIVISION.
       0000-MAIN.
           OPEN INPUT TEST-FILE
           CLOSE TEST-FILE
           STOP RUN.
"""
        with tempfile.NamedTemporaryFile(suffix=".cbl", delete=False, mode="w", encoding="utf-8") as f:
            f.write(cobol_code)
            tmp_path = Path(f.name)

        try:
            res = parse(tmp_path, format="VARIABLE")
            self.assertEqual(res.get("programId"), "RECNORM")
            self.assertGreaterEqual(len(res.get("paragraphs", [])), 1)
            fd_list = res.get("dataDictionary", {}).get("fileSection", [])
            self.assertEqual(len(fd_list), 2)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_tu0534p0_private_fixture_if_available(self):
        """Validates TU0534P0 parses cleanly without returning err null."""
        target = Path("C:/Users/austi/cobol-private-tests/fixtures/cobol_lst/TU0534P0.cbl")
        if not target.exists():
            self.skipTest(f"Corpus file not found at {target}")

        res = parse(target, format="FIXED")
        self.assertEqual(res.get("programId"), "TU0534P0")
        self.assertEqual(len(res.get("paragraphs", [])), 32)

    def test_syntax_error_diagnostics_not_null(self):
        """Validates that syntax errors report detailed line/column/token info and not 'null'."""
        bad_cobol = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. BADSYNTAX.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 INVALID SYNTAX HERE !!!
       PROCEDURE DIVISION.
           STOP RUN.
"""
        with tempfile.NamedTemporaryFile(suffix=".cbl", delete=False, mode="w", encoding="utf-8") as f:
            f.write(bad_cobol)
            tmp_path = Path(f.name)

        try:
            with self.assertRaises(RuntimeError) as ctx:
                parse(tmp_path, format="VARIABLE")
            err_msg = str(ctx.exception)
            self.assertNotIn("Extraction failed: null", err_msg)
            self.assertNotIn("ERROR: Extraction failed: null", err_msg)
            self.assertIn("line 5", err_msg)
            self.assertIn("INVALID", err_msg)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_pipeline_engine_error_sanitization(self):
        """Validates that PipelineEngine manifest sanitizes null errors into descriptive strings."""
        bad_cobol = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. BADENG.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 INVALID SYNTAX HERE !!!
       PROCEDURE DIVISION.
           STOP RUN.
"""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            src_dir = td_path / "src"
            src_dir.mkdir()
            cbl_file = src_dir / "BADENG.cbl"
            cbl_file.write_text(bad_cobol, encoding="utf-8")
            out_dir = td_path / "out"
            out_dir.mkdir()

            config = PipelineConfig(
                format="VARIABLE",
                generate_portal=True,
            )
            engine = AnalysisPipeline(config)
            result = engine.run(src_dir, output_dir=out_dir)

            self.assertIn("BADENG", result.programs)
            prog_res = result.programs["BADENG"]
            self.assertEqual(prog_res.status, "FAILED")
            self.assertIsNotNone(prog_res.error)
            err_text = prog_res.error or ""
            self.assertNotEqual(err_text.strip().lower(), "null")
            self.assertNotIn("Extraction failed: null", err_text)

            # Check manifest programs entry
            self.assertIsNotNone(result.manifest)
            manifest = result.manifest or {}
            manifest_progs = manifest.get("programs", [])
            self.assertEqual(len(manifest_progs), 1)
            entry = manifest_progs[0]
            self.assertEqual(entry["status"], "FAILED")
            self.assertNotEqual(entry.get("error"), "null")
            self.assertIsNotNone(entry.get("error"))
            self.assertTrue(len(str(entry.get("error"))) > 5)


if __name__ == "__main__":
    unittest.main()
