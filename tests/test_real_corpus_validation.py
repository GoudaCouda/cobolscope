"""
tests.test_real_corpus_validation
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

End-to-end validation suite against downloaded real mainframe corpora:
1. Full IBM CICS Bank of Z portfolio (COBOL + DCLGEN SQL copybooks) linked with complex JCL
2. All 4 complex multi-step JCL batch pipelines (BILLCL01, EOMP7001, AMLCHK12, BNKCYC20)
3. NIST COBOL-85 Inter-Program Communication & Nucleus sample slice (IC101A..IC111A, NC101A..NC107A).

Validates graph scaling hygiene, zero-bleed field-sensitive Blast Radius precision,
system-library/orphan-delete JCL filtering, DB2 canonical schema merging, CALL_PARAM
group-to-elementary projection, and exact 1:1 Python <-> Node.js PortfolioStore parity.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Sequence

from cobolscope import (
    PortfolioGraph,
    ProgramModel,
    analyze_blast_radius,
    build_portfolio_graph,
)
from cobolscope.blast_radius import BlastRadiusReport
from cobolscope.parser import parse_batch
from cobolscope.parser.jcl_parser import parse_jcl_file
from cobolscope.portfolio import link_portfolio


def _run_node_blast_radius(
    graph: PortfolioGraph,
    target_query: str,
    new_pic: str,
) -> Dict[str, Any]:
    """Serializes PortfolioGraph to JS and runs Node.js PortfolioStore for parity checks."""
    store_js_path = Path("cobolscope/templates/portal/js/portfolio_store.js.j2").resolve()
    json_str = graph.model_dump_json().replace("</", "<\\/")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        graph_js = tmp_path / "portfolio_graph.js"
        graph_js.write_text(
            f"window.COBOLSCOPE_PORTFOLIO_GRAPH = {json_str};",
            encoding="utf-8",
        )
        driver = tmp_path / "verify_real_corpus.js"
        driver.write_text(
            f"""
