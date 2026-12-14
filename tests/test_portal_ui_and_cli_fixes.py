"""
tests.test_portal_ui_and_cli_fixes
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Automated regression tests for:
1. Windows leading-slash `-o /output_full` path resolution (CWD-relative instead of drive root).
2. Temporary dataset & field filtering in JCL linker, PortfolioStore Lineage, and JS/Python parity.
3. Compact PortfolioGraph serialization (no materialized MEMORY_ALIAS or CALL cartesian edges).
4. Playwright Chromium verification of portal click-routing (`hidden="until-found"` + `beforematch`),
   toolbar spacing, JCL graph controls vs inspector, and Call Graph legend/zoom/Split Code layout.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cobolscope import (
    PortfolioGraph,
    ProgramModel,
    analyze_blast_radius,
    build_portfolio_graph,
)
from cobolscope.cli import main as cli_main
from cobolscope.parser import parse, parse_jcl
from cobolscope.pipeline import resolve_output_path, run_batch_directory
from cobolscope.portfolio import link_portfolio

PGM_UI_A_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PGMA.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT MASTER-OUT ASSIGN TO OUTDD.
       DATA DIVISION.
       FILE SECTION.
       FD  MASTER-OUT.
       01  FD-MASTER-REC.
           05 FD-REAL-KEY            PIC X(8).
           05 FILLER                 PIC X(4).
       WORKING-STORAGE SECTION.
           EXEC SQL
             DECLARE ACCT_TBL TABLE
             ( ACCT_KEY CHAR(8) NOT NULL )
           END-EXEC.
       01  WS-WORK-TMP               PIC X(10).
       01  FILLER                    PIC X(5).
       01  WS-KEY-GROUP.
           05 WS-KEY-PART            PIC X(8).
           05 WS-KEY-TAIL            PIC X(4).
       01  WS-KEY-REDEF REDEFINES WS-KEY-GROUP.
           05 WS-REDEF-KEY           PIC X(8).
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN OUTPUT MASTER-OUT.
           MOVE WS-KEY-PART TO FD-REAL-KEY.
           MOVE WS-KEY-PART TO WS-WORK-TMP.
           EXEC SQL
             SELECT ACCT_KEY
               INTO :WS-KEY-PART
               FROM ACCT_TBL
              WHERE ACCT_KEY = :WS-KEY-PART
           END-EXEC.
           CALL 'PGMB' USING WS-KEY-PART, WS-WORK-TMP.
           WRITE FD-MASTER-REC.
           CLOSE MASTER-OUT.
           STOP RUN.
"""

PGM_UI_B_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PGMB.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-B-LOCAL                PIC X(8).
       01  ADA-CB-L3.
           05 ADA-CMD-L3             PIC X(2) VALUE 'L3'.
           05 ADA-FNR-L3             PIC S9(4) COMP VALUE +12.
       01  ADA-CB-DYN.
           05 ADA-CMD-S1             PIC X(2) VALUE 'S1'.
       01  ADA-FB                    PIC X(8) VALUE 'MF,8,A.'.
       01  ADA-RB.
           05 RB-ADA-VAL             PIC X(8).
       01  ADA-SB                    PIC X(8) VALUE 'MF,8,A.'.
       01  ADA-VB.
           05 MC03-VALUE1            PIC X(8).
       LINKAGE SECTION.
       01  LK-KEY                    PIC X(8).
       01  LK-WORK                   PIC X(10).
       PROCEDURE DIVISION USING LK-KEY, LK-WORK.
       ENTRY-PARA.
           MOVE LK-KEY TO WS-B-LOCAL.
           CALL 'ADABAS' USING ADA-CB-L3, ADA-FB, ADA-RB.
           CALL 'ADABAS' USING ADA-CB-DYN, ADA-FB, ADA-RB, ADA-SB, ADA-VB.
           GOBACK.
