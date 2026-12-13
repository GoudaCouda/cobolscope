"""
tests.test_candidate6_portal_views
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Automated verification for Phase 6 Interactive Documentation Portal views:
- Task 6.1: End-to-End Lineage Explorer (search, DSN->Job->Program->FD->01->Field breadcrumbs, Condition-88 values)
- Task 6.2: Interactive Field Expansion Blast-Radius Inspector (color-coded tree, MD/CSV parity, Data Dictionary trigger)
- Task 6.3: Subsystem Lineage Visualizer (DB2 tables/columns/SQL ops/host vars, Adabas files/fields/CMD codes)
- Zero-CORS offline Portal & Data Dictionary rendering + Bank of Z real-corpus verification
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from cobolscope import (
    DataDictionary,
    DataField,
    ProgramModel,
    analyze_blast_radius,
    generate_data_dictionary,
    generate_portal,
)
from cobolscope.parser import parse
from cobolscope.pipeline import run_batch_directory
from cobolscope.portfolio import link_portfolio


CUST_KEY_CPY = """\
           05 :PFX:-CUST-KEY         PIC X(8).
"""

PGM1_PHASE6_SRC = """\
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
           05 FD-OUT-STAT            PIC X(1) VALUE 'A'.
              88 FD-STAT-ACTIVE      VALUE 'A'.
              88 FD-STAT-CLOSED      VALUE 'C' 'X'.
       WORKING-STORAGE SECTION.
           EXEC SQL
             DECLARE CUST_TBL TABLE
             ( CUST_ID   CHAR(8) NOT NULL,
               CUST_STAT CHAR(1) NOT NULL )
           END-EXEC.
       01  WS-NO-LEAK                PIC X(4).
       01  WS-CUST-GROUP.
       COPY CUSTID REPLACING ==:PFX:== BY ==WS==.
           05 WS-SIBLING             PIC X(4).
       01  WS-KEY-ALIAS REDEFINES WS-CUST-GROUP.
           05 WS-ALIAS-KEY           PIC X(8).
           05 WS-ALIAS-TAIL          PIC X(4).
       01  WS-STATUS-FLAG            PIC X(12) VALUE 'ACTIVE  '.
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
           EXEC SQL
             UPDATE CUST_TBL
                SET CUST_ID = :WS-CUST-KEY
              WHERE CUST_ID = :WS-CUST-KEY
           END-EXEC.
           CALL 'PGMTWO' USING WS-CUST-KEY.
           CALL 'ADABAS' USING ADABAS-CB, WS-FB, WS-RB.
           CLOSE STAGE-OUT.
           STOP RUN.
"""

PGM2_PHASE6_SRC = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PGMTWO.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
           EXEC SQL
             DECLARE CUST_TBL TABLE
             ( CUST_ID   CHAR(8) NOT NULL,
               CUST_STAT CHAR(1) NOT NULL )
           END-EXEC.
       01  WS-P2-LOCAL               PIC X(8).
       LINKAGE SECTION.
       01  LK-CUST-KEY               PIC X(8).
       PROCEDURE DIVISION USING LK-CUST-KEY.
       CALLEE-PARA.
           MOVE LK-CUST-KEY TO WS-P2-LOCAL.
           EXEC SQL
             SELECT CUST_ID
               INTO :WS-P2-LOCAL
               FROM CUST_TBL
              WHERE CUST_ID = :LK-CUST-KEY
           END-EXEC.
           GOBACK.
"""

PGM3_PHASE6_SRC = """\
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

BATCH_PHASE6_JCL = """\
//CYCLEJOB JOB (100),'PHASE6 CYCLE',CLASS=A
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


