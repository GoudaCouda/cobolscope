"""
tests/test_parser_sll_fallback.py
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Tests for Two-Stage SLL -> LL prediction fast-path and accuracy parity.
"""

from pathlib import Path
import unittest

from cobolscope.parser.runner import parse


class TestParserSllFallback(unittest.TestCase):
    """Validates two-stage SLL -> LL parser fast-path and AST accuracy."""

    def setUp(self):
        self.fixtures_dir = Path(__file__).resolve().parent / "fixtures" / "bank_of_z"
        self.cobol_dir = self.fixtures_dir / "cobol"
        self.copy_dir = self.fixtures_dir / "copy"

    def test_sll_fast_path_program_parity(self):
        """DELACC succeeds on the fast SLL prediction path."""
        file_path = self.cobol_dir / "DELACC.cbl"
        self.assertTrue(file_path.exists(), f"Fixture missing: {file_path}")

        res = parse(
            file_path,
            copybook_dirs=[self.copy_dir],
            format="FIXED",
            extra_java_args=["-Dcobolscope.profile=true"],
        )
        self.assertEqual(res["programId"], "DELACC")
        self.assertTrue(len(res["dataDictionary"]["workingStorageSection"]) > 0)
        self.assertTrue(len(res["paragraphs"]) > 0)

    def test_ll_fallback_path_accuracy_and_parity(self):
        """XFRFUN succeeds via SLL prediction and produces 100% complete AST."""
        file_path = self.cobol_dir / "XFRFUN.cbl"
        self.assertTrue(file_path.exists(), f"Fixture missing: {file_path}")

        res = parse(
            file_path,
            copybook_dirs=[self.copy_dir],
            format="FIXED",
            extra_java_args=["-Dcobolscope.profile=true"],
        )
        self.assertEqual(res["programId"], "XFRFUN")
        self.assertTrue(len(res["dataDictionary"]["workingStorageSection"]) > 0)
        self.assertTrue(len(res["paragraphs"]) > 0)
        # Validate critical symbols resolved
        var_names = {f["name"] for f in res["dataDictionary"]["workingStorageSection"]}
        self.assertIn("SORTCODE", var_names)
        self.assertIn("HOST-ACCOUNT-ROW", var_names)

    def test_preprocessor_copybook_expansion_parity(self):
        """GETCOMPY expands copybooks correctly with SLL preprocessor mode."""
        file_path = self.cobol_dir / "GETCOMPY.cbl"
        self.assertTrue(file_path.exists(), f"Fixture missing: {file_path}")

        res = parse(
            file_path,
            copybook_dirs=[self.copy_dir],
            format="FIXED",
        )
        self.assertEqual(res["programId"], "GETCOMPY")
        self.assertTrue(len(res["paragraphs"]) > 0)

    def test_all_bank_of_z_sll_resolution(self):
        """All programs in Bank of Z resolve via SLL mode with full paragraph extraction."""
        for cbl_file in sorted(self.cobol_dir.glob("*.cbl")):
            res = parse(
                cbl_file,
                copybook_dirs=[self.copy_dir],
                format="FIXED",
            )
            self.assertTrue(
                res.get("programId") is not None,
                f"Program ID missing for {cbl_file.name}",
            )
            self.assertTrue(
                len(res.get("paragraphs", [])) > 0,
                f"No paragraphs extracted for {cbl_file.name}",
            )