"""

JCL_UI_FIX_SRC = """\
//FIXJOB   JOB (100),'UI FIX TEST',CLASS=A
//STEP01   EXEC PGM=PGMA
//OUTDD    DD DSN=PROD.REAL.MASTER,DISP=(NEW,CATLG)
//PASSDD   DD DSN=&&SHARED,DISP=(NEW,PASS)
//TMPDD    DD DSN=&SCRATCH,DISP=(NEW,DELETE)
//SYMBDD   DD DSN=&PARMDSN,DISP=SHR
//BAKREF   DD DSN=*.STEP01.TMPDD,DISP=SHR
//NULDD    DD DSN=NULLFILE
//DUMDD    DD DUMMY
//SYSPRINT DD SYSOUT=*
//STEP02   EXEC PGM=PGMB
//INPASS   DD DSN=&&SHARED,DISP=(OLD,DELETE)
//STEP03   EXEC PGM=NATBATCH
//NATIN    DD DSN=PROD.REAL.MASTER,DISP=SHR
"""

JCL_UI_BETA_SRC = """\
//BETAJOB  JOB (100),'SECOND JOB',CLASS=A
//STEP01   EXEC PGM=PGMB
//WORKDD   DD DSN=PROD.SECOND.DATA,DISP=SHR
"""


def _rects_overlap(a: dict[str, float], b: dict[str, float], tol: float = 1.0) -> bool:
    """Returns True when two bounding rectangles overlap beyond pixel rounding tolerance."""
    if a["width"] <= 0 or a["height"] <= 0 or b["width"] <= 0 or b["height"] <= 0:
        return False
    return not (
        a["right"] <= b["left"] + tol
        or b["right"] <= a["left"] + tol
        or a["bottom"] <= b["top"] + tol
        or b["bottom"] <= a["top"] + tol
    )


class PortalUiAndCliFixesTests(unittest.TestCase):
    def test_resolve_output_path_windows_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp).resolve()
            old_cwd = Path.cwd()
            try:
                os.chdir(tmp_path)
                with mock.patch("cobolscope.pipeline.engine._is_windows", return_value=True):
                    resolved, note = resolve_output_path("/output_full")
                    self.assertEqual(resolved, (tmp_path / "output_full").resolve())
                    self.assertIsNotNone(note)
                    self.assertIn("relative to current directory", note or "")

                    rel_res, rel_note = resolve_output_path("./rel_out")
                    self.assertEqual(rel_res, (tmp_path / "rel_out").resolve())
                    self.assertIsNone(rel_note)

                    if os.name == "nt":
                        drive_res, drive_note = resolve_output_path(r"C:\explicit_root_out")
                        self.assertEqual(drive_res, Path(r"C:\explicit_root_out").resolve())
                        self.assertIsNone(drive_note)
                        unc_res, unc_note = resolve_output_path(r"\\server\share\out")
                        self.assertIsNone(unc_note)
                        self.assertTrue(str(unc_res).startswith(r"\\server\share"))

                portal_src = tmp_path / "portal_src"
                portal_src.mkdir()
                (portal_src / "manifest.json").write_text(
                    json.dumps(
                        {
                            "batch_summary": {
                                "source_directory": str(tmp_path),
                                "total_programs_found": 0,
                                "succeeded": 0,
                                "failed": 0,
                            },
                            "programs": [],
                        }
                    ),
                    encoding="utf-8",
                )
                with mock.patch("cobolscope.pipeline.engine._is_windows", return_value=True):
                    ret = cli_main(["--portal", str(portal_src), "-o", "/portal_out/index.html"])
                self.assertEqual(ret, 0)
                self.assertTrue((tmp_path / "portal_out" / "index.html").is_file())
            finally:
                os.chdir(old_cwd)

    def test_temp_dataset_filtering_compact_graph_and_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pgm_a_path = tmp_path / "PGMA.cbl"
            pgm_b_path = tmp_path / "PGMB.cbl"
            jcl_path = tmp_path / "FIXJOB.jcl"
            beta_jcl_path = tmp_path / "BETAJOB.jcl"
            pgm_a_path.write_text(PGM_UI_A_SRC, encoding="utf-8")
            pgm_b_path.write_text(PGM_UI_B_SRC, encoding="utf-8")
            jcl_path.write_text(JCL_UI_FIX_SRC, encoding="utf-8")
            beta_jcl_path.write_text(JCL_UI_BETA_SRC, encoding="utf-8")

            pgm_a = ProgramModel.model_validate(parse(pgm_a_path))
            pgm_b = ProgramModel.model_validate(parse(pgm_b_path))
            job_fix = parse_jcl(jcl_path)
            job_beta = parse_jcl(beta_jcl_path)
            portfolio = link_portfolio([pgm_a, pgm_b], [job_fix, job_beta])

            self.assertNotIn("NULLFILE", portfolio.lineage)
            self.assertNotIn("DUMMY", portfolio.lineage)
            self.assertNotIn("SYSOUT=*", portfolio.lineage)
            self.assertNotIn("&SCRATCH", portfolio.lineage)
            self.assertIn("PROD.REAL.MASTER", portfolio.lineage)
            self.assertFalse(portfolio.lineage["PROD.REAL.MASTER"].is_temporary)
            self.assertIn("&&SHARED", portfolio.lineage)
            self.assertTrue(portfolio.lineage["&&SHARED"].is_temporary)
            self.assertIn("&PARMDSN", portfolio.lineage)
            self.assertTrue(portfolio.lineage["&PARMDSN"].is_temporary)
            self.assertIn("*.STEP01.TMPDD", portfolio.lineage)
            self.assertTrue(portfolio.lineage["*.STEP01.TMPDD"].is_temporary)

            # Verify step_target captures unlinked JCL targets like NATBATCH while keeping program_id None
            master_consumers = portfolio.lineage["PROD.REAL.MASTER"].consumers
            nat_ref = next((r for r in master_consumers if r.step_name == "STEP03"), None)
            self.assertIsNotNone(nat_ref)
            assert nat_ref is not None
            self.assertIsNone(nat_ref.program_id)
            self.assertEqual(nat_ref.step_target, "NATBATCH")

            graph = build_portfolio_graph(portfolio)
            self.assertFalse(any(e.channel == "MEMORY_ALIAS" for e in graph.edges))
            self.assertFalse(any(e.channel == "DATAFLOW" and e.kind == "CALL" for e in graph.edges))

            compact = graph.to_compact_dict()
            sample_node = next(iter(compact["nodes"].values()))
            self.assertNotIn("conditions_88", sample_node)
            self.assertNotEqual(sample_node.get("usage"), "DISPLAY")
            self.assertNotIn("is_renames", sample_node)

            rehydrated = PortfolioGraph.model_validate(compact)
            py_report = analyze_blast_radius(rehydrated, "PGMA:WS-KEY-PART", new_pic="X(12)")
            py_md = py_report.to_markdown_checklist()

            graph_js = tmp_path / "portfolio_graph.js"
            graph_js.write_text(
                f"window.COBOLSCOPE_PORTFOLIO_GRAPH = {json.dumps(compact, separators=(',', ':'))};\n",
                encoding="utf-8",
            )
            store_js = Path("cobolscope/templates/portal/js/portfolio_store.js.j2").resolve()
            driver = tmp_path / "verify_store.js"
            driver.write_text(
                f"""
