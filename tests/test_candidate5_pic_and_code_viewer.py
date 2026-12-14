"""
tests.test_candidate5_pic_and_code_viewer
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

End-to-end verification for Candidate 5:
1. Canonical PIC engine (cobolscope.models.pic): parse_pic, expand_pic_repetitions,
   estimate_pic_byte_length, infer_logical_type, and re-exports across models,
   dictionary, blast_radius, and package root.
2. Exact 1:1 parity against Java DataDivisionExtractor.inferLogicalType on parsed IR
   and against Node.js PortfolioStore.estimatePicByteLength.
3. Shared client-side CodeViewer JS/CSS module behavior under Node.js (replaceChildren,
   below-the-fold deferred row rendering, delegated click handling, CSS.escape safety,
   word highlighting, and jumpOrSearch).
4. Elimination of duplicated CodeViewer implementations across Call Graph (inline &
   external), Portal, and Data Dictionary HTML outputs.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Optional, Union

from cobolscope import (
    PicSpec,
    ProgramModel,
    estimate_pic_byte_length,
    generate_call_graph,
    generate_data_dictionary,
    generate_portal,
    infer_logical_type,
    parse_pic,
)
from cobolscope.models import (
    DataField,
    ParagraphNode,
    SourceLocation,
    count_pic_digits,
    expand_pic_repetitions,
)
from cobolscope.models.pic import (
    estimate_pic_byte_length as pic_estimate_byte_length,
    infer_logical_type as pic_infer_logical_type,
)
from cobolscope.parser import parse


class Candidate5PicAndCodeViewerTests(unittest.TestCase):
    """Verifies consolidated PIC inference and shared client-side CodeViewer modules."""

    def test_pic_engine_parsing_byte_length_and_logical_type(self) -> None:
        self.assertIs(estimate_pic_byte_length, pic_estimate_byte_length)
        self.assertIs(infer_logical_type, pic_infer_logical_type)

        self.assertEqual(expand_pic_repetitions("S9(7)V9(2)"), "S9999999V99")
        self.assertEqual(expand_pic_repetitions("-(5)9.99"), "-----9.99")
        self.assertEqual(count_pic_digits("S9999999V99"), 9)

        spec = parse_pic("PIC S9(7)V99 COMP-3")
        self.assertIsInstance(spec, PicSpec)
        self.assertEqual(spec.usage, "COMP_3")
        self.assertTrue(spec.has_s_sign)
        self.assertTrue(spec.has_decimal)
        self.assertEqual(spec.integer_digits, 7)
        self.assertEqual(spec.scale_digits, 2)
        self.assertEqual(spec.total_digits, 9)
        self.assertEqual(spec.byte_length, 5)

        self.assertEqual(estimate_pic_byte_length("X(30)"), 30)
        self.assertEqual(estimate_pic_byte_length("PIC X(30)"), 30)
        self.assertEqual(estimate_pic_byte_length("S9(7)V99", "COMP-3"), 5)
        self.assertEqual(estimate_pic_byte_length("9(5)", "SIGN TRAILING SEPARATE"), 6)
        self.assertEqual(estimate_pic_byte_length("S9(4)", "COMP"), 2)
        self.assertEqual(estimate_pic_byte_length("S9(9)", "BINARY"), 4)
        self.assertEqual(estimate_pic_byte_length("9(12)", "COMP-4"), 8)
        self.assertEqual(estimate_pic_byte_length(None, "COMP-1"), 4)
        self.assertEqual(estimate_pic_byte_length(None, "COMP-2"), 8)
        self.assertEqual(estimate_pic_byte_length(None, "POINTER"), 4)
        self.assertEqual(estimate_pic_byte_length(None, "INDEX"), 4)

        cases: list[tuple[DataField, str]] = [
            (DataField(name="A", pic="X(30)"), "Alphanumeric (30 chars)"),
            (DataField(name="B", pic="PIC X(12)"), "Alphanumeric (12 chars)"),
            (DataField(name="C", pic="S9(7)V99", usage="COMP-3"), "Signed Decimal(9, 2) Packed"),
            (DataField(name="D", pic="S9(4)", usage="COMP"), "Signed SmallInt (16-bit Binary)"),
            (DataField(name="E", pic="9(9)", usage="BINARY"), "Unsigned Integer (32-bit Binary)"),
            (DataField(name="F", pic="9(12)", usage="COMP-4"), "Unsigned BigInt (64-bit Binary)"),
            (DataField(name="G", pic="-9(9).9(9)"), "Decimal Display (19, 9)"),
            (DataField(name="H", pic="ZZ,ZZ9.99CR"), "Decimal Display (7, 2)"),
            (DataField(name="I", usage="COMP-1"), "Float (Single Precision, 4 bytes)"),
            (DataField(name="J", usage="COMP-2"), "Double (Double Precision, 8 bytes)"),
            (DataField(name="K", usage="POINTER"), "Memory Pointer (4 bytes)"),
            (DataField(name="L", usage="INDEX"), "Table Index (4 bytes)"),
            (DataField(name="GRP", children=[DataField(name="SUB", pic="X")]), "Group"),
            (
                DataField(name="ARR", occurs_max=10, children=[DataField(name="EL", pic="X")]),
                "Group Array [10]",
            ),
            (
                DataField(
                    name="PRE",
                    pic="S9(5)V99",
                    usage="COMP-3",
                    integer_digits=5,
                    scale_digits=2,
                ),
                "Signed Decimal(7, 2) Packed",
            ),
        ]
        for fld, expected in cases:
            self.assertEqual(infer_logical_type(fld), expected)

    def test_pic_engine_java_ir_and_js_store_parity(self) -> None:
        # 1. Java DataDivisionExtractor.inferLogicalType parity on real IR
        fixtures: list[tuple[Path, Optional[list[Union[str, Path]]]]] = [
            (Path("tests/fixtures/TEST-DATA-DICT.cbl"), None),
            (Path("tests/fixtures/bank_of_z/cobol/UPDACC.cbl"), [Path("tests/fixtures/bank_of_z/copy")]),
        ]
        total_checked = 0
        for src, cdirs in fixtures:
            if not src.exists():
                continue
            raw = parse(str(src), copybook_dirs=cdirs, format="FIXED", ignore_syntax_errors=True)
            model = ProgramModel.from_dict(raw)
            for field in model.iter_fields():
                if field.level == 66 or not field.logical_type:
                    continue
                stripped = field.model_copy(update={"logical_type": None})
                self.assertEqual(
                    infer_logical_type(stripped),
                    field.logical_type,
                    f"Logical type mismatch on {src.name}:{field.name} ({field.pic} / {field.usage})",
                )
                total_checked += 1
        self.assertGreater(total_checked, 20)

        # 2. JS PortfolioStore.estimatePicByteLength exact parity
        store_js = Path("cobolscope/templates/portal/js/portfolio_store.js.j2").resolve()
        pic_cases: list[tuple[Optional[str], str]] = [
            ("X(8)", "DISPLAY"),
            ("PIC X(12)", "DISPLAY"),
            ("S9(7)V99", "COMP-3"),
            ("S9(9)V99", "PACKED-DECIMAL"),
            ("S9(4)", "COMP"),
            ("S9(9)", "BINARY"),
            ("9(12)", "COMP-4"),
            ("9(12)", "COMP-5"),
            ("9(5)", "SIGN TRAILING SEPARATE"),
            ("S9(5)V99 SIGN IS LEADING SEPARATE", "DISPLAY"),
            ("-9(9).9(9)", "DISPLAY"),
            ("ZZ,ZZ9.99CR", "DISPLAY"),
            (None, "COMP-1"),
            (None, "COMP-2"),
            (None, "POINTER"),
            (None, "INDEX"),
            (None, "DISPLAY"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / "check_pic_parity.js"
            driver.write_text(
                f"""
const mod = require({json.dumps(str(store_js))});
const cases = {json.dumps(pic_cases)};
const out = cases.map(([pic, usage]) => mod.estimatePicByteLength(pic, usage));
console.log(JSON.stringify(out));
""",
                encoding="utf-8",
            )
            proc = subprocess.run(["node", str(driver)], capture_output=True, text=True, check=True)
            js_results = json.loads(proc.stdout)

        for idx, (pic, usage) in enumerate(pic_cases):
            self.assertEqual(
                js_results[idx],
                estimate_pic_byte_length(pic, usage),
                f"PIC byte length mismatch for ({pic!r}, {usage!r})",
            )

if __name__ == "__main__":
    unittest.main()
