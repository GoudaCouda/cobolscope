"""
tests.test_jcl_batch_portal
~~~~~~~~~~~~~~~~~~~~~~~~~~~

End-to-end integration tests for combined COBOL + JCL batch analysis,
cross-reference portfolio linking, and documentation portal synthesis.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import pytest

from cobolscope.batch.runner import run_batch_directory


SAMPLE_COBOL_1 = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. ACCTREP.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT CUST-IN ASSIGN TO UT-S-CUSTIN.
           SELECT REP-OUT ASSIGN TO REPOUT.
       DATA DIVISION.
       FILE SECTION.
       FD  CUST-IN.
       01  CUST-REC.
           05 CUST-ID   PIC 9(5).
           05 CUST-NAME PIC X(20).
       FD  REP-OUT.
       01  REP-REC.
           05 REP-LINE  PIC X(80).
       WORKING-STORAGE SECTION.
       01  WS-EOF       PIC X VALUE 'N'.
       PROCEDURE DIVISION.
       MAIN-LOGIC.
           OPEN INPUT CUST-IN
                OUTPUT REP-OUT
           PERFORM PROCESS-DATA UNTIL WS-EOF = 'Y'
           CLOSE CUST-IN REP-OUT
           GOBACK.
       PROCESS-DATA.
           READ CUST-IN
               AT END MOVE 'Y' TO WS-EOF
               NOT AT END
                   MOVE CUST-NAME TO REP-LINE
                   WRITE REP-REC
           END-READ.
"""

SAMPLE_COBOL_2 = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. ACCTUPD.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT AUDIT-LOG ASSIGN TO AUDITDD.
       DATA DIVISION.
       FILE SECTION.
       FD  AUDIT-LOG.
       01  AUDIT-REC    PIC X(100).
       WORKING-STORAGE SECTION.
       PROCEDURE DIVISION.
       MAIN-PROCESS.
           OPEN OUTPUT AUDIT-LOG
           WRITE AUDIT-REC FROM "TRANSACTION OK"
           CLOSE AUDIT-LOG
           STOP RUN.