global.window = globalThis;
require({json.dumps(str(graph_js.resolve()))});
const storeMod = require({json.dumps(str(store_js))});
const adapter = storeMod.createStaticGraphAdapter(global.COBOLSCOPE_PORTFOLIO_GRAPH, {{}});
const store = storeMod.createPortfolioStore(adapter);

const defaultDsns = store.listDatasets("", 100);
const withTempDsns = store.listDatasets("", 100, {{ includeTemporary: true }});
const defaultCount = store.getDatasetCount();
const tempCount = store.getDatasetCount({{ includeTemporary: true }});
const jobCount = store.getJobCount();
const defaultLineage = store.searchLineageEntities("", 100);
const pagedJobs = store.searchLineageEntities("", 100, {{ jobLimit: 1 }});
const fixJobSummary = pagedJobs.jobs.length > 0 ? defaultLineage.jobs.find(j => j.job_name === "FIXJOB") : null;
const natStep = fixJobSummary ? fixJobSummary.steps.find(s => s.step_name === "STEP03") : null;
const wsDirect = store.getFieldNode("PGMA:WS-WORK-TMP");
const wsBlastSearch = store.searchFields("WS-WORK", 20);
const blankBlastSearch = store.searchFields("", 50);
const jsReport = store.analyzeBlastRadius("PGMA:WS-KEY-PART", {{ new_pic: "X(12)" }});
const jsMd = storeMod.formatBlastRadiusMarkdown(jsReport);

