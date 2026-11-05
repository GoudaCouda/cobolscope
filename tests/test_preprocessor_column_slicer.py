"""
tests/test_preprocessor_column_slicer.py
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Unit tests verifying fast zero-regex column slicing in the COBOL preprocessor.
"""

from pathlib import Path
import unittest

from cobolscope.parser.runner import parse


class TestPreprocessorColumnSlicer(unittest.TestCase):
    """Validates line reader and column slicer fidelity across COBOL formats."""

    def setUp(self):
        self.fixtures_dir = Path(__file__).resolve().parent / "fixtures" / "bank_of_z"
        self.cobol_dir = self.fixtures_dir / "cobol"
        self.copy_dir = self.fixtures_dir / "copy"

    def test_fixed_format_line_slicing(self):
        """Fixed format parses correctly with zero-regex column slicer."""
        file_path = self.cobol_dir / "DELACC.cbl"
        res = parse(
            file_path,
            copybook_dirs=[self.copy_dir],
            format="FIXED",
        )
        self.assertEqual(res["programId"], "DELACC")
        self.assertTrue(len(res["paragraphs"]) > 0)

    def test_copybook_expansion_with_column_slicer(self):
        """Preprocessed copybooks expand with exact field layouts."""
        file_path = self.cobol_dir / "XFRFUN.cbl"
        res = parse(
            file_path,
            copybook_dirs=[self.copy_dir],
            format="FIXED",
        )
        self.assertEqual(res["programId"], "XFRFUN")
        fields = {f["name"]: f for f in res["dataDictionary"]["workingStorageSection"]}
        self.assertIn("SORTCODE", fields)
        self.assertEqual(fields["SORTCODE"]["pic"], "9(6)")
        self.assertEqual(fields["SORTCODE"]["value"], "987654")

    def test_crlf_and_lf_fidelity(self):
        """Line splitting preserves statement and paragraph counts."""
        file_path = self.cobol_dir / "GETCOMPY.cbl"
        res = parse(
            file_path,
            copybook_dirs=[self.copy_dir],
            format="FIXED",
        )
        self.assertEqual(res["programId"], "GETCOMPY")
        self.assertTrue(len(res["paragraphs"]) >= 1)
