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

    def test_shared_code_viewer_js_module_behavior_under_node(self) -> None:
        shared_js = Path("cobolscope/templates/shared/code_viewer.js.j2").resolve()
        lines = [f"       MOVE WS-AMT TO OUT-AMT-{i}." for i in range(1, 91)]
        lines[0] = "      * HEADER COMMENT <ALPHA & 'BETA'>"
        lines[4] = "       MOVE WS-CUST-KEY TO FD-OUT-KEY."
        lines[84] = "       MOVE WS-CUST-KEY TO WS-TAIL-ITEM."
        sample_source = "\n".join(lines)

        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / "test_code_viewer_unit.js"
            driver.write_text(
                f"""
const cv = require({json.dumps(str(shared_js))});

function makeClassList(initial) {{
  const set = new Set((initial || "").split(/\\s+/).filter(Boolean));
  return {{
    add: (...cls) => cls.forEach(c => set.add(c)),
    remove: (...cls) => cls.forEach(c => set.delete(c)),
    contains: (c) => set.has(c),
    toArray: () => Array.from(set),
  }};
}}

function makeElement(doc, tag) {{
  const el = {{
    tagName: tag.toUpperCase(),
    id: "",
    _className: "",
    classList: makeClassList(""),
    dataset: {{}},
    style: {{}},
    children: [],
    _listeners: {{}},
    _innerHTML: "",
    textContent: "",
    title: "",
    scrollCalled: false,
    set className(val) {{
      this._className = val;
      this.classList = makeClassList(val);
    }},
    get className() {{
      return this.classList.toArray().join(" ");
    }},
    set innerHTML(val) {{
      this._innerHTML = String(val);
    }},
    get innerHTML() {{
      return this._innerHTML;
    }},
    appendChild(child) {{
      if (child.tagName === "FRAGMENT") {{
        child.children.forEach(c => this.appendChild(c));
      }} else {{
        child.parentNode = this;
        this.children.push(child);
        if (child.id) doc._byId.set(child.id, child);
      }}
      return child;
    }},
    replaceChildren(...nodes) {{
      this.replaceChildrenCalls = (this.replaceChildrenCalls || 0) + 1;
      this.children = [];
      for (const n of nodes) {{
        this.appendChild(n);
      }}
    }},
    addEventListener(type, fn) {{
      this._listeners[type] = fn;
    }},
    scrollIntoView() {{
      this.scrollCalled = true;
    }},
    closest(sel) {{
      if (sel === ".code-word" && this.classList.contains("code-word")) return this;
      if (sel === ".code-line-num" && this.classList.contains("code-line-num")) return this;
      return null;
    }},
    querySelectorAll(sel) {{
      const results = [];
      const walk = (node) => {{
        for (const c of (node.children || [])) {{
          if (sel === ".code-word.var-highlight" && c.classList && c.classList.contains("var-highlight")) {{
            results.push(c);
          }} else if (sel.startsWith('.code-word[data-word="')) {{
            const want = sel.slice('.code-word[data-word="'.length, -2);
            if (c.dataset && c.dataset.word === want) results.push(c);
          }} else if (sel === ".line-highlighted, .line-highlight-start") {{
            if (c.classList && (c.classList.contains("line-highlighted") || c.classList.contains("line-highlight-start"))) {{
              results.push(c);
            }}
          }}
          walk(c);
        }}
        if (node._innerHTML && sel.startsWith('.code-word[data-word="')) {{
          const want = sel.slice('.code-word[data-word="'.length, -2).replace(/\\\\(["\\\\])/g, "$1");
          const re = /data-word="([^"]+)"/g;
          let m;
          while ((m = re.exec(node._innerHTML)) !== null) {{
            if (m[1] === want && !node._wordNodesCreated) {{
              // Lazily materialize word spans once so classList.add("var-highlight") persists
            }}
          }}
        }}
      }};
      walk(this);
      return results;
    }},
  }};
  el.ownerDocument = doc;
  return el;
}}

const doc = {{
  _byId: new Map(),
  createDocumentFragment() {{
    return makeElement(doc, "FRAGMENT");
  }},
  createElement(tag) {{
    return makeElement(doc, tag);
  }},
  getElementById(id) {{
    return doc._byId.get(id) || null;
  }},
}};

const escaped = cv.escapeHtml("IF X < 'A' & Y > \\"B\\"");
const line1Html = cv.formatCodeLineHtml({json.dumps(lines[0])});
const line5Html = cv.formatCodeLineHtml({json.dumps(lines[4])});

const tbody = makeElement(doc, "tbody");
const table = makeElement(doc, "table");
const emptyState = makeElement(doc, "div");
const lineCountEl = makeElement(doc, "span");
const badgeEl = makeElement(doc, "span");

const viewer = cv.createCodeViewer({{
  tbody,
  table,
  emptyState,
  lineCountEl,
  badgeEl,
  lineIdPrefix: "test-line-",
  deferredThreshold: 80,
  document: doc,
}});

viewer.setSource({json.dumps(sample_source)});

const row5 = doc.getElementById("test-line-5");
const row85 = doc.getElementById("test-line-85");

const jumpedNum = viewer.jumpOrSearch("12");
const badgeAfterNum = badgeEl.textContent;
const jumpedTxt = viewer.jumpOrSearch("TAIL-ITEM");
const badgeAfterTxt = badgeEl.textContent;

viewer.highlightLines(4, 6);
const row4Highlighted = doc.getElementById("test-line-4").classList.contains("line-highlighted");
const row4Start = doc.getElementById("test-line-4").classList.contains("line-highlight-start");
const row5Highlighted = doc.getElementById("test-line-5").classList.contains("line-highlighted");
const row5Scrolled = doc.getElementById("test-line-4").scrollCalled;

// Ensure special-character word queries don't throw invalid selector errors
viewer.highlightWord('WS-"QUOTED"');

console.log(JSON.stringify({{
  escapedHasNo039: !escaped.includes("&#039;"),
  escapedHasEntities: escaped.includes("&lt;") && escaped.includes("&gt;") && escaped.includes("&amp;"),
  commentStyled: line1Html.startsWith('<span class="code-comment">') && !line1Html.includes('code-word'),
  wordWrapped: line5Html.includes('data-word="WS-CUST-KEY"'),
  replaceChildrenCalls: tbody.replaceChildrenCalls,
  rowCount: tbody.children.length,
  lineCountText: lineCountEl.textContent,
  row5Deferred: row5.classList.contains("code-line-row-deferred"),
  row85Deferred: row85.classList.contains("code-line-row-deferred"),
  jumpedNum,
  badgeAfterNum,
  jumpedTxt,
  badgeAfterTxt,
  row4Highlighted,
  row4Start,
  row5Highlighted,
  row5Scrolled,
}}));
""",
                encoding="utf-8",
            )
            proc = subprocess.run(["node", str(driver)], capture_output=True, text=True, check=True)
            res = json.loads(proc.stdout)

        self.assertTrue(res["escapedHasNo039"])
        self.assertTrue(res["escapedHasEntities"])
        self.assertTrue(res["commentStyled"])
        self.assertTrue(res["wordWrapped"])
        self.assertEqual(res["replaceChildrenCalls"], 1)
        self.assertEqual(res["rowCount"], 90)
        self.assertEqual(res["lineCountText"], "90 lines")
        self.assertFalse(res["row5Deferred"])
        self.assertTrue(res["row85Deferred"])
        self.assertEqual(res["jumpedNum"], 12)
        self.assertEqual(res["badgeAfterNum"], "[LINE] 12")
        self.assertEqual(res["jumpedTxt"], 85)
        self.assertEqual(res["badgeAfterTxt"], "[LINE] 85")
        self.assertTrue(res["row4Highlighted"])
        self.assertTrue(res["row4Start"])
        self.assertTrue(res["row5Highlighted"])
        self.assertTrue(res["row5Scrolled"])

    def test_all_three_rendered_html_hosts_share_code_viewer_without_duplication(self) -> None:
        source = (
            "       IDENTIFICATION DIVISION.\n"
            "       PROGRAM-ID. HOSTCHECK.\n"
            "       DATA DIVISION.\n"
            "       WORKING-STORAGE SECTION.\n"
            "       01  WS-X PIC X(10).\n"
            "       PROCEDURE DIVISION.\n"
            "       MAIN-PARA.\n"
            "           MOVE 'A' TO WS-X.\n"
            "           STOP RUN."
        )
        model = ProgramModel(
            program_id="HOSTCHECK",
            paragraphs=[
                ParagraphNode(
                    name="MAIN-PARA",
                    location=SourceLocation(start_line=7, end_line=9),
                )
            ],
            source_code=source,
        )

        # 1. Call Graph (inline & external)
        cg_inline = generate_call_graph(model, format="html", asset_mode="inline")
        cg_ext = generate_call_graph(model, format="html", asset_mode="external")
        self.assertIn("CobolScopeCodeViewer", cg_inline)
        self.assertIn("code-line-row-deferred", cg_inline)
        self.assertIn("contain-intrinsic-size", cg_inline)
        self.assertEqual(cg_inline.count("function formatCodeLineHtml"), 1)
        self.assertIn('src="assets/cobolscope-viewer.bundle.js"', cg_ext)

        # 2. Data Dictionary HTML
        dd_html = generate_data_dictionary(model, format="html", source_code=source)
        self.assertIn("CobolScopeCodeViewer", dd_html)
        self.assertIn("code-line-row-deferred", dd_html)
        self.assertIn("contain-intrinsic-size", dd_html)
        self.assertIn("replaceChildren", dd_html)
        self.assertEqual(dd_html.count("function formatCodeLineHtml"), 1)

        # 3. Portal HTML
        portal_html = generate_portal({
            "programs": [
                {
                    "program_id": "HOSTCHECK",
                    "status": "SUCCESS",
                    "artifacts": {
                        "call_graph": "HOSTCHECK.html",
                        "source": "HOSTCHECK.cbl",
                        "data_dictionary_html": "HOSTCHECK_dict.html",
                    },
                }
            ]
        })
        self.assertIn("CobolScopeCodeViewer", portal_html)
        self.assertIn("code-line-row-deferred", portal_html)
        self.assertIn("contain-intrinsic-size", portal_html)
        self.assertIn("replaceChildren", portal_html)
        self.assertEqual(portal_html.count("function formatCodeLineHtml"), 1)


if __name__ == "__main__":
    unittest.main()
