"""
tests.test_candidate4_blast_radius_and_store
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

End-to-end verification for Candidate 4:
- estimate_pic_byte_length across DISPLAY, COMP-3, COMP/BINARY, COMP-1/2, SIGN SEPARATE
- 6-channel transitive analyze_blast_radius (DATAFLOW, MEMORY_ALIAS, CALL_PARAM, COPYBOOK,
  DATASET_FIELD through SORT, DATASTORE_FIELD for DB2 & Adabas)
- SIBLING_OFFSET_SHIFT terminal isolation & direction filtering (forward/backward/both)
- Real IBM Bank of Z DB2 blast radius (UPDACC -> DB2:ACCOUNT.ACCOUNT_TYPE -> INQACC/CREACC)
- Pipeline zero-CORS portfolio_graph.js / portfolio_graph.json export & Node.js PortfolioStore parity
- Pluggable adapter seam test (custom backend adapter inside createPortfolioStore)
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from cobolscope import (
    PortfolioGraph,
    ProgramModel,
    analyze_blast_radius,
    build_portfolio_graph,
    estimate_pic_byte_length,
)
from cobolscope.parser import parse
from cobolscope.parser.jcl_parser import JclParser
from cobolscope.pipeline import run_batch_directory
from cobolscope.portfolio import link_portfolio


CUST_KEY_CPY = """\
           05 :PFX:-CUST-KEY         PIC X(8).
"""

PGM1_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PGMONE.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT STAGE-OUT ASSIGN TO UT-S-OUTDD.
       DATA DIVISION.
       FILE SECTION.
       FD  STAGE-OUT.
       01  FD-STAGE-REC.
           05 FD-OUT-KEY             PIC X(8).
       WORKING-STORAGE SECTION.
       01  WS-NO-LEAK                PIC X(4).
       01  WS-CUST-GROUP.
       COPY CUSTID REPLACING ==:PFX:== BY ==WS==.
           05 WS-SIBLING             PIC X(4).
       01  WS-KEY-ALIAS REDEFINES WS-CUST-GROUP.
           05 WS-ALIAS-KEY           PIC X(8).
           05 WS-ALIAS-TAIL          PIC X(4).
       01  WS-STATUS-FLAG            PIC X(8) VALUE 'ACTIVE  '.
           88 IS-ACTIVE              VALUE 'ACTIVE  '.
       01  ADABAS-CB.
           05 CB-CMD                 PIC X(2) VALUE 'N1'.
           05 CB-FNR                 PIC 9(2) VALUE 21.
           05 CB-RSP                 PIC 9(2) VALUE 0.
       01  WS-FB                     PIC X(15) VALUE 'AA,8,A.'.
       01  WS-RB.
           05 RB-CUST-KEY            PIC X(8).
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN OUTPUT STAGE-OUT.
           MOVE WS-CUST-KEY TO FD-OUT-KEY.
           MOVE WS-CUST-KEY TO WS-STATUS-FLAG.
           MOVE WS-CUST-KEY TO RB-CUST-KEY.
           MOVE WS-SIBLING TO WS-NO-LEAK.
           WRITE FD-STAGE-REC.
           CALL 'PGMTWO' USING WS-CUST-KEY.
           CALL 'ADABAS' USING ADABAS-CB, WS-FB, WS-RB.
           CLOSE STAGE-OUT.
           STOP RUN.
"""

PGM2_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PGMTWO.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-P2-LOCAL               PIC X(8).
       LINKAGE SECTION.
       01  LK-CUST-KEY               PIC X(8).
       PROCEDURE DIVISION USING LK-CUST-KEY.
       CALLEE-PARA.
           MOVE LK-CUST-KEY TO WS-P2-LOCAL.
           GOBACK.