console.log(JSON.stringify({{
  defaultDsnNames: defaultDsns.map(d => d.dsn),
  withTempDsnNames: withTempDsns.map(d => d.dsn),
  defaultCount,
  tempCount,
  jobCount,
  totalDatasets: defaultLineage.total_datasets,
  totalJobs: defaultLineage.total_jobs,
  pagedJobsLen: pagedJobs.jobs.length,
  natStepTarget: natStep ? natStep.step_target : null,
  natStepProgramId: natStep ? natStep.program_id : null,
  lineageFieldNames: defaultLineage.fields.map(f => f.field_name),
  wsDirectFound: Boolean(wsDirect),
  wsBlastFound: wsBlastSearch.some(f => f.field_name === "WS-WORK-TMP"),
  blankBlastHasFiller: blankBlastSearch.some(f => f.field_name === "FILLER"),
  impactsCount: jsReport.impacts.length,
  storeImpactsCount: jsReport.store_impacts.length,
  jsMd,
}}));
""",
                encoding="utf-8",
            )
            proc = subprocess.run(["node", str(driver)], capture_output=True, text=True, check=True)
            out = json.loads(proc.stdout)

            self.assertEqual(out["defaultDsnNames"], ["PROD.REAL.MASTER", "PROD.SECOND.DATA"])
            self.assertIn("&&SHARED", out["withTempDsnNames"])
            self.assertIn("&PARMDSN", out["withTempDsnNames"])
            self.assertEqual(out["defaultCount"], 2)
            self.assertGreater(out["tempCount"], out["defaultCount"])
            self.assertEqual(out["jobCount"], 2)
            self.assertEqual(out["totalJobs"], 2)
            self.assertEqual(out["pagedJobsLen"], 1)
            self.assertEqual(out["natStepTarget"], "NATBATCH")
            self.assertEqual(out["natStepProgramId"], "")
            self.assertIn("FD-REAL-KEY", out["lineageFieldNames"])
            self.assertNotIn("WS-WORK-TMP", out["lineageFieldNames"])
            self.assertNotIn("FILLER", out["lineageFieldNames"])
            self.assertTrue(out["wsDirectFound"])
            self.assertTrue(out["wsBlastFound"])
            self.assertFalse(out["blankBlastHasFiller"])
            self.assertEqual(out["impactsCount"], len(py_report.impacts))
            self.assertEqual(out["storeImpactsCount"], len(py_report.store_impacts))
            self.assertEqual(out["jsMd"], py_md)

    def test_playwright_portal_jcl_and_callgraph_layouts(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src_dir = tmp_path / "src"
            out_dir = tmp_path / "out"
            src_dir.mkdir()
            (src_dir / "PGMA.cbl").write_text(PGM_UI_A_SRC, encoding="utf-8")
            (src_dir / "PGMB.cbl").write_text(PGM_UI_B_SRC, encoding="utf-8")
            (src_dir / "FIXJOB.jcl").write_text(JCL_UI_FIX_SRC, encoding="utf-8")
            (src_dir / "BETAJOB.jcl").write_text(JCL_UI_BETA_SRC, encoding="utf-8")

            args = argparse.Namespace(
                source=str(src_dir),
                output=str(out_dir),
                format="FIXED",
                generate_graph=True,
                generate_dictionary=True,
                generate_reachability=False,
                cfg_target=None,
                cache_dir=str(tmp_path / ".cache"),
                no_cache=True,
                clear_cache=False,
                copybook_dirs=None,
                copybook_exts=None,
                ignore_syntax_errors=False,
            )
            exit_code = run_batch_directory(src_dir, args)
            self.assertEqual(exit_code, 0)

            manifest_data = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertNotIn('"nodes":', index_html)
            self.assertTrue((out_dir / "portfolio_graph.js").is_file())

            try:
                from playwright.sync_api import sync_playwright
            except ImportError:
                self.skipTest("playwright is not installed")

            with sync_playwright() as p:
                browser = p.chromium.launch()
                try:
                    for width, height in [(1280, 800), (1024, 768)]:
                        page = browser.new_page(viewport={"width": width, "height": height})
                        page_errors: list[str] = []
                        page.on("pageerror", lambda err, errs=page_errors: errs.append(str(err)))
                        page.goto((out_dir / "index.html").resolve().as_uri(), wait_until="domcontentloaded")
                        page.wait_for_selector(".program-item")

                        # Verify initial portal load & selecting a program auto-collapses expanded Programs sidebar
                        self.assertFalse(page.locator("#portal-sidebar").evaluate("el => el.classList.contains('collapsed')"))
                        page.locator(".program-item[data-id='PGMA']").first.click()
                        self.assertTrue(page.locator("#portal-sidebar").evaluate("el => el.classList.contains('collapsed')"))

                        # Re-open sidebar and check .content-toolbar layout
                        page.click("#btn-toggle-sidebar")
                        toolbar_boxes = page.evaluate(
                            """() => {
                              const box = sel => {
                                const el = document.querySelector(sel);
                                const r = el ? el.getBoundingClientRect() : null;
                                return r ? { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height } : null;
                              };
                              return {
                                details: box('.content-toolbar .prog-header-details'),
                                tabs: box('.content-toolbar .toolbar-tabs-scroll'),
                              };
                            }"""
                        )
                        self.assertIsNotNone(toolbar_boxes["details"])
                        self.assertIsNotNone(toolbar_boxes["tabs"])
                        self.assertFalse(_rects_overlap(toolbar_boxes["details"], toolbar_boxes["tabs"]))

                        self.assertEqual(page_errors, [])
                        page.close()

                    # Verify native Portal JCL viewer at 940x700
                    jcl_page = browser.new_page(viewport={"width": 940, "height": 700})
                    jcl_page.goto((out_dir / "index.html").resolve().as_uri(), wait_until="domcontentloaded")
                    jcl_page.click("#btn-scope-jobs")
                    jcl_page.locator(".program-item[data-id='FIXJOB']").first.click()
                    jcl_page.wait_for_selector("#njcl-cy", state="visible")
                    jcl_boxes = jcl_page.evaluate(
                        """() => {
                          const box = sel => {
                            const r = document.querySelector(sel).getBoundingClientRect();
                            return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height };
                          };
                          return {
                            toolbar: box('#native-jcl-view .ngraph-toolbar'),
                            canvas: box('#njcl-cy'),
                          };
                        }"""
                    )
                    self.assertFalse(
                        _rects_overlap(jcl_boxes["toolbar"], jcl_boxes["canvas"]),
                        msg=f"JCL toolbar overlaps canvas: {jcl_boxes}",
                    )
                    jcl_page.close()

                    # Verify native Portal Call Graph viewer at 940x700 with Split Code opened
                    cg_page = browser.new_page(viewport={"width": 940, "height": 700})
                    cg_page.goto((out_dir / "index.html").resolve().as_uri(), wait_until="domcontentloaded")
                    cg_page.wait_for_selector(".program-item[data-id='PGMA']")
                    cg_page.locator(".program-item[data-id='PGMA']").first.click()
                    cg_page.wait_for_selector("#ngraph-toggle-code", state="visible")
                    cg_page.click("#ngraph-toggle-code")
                    cg_page.wait_for_selector("#ngraph-code-pane", state="visible")
                    cg_boxes = cg_page.evaluate(
                        """() => {
                          const box = sel => {
                            const r = document.querySelector(sel).getBoundingClientRect();
                            return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height };
                          };
                          return {
                            canvas: box('#ngraph-cy'),
                            codePane: box('#ngraph-code-pane'),
                            toolbar: box('.ngraph-toolbar'),
                          };
                        }"""
                    )
                    self.assertGreaterEqual(cg_boxes["canvas"]["left"], 0.0)
                    self.assertGreaterEqual(cg_boxes["canvas"]["width"], 150.0)
                    self.assertFalse(
                        _rects_overlap(cg_boxes["canvas"], cg_boxes["codePane"]),
                        msg=f"Call graph canvas overlaps split code pane: {cg_boxes}",
                    )
                    cg_page.close()
                finally:
                    browser.close()

    def test_adabas_static_fnr_figuratives_search_ranking_and_control_rpt(self) -> None:

        pgm_ada_src = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. ADAFIX.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-CASE-FNR                PIC S9(4) COMP VALUE +2928.
       01  WS-DYN-FNR                 PIC S9(4) COMP.
       01  ADA-PROG-ID                PIC X(8) VALUE 'ADAFIX'.
       01  ADA-CB.
           05 ADA-CMD                 PIC X(2) VALUE SPACES.
           05 ADA-CID                 PIC X(4) VALUE SPACES.
           05 ADA-FILE-NO             PIC S9(4) COMP VALUE +0.
           05 ADA-RSP                 PIC S9(4) COMP VALUE +0.
       01  ADA-FB                     PIC X(12) VALUE 'AA,8,A.'.
       01  ADA-RB.
           05 RB-CASE-KEY             PIC X(8).
       PROCEDURE DIVISION.
       INIT-ADA.
           MOVE 'OP' TO ADA-CMD.
           MOVE ZERO TO ADA-FILE-NO.
           MOVE SPACES TO ADA-FB.
           CALL 'ADABAS' USING ADA-CB, ADA-FB, ADA-PROG-ID.
       READ-CASE.
           MOVE 'L3' TO ADA-CMD.
           MOVE WS-CASE-FNR TO ADA-FILE-NO.
           MOVE 'AA,8,A.' TO ADA-FB.
           CALL 'ADABAS' USING ADA-CB, ADA-FB, ADA-RB.
       READ-DYN.
           MOVE 'S1' TO ADA-CMD.
           MOVE WS-DYN-FNR TO ADA-FILE-NO.
           MOVE 'AA,8,A.' TO ADA-FB.
           CALL 'ADABAS' USING ADA-CB, ADA-FB, ADA-RB.
           STOP RUN.
"""
        pgm_ctrl_src = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. CTRLPGM.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT CONTROL-RPT ASSIGN TO UT-S-CONTROL.
       DATA DIVISION.
       FILE SECTION.
       FD  CONTROL-RPT.
       01  CONTROL-REC                PIC X(80).
       WORKING-STORAGE SECTION.
       01  WS-UNUSED                  PIC X(4).
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN OUTPUT CONTROL-RPT.
           WRITE CONTROL-REC.
           CLOSE CONTROL-RPT.
           STOP RUN.