global.window = globalThis;
require({json.dumps(str(graph_js.resolve()))});
const storeMod = require({json.dumps(str(store_js_path))});
const adapter = storeMod.createStaticGraphAdapter(global.COBOLSCOPE_PORTFOLIO_GRAPH, {{}});
const store = storeMod.createPortfolioStore(adapter);
const report = store.analyzeBlastRadius({json.dumps(target_query)}, {{ new_pic: {json.dumps(new_pic)} }});
console.log(JSON.stringify(report));
""",
            encoding="utf-8",
        )
        proc = subprocess.run(
            ["node", str(driver)],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(proc.stdout)


def _assert_report_parity(
    tc: unittest.TestCase,
    py_report: BlastRadiusReport,
    js_report: Dict[str, Any],
) -> None:
    """Asserts exact 1:1 structural parity between Python and JS blast-radius results."""
    tc.assertEqual(js_report["seed_node_keys"], py_report.seed_node_keys)
    tc.assertEqual(js_report["current_byte_length"], py_report.current_byte_length)
    tc.assertEqual(js_report["proposed_byte_length"], py_report.proposed_byte_length)
    tc.assertEqual(js_report["delta_bytes"], py_report.delta_bytes)
    tc.assertEqual(js_report["affected_programs"], py_report.affected_programs)
    tc.assertEqual(js_report["affected_copybooks"], py_report.affected_copybooks)
    tc.assertEqual(js_report["affected_datasets"], py_report.affected_datasets)
    tc.assertEqual(js_report["affected_datastores"], py_report.affected_datastores)
    tc.assertEqual(js_report["affected_jobs"], py_report.affected_jobs)

    py_sig = [
        (i.node_key, i.risk_kind, i.severity, i.hop_depth, i.via_channel)
        for i in py_report.impacts
    ]
    js_sig = [
        (i["node_key"], i["risk_kind"], i["severity"], i["hop_depth"], i["via_channel"])
        for i in js_report["impacts"]
    ]
    tc.assertEqual(js_sig, py_sig)

    py_store_sig = [
        (s.store_kind, s.store_key, s.store_field, s.cobol_field_id, s.risk_kind)
        for s in py_report.store_impacts
    ]
    js_store_sig = [
        (s["store_kind"], s["store_key"], s["store_field"], s["cobol_field_id"], s["risk_kind"])
        for s in js_report["store_impacts"]
    ]
    tc.assertEqual(js_store_sig, py_store_sig)


def _batch_parse_programs(
    cbl_files: Sequence[Path],
    copybook_dirs: Sequence[Path],
) -> list[ProgramModel]:
    with tempfile.TemporaryDirectory() as td:
        res = parse_batch(
            [str(p) for p in cbl_files],
            td,
            format="FIXED",
            copybook_dirs=[str(d) for d in copybook_dirs],
            ignore_syntax_errors=True,
        )
        progs: list[ProgramModel] = []
        for src in cbl_files:
            jp = res.get(str(src.resolve()))
            if jp and jp.exists():
                progs.append(ProgramModel.from_json(jp.read_text(encoding="utf-8")))
        return progs


class RealCorpusValidationTests(unittest.TestCase):
    """Validates CobolScope end-to-end on real mainframe COBOL & JCL corpora."""

    def test_bank_of_z_full_portfolio_precision_scaling_and_node_parity(self) -> None:
        boz_root = Path("tests/fixtures/bank_of_z")
        jcl_dir = Path("tests/fixtures/jcl")
        if not (boz_root / "cobol").is_dir() or not (boz_root / "copy").is_dir():
            self.skipTest("Bank of Z fixtures not present")
        if not jcl_dir.is_dir():
            self.skipTest("JCL fixtures not present")

        cbl_files = sorted(
            list((boz_root / "cobol").glob("*.cbl"))
            + list((boz_root / "cobol_2").glob("*.cbl"))
        )
        progs = _batch_parse_programs(cbl_files, [boz_root / "copy"])
        self.assertGreaterEqual(len(progs), 22)

        jobs = [parse_jcl_file(f) for f in sorted(jcl_dir.glob("*.jcl"))]
        portfolio = link_portfolio(progs, jobs)
        graph = build_portfolio_graph(portfolio)

        # Zero unresolved DB2 host variables across parsed programs
        unresolved_hvs = [
            (p.program_id, acc.store_key, fb.store_field)
            for p in progs
            for acc in p.get_datastore_accesses()
            for fb in acc.field_bindings
            if not fb.cobol_field_id
        ]
        self.assertEqual(unresolved_hvs, [])

        # Canonical DB2 datastores without schema split
        self.assertIn("DB2:ACCOUNT", portfolio.datastore_lineage)
        self.assertIn("DB2:CUSTOMER", portfolio.datastore_lineage)
        self.assertIn("DB2:PROCTRAN", portfolio.datastore_lineage)
        self.assertIn("DB2:STTESTER.CONTROL", portfolio.datastore_lineage)
        self.assertNotIn("DB2:CONTROL", portfolio.datastore_lineage)

        # JCL dataset hygiene: no system load libraries or orphan empty delete nodes
        for loadlib in (
            "BANK.PROD.LOADLIB",
            "FIN.LOADLIB",
            "DSN120.SDSNLOAD",
            "FIN.PROD.LOADLIB",
            "FIN.TEST.LOADLIB",
        ):
            self.assertNotIn(loadlib, portfolio.lineage)
        for dl in portfolio.lineage.values():
            self.assertTrue(
                bool(dl.producers or dl.consumers),
                f"Found orphan dataset with no producers/consumers: {dl.dsn}",
            )

        # Graph scaling hygiene: no O(N^2) edge or copybook clique explosion
        json_str = graph.model_dump_json()
        self.assertLess(len(graph.edges), 20_000)
        self.assertLess(len(json_str.encode("utf-8")), 10 * 1024 * 1024)

        # Field-sensitive Blast Radius precision on HV-ACCOUNT-ACC-TYPE -> X(12)
        report = analyze_blast_radius(graph, "UPDACC:HV-ACCOUNT-ACC-TYPE", new_pic="X(12)")
        expected_account_users = {
            "UPDACC",
            "DBCRFUN",
            "DELACC",
            "INQACC",
            "INQACCCU",
            "INQACCS",
            "XFRFUN",
            "CREACC",
            "BANKDATA",
            "DELCUS",
        }
        self.assertEqual(set(report.affected_programs), expected_account_users)

        # Must NOT bleed into unrelated Customer / Credit Agency / Abend / Sortcode programs
        for unrelated in ("CRDTAGY1", "CRDTAGY2", "GETSCODE", "INQCUST", "UPDCUST", "ABNDPROC"):
            self.assertNotIn(unrelated, report.affected_programs)

        # Must isolate DB2 datastore impacts strictly to DB2:ACCOUNT
        self.assertEqual(report.affected_datastores, ["DB2:ACCOUNT"])
        acc_type_col_impacts = [
            s for s in report.store_impacts
            if s.store_key == "DB2:ACCOUNT" and s.store_field == "ACCOUNT_TYPE"
        ]
        self.assertGreaterEqual(len(acc_type_col_impacts), 1)
        self.assertTrue(
            any(s.risk_kind == "TRUNCATION_RISK" and s.severity == "HIGH" for s in acc_type_col_impacts)
        )

        # Must flag genuine intra-record HOST-ACCOUNT-ROW sibling shift, NOT unrelated 01 SQLCODE-DISPLAY
        impact_keys = {i.node_key: i for i in report.impacts}
        self.assertIn("INQACC:WS_L51_HV-ACCOUNT-ACC-TYPE", impact_keys)
        self.assertIn("UPDACC:WS_L68_HV-ACCOUNT-INT-RATE", impact_keys)
        self.assertEqual(
            impact_keys["UPDACC:WS_L68_HV-ACCOUNT-INT-RATE"].risk_kind,
            "OVERLAY_CORRUPTION",
        )
        self.assertNotIn("UPDACC:WS_L82_SQLCODE-DISPLAY", impact_keys)

        # Exact 1:1 Python <-> Node.js PortfolioStore parity
        js_report = _run_node_blast_radius(graph, "UPDACC:HV-ACCOUNT-ACC-TYPE", "X(12)")
        _assert_report_parity(self, report, js_report)

    def test_complex_jcl_pipelines_lineage_and_utility_bridges(self) -> None:
        jcl_dir = Path("tests/fixtures/jcl")
        if not jcl_dir.is_dir():
            self.skipTest("JCL fixtures not present")

        jobs = [parse_jcl_file(f) for f in sorted(jcl_dir.glob("*.jcl"))]
        portfolio = link_portfolio([], jobs)

        self.assertEqual(portfolio.summary.total_jobs, 4)
        self.assertEqual(portfolio.summary.total_steps, 42)

        for orphan in ("BANK.TEMP.BATCH.SUSPENSE", "BANK.PROD.LOADLIB", "FIN.LOADLIB"):
            self.assertNotIn(orphan, portfolio.lineage)

        # Cross-job and multi-step dataset lineage + GDG normalization
        for expected_dsn in (
            "BANK.BRANCH.CONSOLIDATED.DAILY",
            "BANK.INTL.WIRE.CLEARED",
            "BANK.PROD.ACCOUNT.DATA",
            "BANK.PROD.CUSTOMER.VSAM",
            "AML.OFAC.SANCTION.HITS",
            "FIN.GL.MONTHLY.BACKUP",
        ):
            self.assertIn(expected_dsn, portfolio.lineage)

        ofac_hits = portfolio.trace_dataset_lineage("AML.OFAC.SANCTION.HITS(+1)")
        self.assertIsNotNone(ofac_hits)
        assert ofac_hits is not None
        self.assertEqual(ofac_hits.dsn, "AML.OFAC.SANCTION.HITS")
        self.assertIn("AML.OFAC.SANCTION.HITS(+1)", ofac_hits.observed_dsns)

        # SORT utility bridge including concatenated SORTIN inputs in AMLCHK12.S04MRGE
        s04_bridges = [
            b for b in portfolio.utility_bridges
            if b.job_name == "AMLCHK12" and b.step_name == "S04MRGE"
        ]
        bridge_inputs = {b.input_base_dsn for b in s04_bridges}
        self.assertEqual(bridge_inputs, {"AML.TEMP.WIRE.STAGE", "AML.TEMP.CASH.STAGE"})
        self.assertEqual({b.output_base_dsn for b in s04_bridges}, {"AML.TEMP.MERGED.FEED"})

        # Concatenated non-STEPLIB DDs must never leak into step.steplib
        bill_s02 = portfolio.jobs["BILLCL01"].get_step("S02BILL")
        assert bill_s02 is not None
        self.assertEqual(bill_s02.steplib, ["FIN.PROD.LOADLIB", "FIN.TEST.LOADLIB"])
        aml_s04 = portfolio.jobs["AMLCHK12"].get_step("S04MRGE")
        assert aml_s04 is not None
        self.assertEqual(aml_s04.steplib, [])

    def test_nist_cobol85_interprogram_call_chain_and_redefines(self) -> None:
        nist_src = Path("tests/nistcobol85/src")
        nist_copy = Path("tests/nistcobol85/copy")
        if not nist_src.is_dir():
            self.skipTest("NIST COBOL-85 fixtures not present")

        cbl_files = (
            [nist_src / f"IC{i}A.CBL" for i in range(101, 112)]
            + [nist_src / f"NC{i}A.CBL" for i in range(101, 108)]
        )
        progs = _batch_parse_programs(cbl_files, [nist_copy])
        self.assertEqual(len(progs), 18)

        portfolio = link_portfolio(progs, [])
        graph = build_portfolio_graph(portfolio)
        self.assertLess(len(graph.edges), 20_000)

        # Parameter mutation analysis on IC103A -> IC105A (param 0 read-only, param 1 BY_REFERENCE return)
        ic103_to_105 = [
            cb for cb in portfolio.call_bindings
            if cb.caller_program_id == "IC103A" and cb.callee_program_id == "IC105A"
        ]
        self.assertGreaterEqual(len(ic103_to_105), 1)
        sample_cb = ic103_to_105[0]
        self.assertEqual(len(sample_cb.parameter_bindings), 2)
        self.assertFalse(sample_cb.parameter_bindings[0].has_return_flow)
        self.assertTrue(sample_cb.parameter_bindings[1].has_return_flow)

        # 4-Program transitive CALL chain IC108A -> IC109A -> IC110A -> IC111A via projected child field
        report = analyze_blast_radius(graph, "IC108A:WS_L44_DN1", new_pic="X(20)")
        self.assertEqual(set(report.affected_programs), {"IC108A", "IC109A", "IC110A", "IC111A"})

        by_key = {i.node_key: i for i in report.impacts}
        self.assertIn("IC109A:LK_L46_DN1", by_key)
        self.assertEqual(by_key["IC109A:LK_L46_DN1"].via_channel, "CALL_PARAM")
        self.assertEqual(by_key["IC109A:LK_L46_DN1"].risk_kind, "TRUNCATION_RISK")

        # Unrelated 01 WS items (including TEST-RESULTS right at GRP-01 end byte 30) must NOT suffer sibling bleed
        for unrelated in (
            "IC108A:WS_L55_TEST-RESULTS",
            "IC108A:WS_L96_CCVS-C-1",
            "IC108A:WS_L188_HYPHEN-LINE",
        ):
            self.assertNotIn(unrelated, by_key)

        # Exact 1:1 Python <-> Node.js PortfolioStore parity on NIST CALL chain
        js_report = _run_node_blast_radius(graph, "IC108A:WS_L44_DN1", "X(20)")
        _assert_report_parity(self, report, js_report)


if __name__ == "__main__":
    unittest.main()