"""

PGM3_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PGMTHREE.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT SORT-IN-FILE ASSIGN TO INDD.
       DATA DIVISION.
       FILE SECTION.
       FD  SORT-IN-FILE.
       01  FD-IN-REC.
           05 FD-IN-KEY              PIC X(8).
       WORKING-STORAGE SECTION.
       01  WS-P3-GRP.
       COPY CUSTID REPLACING ==:PFX:== BY ==P3==.
       01  WS-P3-FINAL               PIC X(8).
       01  ADABAS-CB.
           05 CB-CMD                 PIC X(2) VALUE 'L1'.
           05 CB-FNR                 PIC 9(2) VALUE 21.
           05 CB-RSP                 PIC 9(2) VALUE 0.
       01  WS-FB                     PIC X(15) VALUE 'AA,8,A.'.
       01  WS-RB.
           05 RB-RD-KEY              PIC X(8).
       PROCEDURE DIVISION.
       READ-PARA.
           OPEN INPUT SORT-IN-FILE.
           READ SORT-IN-FILE.
           MOVE FD-IN-KEY TO WS-P3-FINAL.
           CALL 'ADABAS' USING ADABAS-CB, WS-FB, WS-RB.
           CLOSE SORT-IN-FILE.
           STOP RUN.
"""

BATCH_JCL = """\
//CYCLEJOB JOB (100),'BLAST CYCLE',CLASS=A
//STEP01   EXEC PGM=PGMONE
//OUTDD    DD DSN=PROD.CUST.STAGE(+1),DISP=(NEW,CATLG)
//STEP02   EXEC PGM=SORT
//SORTIN   DD DSN=PROD.CUST.STAGE(+1),DISP=SHR
//SORTOUT  DD DSN=PROD.CUST.SORTED,DISP=(NEW,CATLG)
//SYSIN    DD *
  SORT FIELDS=(1,8,CH,A)
/*
//STEP03   EXEC PGM=PGMTHREE
//INDD     DD DSN=PROD.CUST.SORTED,DISP=SHR
"""