class Candidate6PortalViewsTests(unittest.TestCase):
    def test_pipeline_portal_views_and_node_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src_dir = tmp_path / "src"
            cpy_dir = tmp_path / "cpy"
            out_dir = tmp_path / "out"
            src_dir.mkdir(parents=True, exist_ok=True)
            cpy_dir.mkdir(parents=True, exist_ok=True)

            (cpy_dir / "CUSTID.cpy").write_text(CUST_KEY_CPY, encoding="utf-8")
            (src_dir / "PGMONE.cbl").write_text(PGM1_PHASE6_SRC, encoding="utf-8")
            (src_dir / "PGMTWO.cbl").write_text(PGM2_PHASE6_SRC, encoding="utf-8")
            (src_dir / "PGMTHREE.cbl").write_text(PGM3_PHASE6_SRC, encoding="utf-8")
            (src_dir / "CYCLEJOB.jcl").write_text(BATCH_PHASE6_JCL, encoding="utf-8")

            args = argparse.Namespace(
                source=str(src_dir),
                output=str(out_dir),
                format="FIXED",
                generate_graph=False,
                generate_dictionary=True,
                generate_reachability=False,
                cfg_target=None,
                cache_dir=str(tmp_path / ".cache"),
                no_cache=True,
                clear_cache=False,
                copybook_dirs=[str(cpy_dir)],
                copybook_exts=None,
                ignore_syntax_errors=False,
            )
            exit_code = run_batch_directory(src_dir, args)
            self.assertEqual(exit_code, 0)

            graph_json_path = out_dir / "portfolio_graph.json"
            graph_js_path = out_dir / "portfolio_graph.js"
            index_path = out_dir / "index.html"
            self.assertTrue(graph_json_path.exists())
            self.assertTrue(graph_js_path.exists())
            self.assertTrue(index_path.exists())

            from cobolscope import PortfolioGraph
            py_graph = PortfolioGraph.model_validate(json.loads(graph_json_path.read_text(encoding="utf-8")))
            py_report = analyze_blast_radius(py_graph, "PGMONE:WS-CUST-KEY", new_pic="X(12)")
            py_md = py_report.to_markdown_checklist()

            # Check Data Dictionary artifact has blast radius hooks
            pgm1_dict = out_dir / "PGMONE_dict.html"
            self.assertTrue(pgm1_dict.exists())
            pgm1_dict_html = pgm1_dict.read_text(encoding="utf-8")
            self.assertIn("btn-field-blast", pgm1_dict_html)
            self.assertIn("COBOLSCOPE_OPEN_BLAST_RADIUS", pgm1_dict_html)

            store_js = Path("cobolscope/templates/portal/js/portfolio_store.js.j2").resolve()
            lineage_js = Path("cobolscope/templates/portal/js/lineage_viewer.js.j2").resolve()
            blast_js = Path("cobolscope/templates/portal/js/blast_radius_viewer.js.j2").resolve()
            subsys_js = Path("cobolscope/templates/portal/js/subsystems_viewer.js.j2").resolve()

            driver = tmp_path / "verify_phase6.js"
            driver.write_text(
                f"""
global.window = globalThis;
require({json.dumps(str(graph_js_path.resolve()))});
const storeMod = require({json.dumps(str(store_js))});
const lineageMod = require({json.dumps(str(lineage_js))});
const blastMod = require({json.dumps(str(blast_js))});
const subsysMod = require({json.dumps(str(subsys_js))});

const adapter = storeMod.createStaticGraphAdapter(global.COBOLSCOPE_PORTFOLIO_GRAPH, {{}});
const store = storeMod.createPortfolioStore(adapter);

const datasets = store.listDatasets("", 100);
const searchRes = store.searchLineageEntities("CYCLE", 50);
const stageModel = lineageMod.buildLineageBreadcrumbModel(store, "PROD.CUST.STAGE(+1)");
const jobModel = lineageMod.buildJobLineageModel(store, "CYCLEJOB");
const fieldModel = lineageMod.buildFieldLineageModel(store, "PGMONE:WS-CUST-KEY");

const report = store.analyzeBlastRadius("PGMONE:WS-CUST-KEY", {{ new_pic: "X(12)" }});
const impactTree = blastMod.buildImpactTree(report, store);
const md = storeMod.formatBlastRadiusMarkdown(report);
const csvText = storeMod.formatBlastRadiusCsv(report);

const allStores = store.listDatastores("ALL", "");
const db2Stores = store.listDatastores("DB2", "");
const adaStores = store.listDatastores("ADABAS", "");
const db2Vm = db2Stores.length > 0 ? subsysMod.buildSubsystemViewModel(db2Stores[0]) : null;
const adaVm = adaStores.length > 0 ? subsysMod.buildSubsystemViewModel(adaStores[0]) : null;

// Ensure legacy minimal adapters work seamlessly with Phase 6 store interface
const minStore = storeMod.createPortfolioStore({{
  getSummary: () => ({{}}),
  traceDatasetLineage: () => null,
  traceDatastoreLineage: () => null,
  getProgramCalls: () => [],
  getCopybookUsages: () => [],
  searchFields: () => [],
  analyzeBlastRadius: q => ({{ target_query: q }}),
}});

console.log(JSON.stringify({{
  datasets,
  jobsFound: searchRes.jobs.map(j => j.job_name),
  stageModel,
  jobModelSteps: jobModel ? jobModel.steps.length : 0,
  fieldModelKey: fieldModel ? fieldModel.node.key : null,
  fieldModelName: fieldModel ? fieldModel.node.field_name : null,
  impactTreeCounts: impactTree.counts,
  impactTreeStoreCount: impactTree.store_impacts.length,
  markdown: md,
  csvText,
  allStoreKeys: allStores.map(s => s.store_key),
  db2Vm,
  adaVm,
  minStoreDatasetsLen: minStore.listDatasets().length,
  minStoreDatastoresLen: minStore.listDatastores().length,
}}));
""",
                encoding="utf-8",
            )
            proc = subprocess.run(["node", str(driver)], capture_output=True, text=True, check=True)
            out = json.loads(proc.stdout)

            # Task 6.1 assertions
            dsn_names = [d["dsn"] for d in out["datasets"]]
            self.assertIn("PROD.CUST.STAGE", dsn_names)
            self.assertIn("CYCLEJOB", out["jobsFound"])
            self.assertEqual(out["jobModelSteps"], 3)
            self.assertEqual(out["fieldModelName"], "WS-CUST-KEY")
            self.assertTrue(str(out["fieldModelKey"]).startswith("PGMONE:"))
            self.assertIn("WS-CUST-KEY", str(out["fieldModelKey"]))

            sm = out["stageModel"]
            self.assertIsNotNone(sm)
            self.assertGreaterEqual(len(sm["producers"]), 1)
            self.assertEqual(sm["producers"][0]["program_id"], "PGMONE")
            self.assertTrue(len(sm["utility_bridges"]) >= 1)
            val_names = {vm["field_name"]: vm for vm in sm["valueMappings"]}
            self.assertIn("FD-OUT-STAT", val_names)
            c88_names = [c["name"] for c in val_names["FD-OUT-STAT"]["conditions_88"]]
            self.assertIn("FD-STAT-ACTIVE", c88_names)
            self.assertIn("FD-STAT-CLOSED", c88_names)

            # Task 6.2 assertions (Red/Yellow/Blue tree + exact MD parity + RFC-4180 CSV)
            counts = out["impactTreeCounts"]
            self.assertGreaterEqual(counts["red"], 1)
            self.assertGreaterEqual(counts["yellow"], 1)
            self.assertGreaterEqual(counts["blue"], 1)
            self.assertGreaterEqual(out["impactTreeStoreCount"], 1)
            self.assertEqual(out["markdown"], py_md)

            parsed_csv = list(csv.DictReader(io.StringIO(out["csvText"])))
            self.assertEqual(len(parsed_csv), len(py_report.impacts) + len(py_report.store_impacts))

            # Task 6.3 assertions (DB2 + Adabas)
            db2_vm = out["db2Vm"]
            self.assertIsNotNone(db2_vm)
            self.assertEqual(db2_vm["store_type"], "DB2")
            self.assertIn("UPDATE", db2_vm["operations"])
            self.assertIn("SELECT", db2_vm["operations"])
            self.assertIn("PGMONE", db2_vm["programs"])
            self.assertIn("PGMTWO", db2_vm["programs"])
            db2_cols = [c["field_name"] for c in db2_vm["columns_or_fields"]]
            self.assertIn("CUST_ID", db2_cols)

            ada_vm = out["adaVm"]
            self.assertIsNotNone(ada_vm)
            self.assertEqual(ada_vm["store_type"], "ADABAS")
            self.assertIn("N1", ada_vm["command_codes"])
            self.assertIn("L1", ada_vm["command_codes"])
            self.assertIn("PGMONE", ada_vm["programs"])
            self.assertIn("PGMTHREE", ada_vm["programs"])

            # Legacy minimal adapter backward safety
            self.assertEqual(out["minStoreDatasetsLen"], 0)
            self.assertEqual(out["minStoreDatastoresLen"], 0)

    def test_rendered_portal_html_and_data_dictionary_triggers(self) -> None:
        dd = DataDictionary(
            working_storage_section=[
                DataField(
                    id="WS_ACCT",
                    name="WS-ACCT",
                    pic="X(8)",
                    byte_length=8,
                    byte_offset=0,
                )
            ]
        )
        prog = ProgramModel(
            program_id="DICTTRIG",
            data_dictionary=dd,
            source_code="       IDENTIFICATION DIVISION.\n       PROGRAM-ID. DICTTRIG.\n       01 WS-ACCT PIC X(8).\n",
        )
        dd_html = generate_data_dictionary(prog, format="html")
        self.assertNotIn("&#039;", dd_html)
        self.assertIn("#dictTable td", dd_html)
        self.assertIn("btn-field-blast", dd_html)
        self.assertIn('id="dictFieldContextMenu"', dd_html)
        self.assertIn("COBOLSCOPE_OPEN_BLAST_RADIUS", dd_html)
        self.assertIn('data-program-id="DICTTRIG"', dd_html)
        self.assertIn('data-field-id="WS_ACCT"', dd_html)
        self.assertIn('data-pic="X(8)"', dd_html)

        minimal_manifest = {
            "batch_summary": {"total_programs_found": 1, "succeeded": 1},
            "programs": [
                {
                    "program_id": "DICTTRIG",
                    "status": "SUCCESS",
                    "artifacts": {"data_dictionary_html": "DICTTRIG_dict.html"},
                }
            ],
        }
        default_portal_html = generate_portal(minimal_manifest)
        for hidden in (
            'id="tab-lineage"',
            'id="tab-blast-radius"',
            'id="tab-subsystems"',
            'id="panel-lineage"',
            'id="panel-blast-radius"',
            'id="panel-subsystems"',
        ):
            self.assertNotIn(hidden, default_portal_html)

        portal_html = generate_portal(minimal_manifest, show_portfolio_explorers=True)

        for expected in (
            'id="tab-lineage"',
            'id="tab-blast-radius"',
            'id="tab-subsystems"',
            'id="panel-lineage"',
            'id="panel-blast-radius"',
            'id="panel-subsystems"',
            'hidden="until-found"',
            "beforematch",
            'role="tablist"',
            'focusgroup="tablist nomemory"',
            "@container (width < 600px)",
            "details.portal-details::details-content",
            "COBOLSCOPE_OPEN_BLAST_RADIUS",
            "CobolScopeLineageViewer",
            "CobolScopeBlastRadiusViewer",
            "CobolScopeSubsystemsViewer",
        ):
            self.assertIn(expected, portal_html)

        # Ensure zero external CDN scripts or links
        external_tags = re.findall(r'<(?:script|link)[^>]+(?:src|href)="https?://', portal_html, flags=re.IGNORECASE)
        self.assertEqual(external_tags, [])

        # Ensure minimal manifest runs cleanly in Node with no portfolio_graph
        store_js = Path("cobolscope/templates/portal/js/portfolio_store.js.j2").resolve()
        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / "empty_manifest_check.js"
            driver.write_text(
                f"""
const storeMod = require({json.dumps(str(store_js))});
const adapter = storeMod.createStaticGraphAdapter(null, {json.dumps(minimal_manifest)});
const store = storeMod.createPortfolioStore(adapter);
console.log(JSON.stringify({{
  ds: store.listDatasets().length,
  sub: store.listDatastores().length,
  cpy: store.listCopybooks().length,
  search: store.searchLineageEntities("").datasets.length,
}}));
""",
                encoding="utf-8",
            )
            proc = subprocess.run(["node", str(driver)], capture_output=True, text=True, check=True)
            res = json.loads(proc.stdout)
            self.assertEqual(res, {"ds": 0, "sub": 0, "cpy": 0, "search": 0})

    def test_real_bank_of_z_portal_views_and_parity(self) -> None:
        cobol_dir = Path("tests/fixtures/bank_of_z/cobol")
        copy_dir = Path("tests/fixtures/bank_of_z/copy")
        if not cobol_dir.is_dir() or not copy_dir.is_dir():
            self.skipTest("Bank of Z fixtures not present")

        progs = [
            ProgramModel.from_dict(
                parse(
                    str(cobol_dir / f"{name}.cbl"),
                    copybook_dirs=[str(copy_dir)],
                    format="FIXED",
                    ignore_syntax_errors=True,
                )
            )
            for name in ("CREACC", "UPDACC", "INQACC", "DELACC")
        ]
        portfolio = link_portfolio(progs, [])
        py_graph = portfolio.to_portfolio_graph()
        py_report = analyze_blast_radius(py_graph, "UPDACC:HV-ACCOUNT-ACC-TYPE", new_pic="X(12)")

        store_js = Path("cobolscope/templates/portal/js/portfolio_store.js.j2").resolve()
        blast_js = Path("cobolscope/templates/portal/js/blast_radius_viewer.js.j2").resolve()
        subsys_js = Path("cobolscope/templates/portal/js/subsystems_viewer.js.j2").resolve()

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            graph_js_file = tmp_path / "bank_graph.js"
            graph_json_text = json.dumps(py_graph.model_dump(mode="json"))
            safe_graph_js = graph_json_text.replace("</", "<\\/")
            graph_js_file.write_text(
                f"window.COBOLSCOPE_PORTFOLIO_GRAPH = {safe_graph_js};\n",
                encoding="utf-8",
            )
            driver = tmp_path / "bank_phase6_check.js"
            driver.write_text(
                f"""
global.window = globalThis;
require({json.dumps(str(graph_js_file.resolve()))});
const storeMod = require({json.dumps(str(store_js))});
const blastMod = require({json.dumps(str(blast_js))});
const subsysMod = require({json.dumps(str(subsys_js))});

const store = storeMod.createPortfolioStore(storeMod.createStaticGraphAdapter(global.COBOLSCOPE_PORTFOLIO_GRAPH, {{}}));
const db2List = store.listDatastores("DB2", "");
const acctStore = db2List.find(s => s.store_key === "DB2:ACCOUNT") || null;
const acctVm = subsysMod.buildSubsystemViewModel(acctStore);

const jsReport = store.analyzeBlastRadius("UPDACC:HV-ACCOUNT-ACC-TYPE", {{ new_pic: "X(12)" }});
const tree = blastMod.buildImpactTree(jsReport, store);
const md = storeMod.formatBlastRadiusMarkdown(jsReport);

console.log(JSON.stringify({{
  db2Keys: db2List.map(s => s.store_key),
  acctOps: acctVm ? acctVm.operations : [],
  acctCols: acctVm ? acctVm.columns_or_fields.map(c => c.field_name) : [],
  redCount: tree.counts.red,
  md,
}}));
""",
                encoding="utf-8",
            )
            proc = subprocess.run(["node", str(driver)], capture_output=True, text=True, check=True)
            out = json.loads(proc.stdout)

            self.assertIn("DB2:ACCOUNT", out["db2Keys"])
            self.assertIn("ACCOUNT_TYPE", out["acctCols"])
            self.assertTrue(any(op in out["acctOps"] for op in ("SELECT", "UPDATE", "INSERT", "DELETE")))
            self.assertGreaterEqual(out["redCount"], 1)
            self.assertEqual(out["md"], py_report.to_markdown_checklist())


if __name__ == "__main__":
    unittest.main()