"""

SAMPLE_JCL = """//NIGHTLY  JOB (ACCT999),'BANK OF Z BATCH',CLASS=A,MSGCLASS=X
//* =========================================================
//* Step 1: Run ACCTREP to read Master and produce Daily Report
//* =========================================================
//STEP01   EXEC PGM=ACCTREP,PARM='LIMIT=1000'
//CUSTIN   DD DSN=BANK.PROD.CUSTOMER.MASTER,DISP=SHR
//REPOUT   DD DSN=BANK.DAILY.REPORT,DISP=(NEW,CATLG,DELETE),UNIT=SYSDA
//* =========================================================
//* Step 2: Run ACCTUPD to audit Daily Report
//* =========================================================
//STEP02   EXEC PGM=ACCTUPD,COND=(0,NE,STEP01)
//AUDITDD  DD DSN=BANK.DAILY.REPORT,DISP=SHR
"""


def test_jcl_batch_portal_end_to_end(tmp_path: Path):
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    out_dir = tmp_path / "out"

    # Write COBOL programs
    (src_dir / "ACCTREP.cbl").write_text(SAMPLE_COBOL_1, encoding="utf-8")
    (src_dir / "ACCTUPD.cbl").write_text(SAMPLE_COBOL_2, encoding="utf-8")

    # Write JCL job
    (src_dir / "NIGHTLY.jcl").write_text(SAMPLE_JCL, encoding="utf-8")

    args = argparse.Namespace(
        source=str(src_dir),
        output=str(out_dir),
        format="FIXED",
        generate_graph=True,
        graph_format="html",
        generate_dictionary=True,
        dict_format="markdown",
        generate_reachability=False,
        cfg_target=None,
        cache_dir=str(tmp_path / ".cache"),
        no_cache=False,
        clear_cache=False,
        copybook_dirs=None,
        copybook_exts=None,
        ignore_syntax_errors=False,
        jar=None,
        runner_cp=None,
        java_exe=None,
        java_args=None,
        hide_fillers=False,
        show_fallthrough=False,
        collapse_exits=False,
        enable_clustering=False,
        cluster_mode="none",
        detailed_nodes=False,
        concentrate=True,
        splines="ortho",
        graph_engine="cytoscape",
    )

    exit_code = run_batch_directory(src_dir, args)
    assert exit_code == 0, "run_batch_directory should exit with 0"

    # 1. Verify Manifest
    manifest_file = out_dir / "manifest.json"
    assert manifest_file.exists()
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))

    summary = manifest["batch_summary"]
    assert summary["total_programs_found"] == 2
    assert summary["succeeded"] == 2
    assert summary["total_jobs_found"] == 1

    # 2. Verify JCL Jobs manifest entries & artifacts
    jobs = manifest["jobs"]
    assert len(jobs) == 1
    job_entry = jobs[0]
    assert job_entry["job_name"] == "NIGHTLY"
    assert job_entry["steps_count"] == 2
    assert "ACCTREP" in job_entry["programs_executed"]
    assert "ACCTUPD" in job_entry["programs_executed"]

    # Verify generated JCL files on disk
    assert (out_dir / job_entry["artifacts"]["ir"]).exists()
    assert (out_dir / job_entry["artifacts"]["graph"]).exists()
    assert (out_dir / job_entry["artifacts"]["html"]).exists()
    assert (out_dir / job_entry["artifacts"]["source"]).exists()

    # 3. Verify JCL Standalone HTML content
    job_html = (out_dir / job_entry["artifacts"]["html"]).read_text(encoding="utf-8")
    assert "COBOLSCOPE JCL" in job_html
    assert "NIGHTLY" in job_html
    assert "STEP01" in job_html
    assert "STEP02" in job_html
    assert "BANK.PROD.CUSTOMER.MASTER" in job_html
    assert "BANK.DAILY.REPORT" in job_html
    assert "Open COBOL Program ACCTREP" in job_html

    # 4. Verify Portfolio Cross-Reference Linking
    portfolio = manifest.get("portfolio")
    assert portfolio is not None
    assert portfolio["summary"]["linked_programs"] == 2
    assert portfolio["summary"]["total_jobs"] == 1
    assert "BANK.DAILY.REPORT" in portfolio["lineage"]
    lineage_node = portfolio["lineage"]["BANK.DAILY.REPORT"]
    assert len(lineage_node["producers"]) == 1
    assert lineage_node["producers"][0]["program_id"] == "ACCTREP"
    assert len(lineage_node["consumers"]) == 1
    assert lineage_node["consumers"][0]["program_id"] == "ACCTUPD"

    # 5. Verify Program Bindings in manifest
    acctrep_meta = next(p for p in manifest["programs"] if p["program_id"] == "ACCTREP")
    assert len(acctrep_meta["jcl_invocations"]) == 1
    assert acctrep_meta["jcl_invocations"][0]["job"] == "NIGHTLY"
    assert acctrep_meta["jcl_invocations"][0]["step"] == "STEP01"
    assert len(acctrep_meta["file_mappings"]) == 2  # CUSTIN and REPOUT

    # 6. Verify COBOL Data Dictionary HTML includes Mainframe JCL Dataset Bindings
    acctrep_dict_html = (out_dir / "ACCTREP_dict.html").read_text(encoding="utf-8")
    assert "Mainframe JCL Dataset Bindings" in acctrep_dict_html
    assert "BANK.PROD.CUSTOMER.MASTER" in acctrep_dict_html
    assert "BANK.DAILY.REPORT" in acctrep_dict_html

    # 7. Verify Portal index.html
    portal_html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "JCL Jobs (1)" in portal_html
    assert "Programs (2)" in portal_html
    assert "btn-scope-jobs" in portal_html
    assert "switchScope('jobs')" in portal_html