class Candidate4BlastRadiusAndStoreTests(unittest.TestCase):
    def _parse(
        self,
        tmp_path: Path,
        filename: str,
        source: str,
        copybook_dirs: list[str | Path] | None = None,
    ) -> ProgramModel:
        src = tmp_path / filename
        src.write_text(source, encoding="utf-8")
        raw = parse(
            str(src),
            copybook_dirs=copybook_dirs,
            format="FIXED",
            ignore_syntax_errors=False,
        )
        return ProgramModel.from_dict(raw)

    def test_estimate_pic_byte_length(self) -> None:
        self.assertEqual(estimate_pic_byte_length("X(8)"), 8)
        self.assertEqual(estimate_pic_byte_length("PIC X(12)"), 12)
        self.assertEqual(estimate_pic_byte_length("S9(7)V99", "COMP-3"), 5)
        self.assertEqual(estimate_pic_byte_length("S9(9)V99", "COMP-3"), 6)
        self.assertEqual(estimate_pic_byte_length("S9(4)", "COMP"), 2)
        self.assertEqual(estimate_pic_byte_length("S9(9)", "BINARY"), 4)
        self.assertEqual(estimate_pic_byte_length("9(12)", "COMP-4"), 8)
        self.assertEqual(estimate_pic_byte_length("9(5)", "SIGN TRAILING SEPARATE"), 6)
        self.assertEqual(estimate_pic_byte_length(None, "COMP-1"), 4)
        self.assertEqual(estimate_pic_byte_length(None, "COMP-2"), 8)
        self.assertEqual(estimate_pic_byte_length(None, "POINTER"), 4)

    def test_six_channel_transitive_blast_radius_and_directions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cpy_dir = tmp_path / "cpy"
            cpy_dir.mkdir(parents=True, exist_ok=True)
            (cpy_dir / "CUSTID.cpy").write_text(CUST_KEY_CPY, encoding="utf-8")

            p1 = self._parse(tmp_path, "PGMONE.cbl", PGM1_SRC, [str(cpy_dir)])
            p2 = self._parse(tmp_path, "PGMTWO.cbl", PGM2_SRC)
            p3 = self._parse(tmp_path, "PGMTHREE.cbl", PGM3_SRC, [str(cpy_dir)])
            job = JclParser(BATCH_JCL, filename="CYCLEJOB.jcl").parse()

            portfolio = link_portfolio([p1, p2, p3], [job])
            graph = build_portfolio_graph(portfolio)
            report = analyze_blast_radius(graph, "PGMONE:WS-CUST-KEY", new_pic="X(12)")

            self.assertEqual(report.current_byte_length, 8)
            self.assertEqual(report.proposed_byte_length, 12)
            self.assertEqual(report.delta_bytes, 4)

            by_field = {(i.program_id, i.field_name): i for i in report.impacts}

            # All 3 programs reached across the 6 channels
            self.assertEqual(set(report.affected_programs), {"PGMONE", "PGMTWO", "PGMTHREE"})
            self.assertIn("CYCLEJOB", report.affected_jobs)
            self.assertIn("CUSTID", report.affected_copybooks)
            self.assertIn("PROD.CUST.STAGE", report.affected_datasets)
            self.assertIn("ADABAS:FNR:21", report.affected_datastores)

            # Physical overlays + terminal sibling isolation (WS-NO-LEAK via MOVE WS-SIBLING must NOT be polluted)
            self.assertEqual(by_field[("PGMONE", "WS-ALIAS-KEY")].risk_kind, "OVERLAY_CORRUPTION")
            self.assertEqual(by_field[("PGMONE", "WS-SIBLING")].risk_kind, "OVERLAY_CORRUPTION")
            self.assertNotIn(("PGMONE", "WS-NO-LEAK"), by_field)

            # CALL param -> PGMTWO LINKAGE + downstream local variable are truncation risks (8B < 12B)
            self.assertEqual(by_field[("PGMTWO", "LK-CUST-KEY")].risk_kind, "TRUNCATION_RISK")
            self.assertEqual(by_field[("PGMTWO", "WS-P2-LOCAL")].risk_kind, "TRUNCATION_RISK")

            # Shared copybook in PGMTHREE + SORT-bridged dataset consumer
            self.assertIn(("PGMTHREE", "P3-CUST-KEY"), by_field)
            self.assertIn(("PGMTHREE", "FD-IN-KEY"), by_field)
            self.assertIn(("PGMTHREE", "RB-RD-KEY"), by_field)

            # Checklist generation
            md = report.to_markdown_checklist()
            self.assertIn("PGMONE:WS-CUST-KEY", md)
            self.assertIn("TRUNCATION_RISK", md)
            self.assertIn("ADABAS:FNR:21", md)

            # Backward trace from PGMTWO:WS-P2-LOCAL traces back through CALL to PGMONE:WS-CUST-KEY
            back = analyze_blast_radius(portfolio, "PGMTWO:WS-P2-LOCAL", new_pic="X(12)", direction="backward")
            back_fields = {(i.program_id, i.field_name) for i in back.impacts}
            self.assertIn(("PGMTWO", "LK-CUST-KEY"), back_fields)
            self.assertIn(("PGMONE", "WS-CUST-KEY"), back_fields)

            # Seeding by invariant copybook_field_id hits both PGMONE and PGMTHREE roots directly
            cb_report = analyze_blast_radius(portfolio, "CUSTID:L1", new_pic="X(12)")
            self.assertEqual(len(cb_report.seed_node_keys), 2)

    def test_real_bank_of_z_db2_blast_radius(self) -> None:
        fixture_dir = Path("tests/fixtures/bank_of_z/cobol")
        copy_dir = Path("tests/fixtures/bank_of_z/copy")
        if not fixture_dir.is_dir() or not copy_dir.is_dir():
            self.skipTest("Bank of Z fixtures not present")

        progs = [
            ProgramModel.from_dict(
                parse(
                    str(fixture_dir / f"{name}.cbl"),
                    copybook_dirs=[str(copy_dir)],
                    format="FIXED",
                    ignore_syntax_errors=True,
                )
            )
            for name in ("CREACC", "UPDACC", "INQACC", "DELACC")
        ]
        portfolio = link_portfolio(progs, [])
        report = analyze_blast_radius(portfolio, "UPDACC:HV-ACCOUNT-ACC-TYPE", new_pic="X(12)")

        self.assertEqual(report.current_byte_length, 8)
        self.assertEqual(report.proposed_byte_length, 12)
        self.assertIn("DB2:ACCOUNT", report.affected_datastores)

        # DB2:ACCOUNT.ACCOUNT_TYPE CHAR(8) flagged as TRUNCATION_RISK when expanding HV to X(12)
        db2_col_impacts = [
            s for s in report.store_impacts
            if s.store_key == "DB2:ACCOUNT" and s.store_field == "ACCOUNT_TYPE"
        ]
        self.assertGreaterEqual(len(db2_col_impacts), 1)
        self.assertTrue(any(s.risk_kind == "TRUNCATION_RISK" and s.severity == "HIGH" for s in db2_col_impacts))

        # Downstream INQACC host variable reached through DB2:ACCOUNT.ACCOUNT_TYPE
        inq_hv = next(
            (i for i in report.impacts if i.program_id == "INQACC" and i.field_name == "HV-ACCOUNT-ACC-TYPE"),
            None,
        )
        self.assertIsNotNone(inq_hv)
        assert inq_hv is not None
        self.assertEqual(inq_hv.risk_kind, "TRUNCATION_RISK")

    def test_pipeline_zero_cors_export_and_node_js_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src_dir = tmp_path / "src"
            cpy_dir = tmp_path / "cpy"
            out_dir = tmp_path / "out"
            src_dir.mkdir(parents=True, exist_ok=True)
            cpy_dir.mkdir(parents=True, exist_ok=True)

            (cpy_dir / "CUSTID.cpy").write_text(CUST_KEY_CPY, encoding="utf-8")
            (src_dir / "PGMONE.cbl").write_text(PGM1_SRC, encoding="utf-8")
            (src_dir / "PGMTWO.cbl").write_text(PGM2_SRC, encoding="utf-8")
            (src_dir / "PGMTHREE.cbl").write_text(PGM3_SRC, encoding="utf-8")
            (src_dir / "CYCLEJOB.jcl").write_text(BATCH_JCL, encoding="utf-8")

            args = argparse.Namespace(
                source=str(src_dir),
                output=str(out_dir),
                format="FIXED",
                generate_graph=False,
                generate_dictionary=False,
                generate_reachability=False,
                cfg_target=None,
                cache_dir=str(tmp_path / ".cache"),
                no_cache=True,
                clear_cache=False,
                copybook_dirs=[str(cpy_dir)],
                copybook_exts=None,
                ignore_syntax_errors=False,
                jar=None,
                runner_cp=None,
                java_exe=None,
                java_args=None,
            )
            exit_code = run_batch_directory(src_dir, args)
            self.assertEqual(exit_code, 0)

            graph_json_file = out_dir / "portfolio_graph.json"
            graph_js_file = out_dir / "portfolio_graph.js"
            index_file = out_dir / "index.html"
            manifest_file = out_dir / "manifest.json"
            self.assertTrue(graph_json_file.exists())
            self.assertTrue(graph_js_file.exists())
            self.assertTrue(index_file.exists())

            portal_html = index_file.read_text(encoding="utf-8")
            self.assertIn('<script src="portfolio_graph.js"></script>', portal_html)
            self.assertIn("createPortfolioStore", portal_html)

            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            self.assertEqual(manifest["batch_summary"]["portfolio_graph_js"], "portfolio_graph.js")
            self.assertEqual(manifest["batch_summary"]["portfolio_graph_json"], "portfolio_graph.json")

            # Compute ground-truth Python blast radius & graph queries directly from exported JSON
            graph_obj = json.loads(graph_json_file.read_text(encoding="utf-8"))
            py_graph = PortfolioGraph.model_validate(graph_obj)
            py_report = analyze_blast_radius(py_graph, "PGMONE:WS-CUST-KEY", new_pic="X(12)")

            # Run Node.js loading portfolio_graph.js + portfolio_store.js.j2 and assert 1:1 parity
            store_js_path = Path("cobolscope/templates/portal/js/portfolio_store.js.j2").resolve()
            node_driver = tmp_path / "verify_parity.js"
            node_driver.write_text(
                f"""
const fs = require("fs");
global.window = globalThis;
require({json.dumps(str(graph_js_file.resolve()))});
const storeMod = require({json.dumps(str(store_js_path))});

const adapter = storeMod.createStaticGraphAdapter(global.COBOLSCOPE_PORTFOLIO_GRAPH, {{}});
const store = storeMod.createPortfolioStore(adapter);

const report = store.analyzeBlastRadius("PGMONE:WS-CUST-KEY", {{ new_pic: "X(12)" }});
const dsTrace = store.traceDatasetLineage("PROD.CUST.STAGE(+1)");
const adaTrace = store.traceDatastoreLineage("21");
const calls = store.getProgramCalls("PGMONE", "outgoing");
const cpyUsages = store.getCopybookUsages("CUSTID:L1");
const searchHits = store.searchFields("CUST-KEY", 10);

// Verify pluggable backend adapter seam works cleanly with custom HttpBackendAdapter mock
const backendStore = storeMod.createPortfolioStore({{
  getSummary: () => ({{ mode: "http-backend" }}),
  traceDatasetLineage: d => ({{ dsn: d, remote: true }}),
  traceDatastoreLineage: s => ({{ store_key: s, remote: true }}),
  getProgramCalls: () => [],
  getCopybookUsages: () => [],
  searchFields: () => [],
  analyzeBlastRadius: q => ({{ target_query: q, remote: true }}),
}});

console.log(JSON.stringify({{
  report,
  ds_base: dsTrace ? dsTrace.dsn : null,
  ada_key: adaTrace ? adaTrace.store_key : null,
  calls_len: calls.length,
  cpy_len: cpyUsages.length,
  search_len: searchHits.length,
  backend_check: backendStore.analyzeBlastRadius("X").remote === true,
}}));
""",
                encoding="utf-8",
            )
            proc = subprocess.run(
                ["node", str(node_driver)],
                capture_output=True,
                text=True,
                check=True,
            )
            js_out = json.loads(proc.stdout)
            js_report = js_out["report"]

            self.assertTrue(js_out["backend_check"])
            self.assertEqual(js_out["ds_base"], "PROD.CUST.STAGE")
            self.assertEqual(js_out["ada_key"], "ADABAS:FNR:21")
            self.assertEqual(js_out["calls_len"], 2)  # CALL 'PGMTWO' + CALL 'ADABAS'
            self.assertEqual(js_out["cpy_len"], 2)
            self.assertGreaterEqual(js_out["search_len"], 2)

            # Exact Python <-> JS parity on Blast Radius output
            self.assertEqual(js_report["seed_node_keys"], py_report.seed_node_keys)
            self.assertEqual(js_report["current_byte_length"], py_report.current_byte_length)
            self.assertEqual(js_report["proposed_byte_length"], py_report.proposed_byte_length)
            self.assertEqual(js_report["delta_bytes"], py_report.delta_bytes)
            self.assertEqual(js_report["affected_programs"], py_report.affected_programs)
            self.assertEqual(js_report["affected_copybooks"], py_report.affected_copybooks)
            self.assertEqual(js_report["affected_datasets"], py_report.affected_datasets)
            self.assertEqual(js_report["affected_datastores"], py_report.affected_datastores)
            self.assertEqual(js_report["affected_jobs"], py_report.affected_jobs)

            py_sig = [
                (i.node_key, i.risk_kind, i.severity, i.hop_depth, i.via_channel)
                for i in py_report.impacts
            ]
            js_sig = [
                (i["node_key"], i["risk_kind"], i["severity"], i["hop_depth"], i["via_channel"])
                for i in js_report["impacts"]
            ]
            self.assertEqual(js_sig, py_sig)

            py_store_sig = [
                (s.store_kind, s.store_key, s.store_field, s.cobol_field_id, s.risk_kind)
                for s in py_report.store_impacts
            ]
            js_store_sig = [
                (s["store_kind"], s["store_key"], s["store_field"], s["cobol_field_id"], s["risk_kind"])
                for s in js_report["store_impacts"]
            ]
            self.assertEqual(js_store_sig, py_store_sig)


if __name__ == "__main__":
    unittest.main()