"""
        jcl_ad_src = """\
//AD46868W JOB (100),'EARLY ALPHA JOB',CLASS=A
//STEP01   EXEC PGM=PGMA
//AUDDD    DD DSN=PROD.D0405.AUDIT,DISP=SHR
"""
        jcl_d0405_src = """\
//D040510A JOB (100),'TARGET JOB',CLASS=A
//STEP01   EXEC PGM=ADAFIX
//OUTDD    DD DSN=D0405.REPORT.OUT,DISP=(NEW,CATLG)
//REFDD    DD DSN=PROD.OTHER.MASTER,DISP=SHR
"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src_dir = tmp_path / "src"
            out_dir = tmp_path / "out"
            src_dir.mkdir()
            (src_dir / "PGMA.cbl").write_text(PGM_UI_A_SRC, encoding="utf-8")
            (src_dir / "ADAFIX.cbl").write_text(pgm_ada_src, encoding="utf-8")
            (src_dir / "CTRLPGM.cbl").write_text(pgm_ctrl_src, encoding="utf-8")
            (src_dir / "AD46868W.jcl").write_text(jcl_ad_src, encoding="utf-8")
            (src_dir / "D040510A.jcl").write_text(jcl_d0405_src, encoding="utf-8")

            pm_ada = ProgramModel.model_validate(parse(src_dir / "ADAFIX.cbl", format="FIXED"))
            ada_calls = pm_ada.get_adabas_accesses()
            self.assertEqual(len(ada_calls), 3)
            op_call = next(a for a in ada_calls if a.command_code == "OP")
            l3_call = next(a for a in ada_calls if a.command_code == "L3")
            s1_call = next(a for a in ada_calls if a.command_code == "S1")
            self.assertEqual(op_call.operation, "CONTROL")
            self.assertEqual(op_call.file_number, 0)
            self.assertEqual(op_call.field_bindings, [])
            self.assertEqual(l3_call.file_number, 2928)
            self.assertEqual([b.store_field for b in l3_call.field_bindings], ["AA"])
            self.assertEqual(l3_call.field_bindings[0].cobol_field_name, "RB-CASE-KEY")
            self.assertIsNone(s1_call.file_number)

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
                copybook_dirs=None,
                copybook_exts=None,
                ignore_syntax_errors=False,
            )
            exit_code = run_batch_directory(src_dir, args)
            self.assertEqual(exit_code, 0)

            store_js = Path("cobolscope/templates/portal/js/portfolio_store.js.j2").resolve()
            driver = tmp_path / "verify_ranking.js"
            driver.write_text(
                f"""
global.window = globalThis;
require({json.dumps(str((out_dir / "portfolio_graph.js").resolve()))});
const storeMod = require({json.dumps(str(store_js))});
const store = storeMod.createPortfolioStore(storeMod.createStaticGraphAdapter(global.COBOLSCOPE_PORTFOLIO_GRAPH, {{}}));
const jobRes = store.searchLineageEntities("d0405", 50);
const dsRes = store.listDatasets("d0405", 50);
const ctrlLineage = store.searchLineageEntities("CONTROL-RPT", 50);
const ctrlBlast = store.searchFields("CONTROL-RPT", 50);
const adaStores = store.listDatastores("ADABAS", "");
console.log(JSON.stringify({{
  jobOrder: jobRes.jobs.map(j => j.job_name),
  dsOrder: dsRes.map(d => d.dsn),
  ctrlLineageFields: ctrlLineage.fields.map(f => `${{f.program_id}}:${{f.field_name}}:${{f.section}}`),
  ctrlBlastFields: ctrlBlast.map(f => `${{f.program_id}}:${{f.field_name}}:${{f.section}}`),
  adaKeys: adaStores.map(s => s.store_key),
  hasSpacesField: adaStores.some(s => (s.writers || []).concat(s.readers || []).some(a => (a.field_bindings || []).some(b => b.store_field === "SPACES"))),
}}));
""",
                encoding="utf-8",
            )
            proc = subprocess.run(["node", str(driver)], capture_output=True, text=True, check=True)
            out = json.loads(proc.stdout)
            self.assertEqual(out["jobOrder"], ["D040510A", "AD46868W"])
            self.assertEqual(out["dsOrder"][0], "D0405.REPORT.OUT")
            self.assertEqual(out["dsOrder"][1], "PROD.D0405.AUDIT")
            self.assertIn("CTRLPGM:CONTROL-REC:FILE:CONTROL-RPT", out["ctrlLineageFields"])
            self.assertIn("CTRLPGM:CONTROL-REC:FILE:CONTROL-RPT", out["ctrlBlastFields"])
            self.assertEqual(out["adaKeys"], ["ADABAS:FNR:2928", "ADABAS:FNR:0", "ADABAS:FNR:UNKNOWN"])
            self.assertFalse(out["hasSpacesField"])

            try:
                from playwright.sync_api import sync_playwright
            except ImportError:
                self.skipTest("playwright is not installed")

            with sync_playwright() as p:
                browser = p.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 800})
                    page_errors: list[str] = []
                    page.on("pageerror", lambda err, errs=page_errors: errs.append(str(err)))
                    page.goto((out_dir / "index.html").resolve().as_uri(), wait_until="domcontentloaded")
                    page.wait_for_selector(".program-item")
                    page.locator(".program-item").first.click()
                    self.assertEqual(page_errors, [])
                    page.close()
                finally:
                    browser.close()


if __name__ == "__main__":
    unittest.main()
