"""
tests.test_synthetic_complex_jcl
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Comprehensive test suite verifying parser robustness, graph generation,
and UI HTML rendering on synthetic complex JCL pipelines ranging from
3 to 20 steps with varied mainframe semantics.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from cobolscope.graph.jcl_graph import render_jcl_cytoscape_elements, render_jcl_html
from cobolscope.models import DatasetIOType
from cobolscope.parser.jcl_parser import JclParser, parse_jcl_file


FIXTURES_JCL_DIR = Path(__file__).parent / "fixtures" / "jcl"


def test_synthetic_billcl01_3step_parser_and_graph():
    """Verifies BILLCL01 (3 steps) parsing, continuation across comments, and Cytoscape/HTML UI."""
    jcl_file = FIXTURES_JCL_DIR / "BILLCL01_3step.jcl"
    assert jcl_file.is_file(), f"Missing fixture: {jcl_file}"

    job = parse_jcl_file(jcl_file)
    assert job.job_name == "BILLCL01"
    assert len(job.steps) == 3

    # Check joblib
    assert len(job.joblib) >= 2
    assert "SYS1.LINKLIB" in job.joblib
    assert "FIN.PROD.LOADLIB" in job.joblib

    # Step 1: IEFBR14 with DELETE and SCRATCH
    s1 = job.get_step("S01INIT")
    assert s1 is not None
    assert s1.target == "IEFBR14"
    del_dd = s1.get_dd("DELOLD")
    assert del_dd is not None and del_dd.io_type == DatasetIOType.DELETE
    swk_dd = s1.get_dd("SORTWK01")
    assert swk_dd is not None and swk_dd.io_type == DatasetIOType.SCRATCH

    # Step 2: Multi-line PARM spanning comment
    s2 = job.get_step("S02BILL")
    assert s2 is not None
    assert s2.target == "INQCUST"
    assert s2.parm == "MODE=BATCH,CYCLE=DAILY,REGION=NORTH, ACCOUNT-AUDIT=FULL"
    assert len(s2.steplib) >= 2
    assert "FIN.PROD.LOADLIB" in s2.steplib
    assert "FIN.TEST.LOADLIB" in s2.steplib
    assert s2.get_dd("EXTRACT").io_type == DatasetIOType.OUTPUT
    assert s2.get_dd("REPORT").io_type == DatasetIOType.SYSOUT
    assert "OPTION=STRICT_CHECK" in (s2.get_dd("SYSIN").sysin_data or "")

    # Step 3: Archive with condition
    s3 = job.get_step("S03ARCH")
    assert s3 is not None
    assert s3.target == "UPDACC"
    assert s3.cond == "(4,LT,S02BILL)"
    assert s3.get_dd("ACCTIN").io_type == DatasetIOType.INPUT

    # Graph and UI HTML generation
    elements = render_jcl_cytoscape_elements(job)
    assert len(elements) > 0
    # Step nodes
    step_elements = [e for e in elements if e["data"].get("type") == "step"]
    assert len(step_elements) == 3

    # Verify SCRATCH file was excluded from graph dataset nodes
    dsn_elements = [e for e in elements if e["data"].get("type") == "dataset"]
    dsn_names = [e["data"]["dsn"] for e in dsn_elements]
    assert "&&SWK01" not in dsn_names

    # UI HTML rendering
    html = render_jcl_html(job, manifest_program_ids=["INQCUST", "UPDACC"])
    assert "BILLCL01" in html
    assert "cytoscape" in html
    assert "S01INIT" in html
    assert "S02BILL" in html
    assert "S03ARCH" in html
    assert "INQCUST" in html


def test_synthetic_eomp7001_7step_parser_and_graph():
    """Verifies EOMP7001 (7 steps) with IDCAMS, IKJEFT01 DB2 RUN, SORT scratch, and PROCs."""
    jcl_file = FIXTURES_JCL_DIR / "EOMP7001_7step.jcl"
    assert jcl_file.is_file(), f"Missing fixture: {jcl_file}"

    job = parse_jcl_file(jcl_file)
    assert job.job_name == "EOMP7001"
    assert len(job.steps) == 7

    # Step 1: IDCAMS
    s1 = job.steps[0]
    assert s1.name == "STEP01CL"
    assert s1.target == "IDCAMS"
    assert "DELETE FIN.GL.MONTHLY.RAW.WORK" in (s1.get_dd("SYSIN").sysin_data or "")

    # Step 2: TSO IKJEFT01 DB2 RUN
    s2 = job.steps[1]
    assert s2.name == "STEP02DB"
    assert s2.target == "IKJEFT01"
    assert s2.actual_program == "DBCRFUN"
    assert s2.db2_plan == "GLPLAN01"
    assert s2.get_dd("GLRAWOUT").io_type == DatasetIOType.OUTPUT

    # Step 3: DFSORT with multiple scratch work files and pass dataset
    s3 = job.steps[2]
    assert s3.name == "STEP03ST"
    assert s3.target == "SORT"
    assert s3.cond == "(0,NE,STEP02DB)"
    assert s3.get_dd("SORTOUT").io_type == DatasetIOType.TEMPORARY
    for wk in ["SORTWK01", "SORTWK02", "SORTWK03"]:
        assert s3.get_dd(wk).io_type == DatasetIOType.SCRATCH

    # Step 6: PROC invocation
    s6 = job.steps[5]
    assert s6.name == "STEP06PR"
    assert s6.step_type == "PROC"
    assert s6.target == "PRCAUDIT"

    # Step 7: Backup with COND=EVEN
    s7 = job.steps[6]
    assert s7.name == "STEP07BK"
    assert s7.cond == "EVEN"

    # Graph elements & UI HTML
    elements = render_jcl_cytoscape_elements(job)
    step_elements = [e for e in elements if e["data"].get("type") == "step"]
    assert len(step_elements) == 7

    # Check that TSO resolved actual_program is reflected in label
    s2_el = next(e for e in step_elements if e["data"]["step_name"] == "STEP02DB")
    assert "DBCRFUN" in s2_el["data"]["label"]

    html = render_jcl_html(job, manifest_program_ids=["DBCRFUN", "UPDACC"])
    assert "EOMP7001" in html
    assert "DBCRFUN" in html
    assert "STEP07BK" in html


def test_synthetic_bnkcyc20_20step_benchmark_pipeline():
    """Verifies BNKCYC20 (20 steps) enterprise core banking benchmark pipeline."""
    jcl_file = FIXTURES_JCL_DIR / "BNKCYC20_20step.jcl"
    assert jcl_file.is_file(), f"Missing fixture: {jcl_file}"

    job = parse_jcl_file(jcl_file)
    assert job.job_name == "BNKCYC20"
    assert len(job.steps) == 20

    # Validate step sequences & programs
    step_names = [s.name for s in job.steps]
    assert step_names[0] == "ST01INIT"
    assert step_names[9] == "ST10BRNC"
    assert step_names[19] == "ST20DONE"

    # Step 2: TSO CALL BNK1TFN
    s2 = job.get_step("ST02FEED")
    assert s2.target == "IKJEFT01"
    assert s2.actual_program == "BNK1TFN"

    # Step 7: TSO DSN RUN DBCRFUN
    s7 = job.get_step("ST07DB2P")
    assert s7.target == "IKJEFT1A"
    assert s7.actual_program == "DBCRFUN"
    assert s7.db2_plan == "BNKPLAN01"

    # Step 5: Multi-line continued parm
    s5 = job.get_step("ST05CUST")
    assert s5.parm == "MODE=ENRICH,LOOKUP=PRIMARY, VALIDATE-POSTAL=STRICT"

    # Step 6: PROC invocation
    s6 = job.get_step("ST06RISK")
    assert s6.step_type == "PROC"
    assert s6.target == "CRDTAGY1"

    # Check 20-step Graph & UI rendering
    elements = render_jcl_cytoscape_elements(job)
    step_elements = [e for e in elements if e["data"].get("type") == "step"]
    assert len(step_elements) == 20

    # Sequential flow edges between 20 steps (19 edges)
    flow_edges = [e for e in elements if e["data"].get("type") == "step_flow"]
    assert len(flow_edges) == 19

    # Generate full standalone UI HTML
    html = render_jcl_html(
        job,
        manifest_program_ids=[
            "BNK1TFN", "INQTRAND", "INQCUST", "DBCRFUN", "UPDACC",
            "INQACCCU", "XFRFUN", "CRDTAGY2", "BNK1UAC", "BNK1CCS",
            "BNK1CRA", "BNK1CCA", "INQACC", "BNKMENU"
        ]
    )
    assert len(html) > 5000
    assert "BNKCYC20" in html
    assert "ST20DONE" in html
    assert "ST01INIT" in html


def test_synthetic_amlchk12_12step_pipeline():
    """Verifies AMLCHK12 (12 steps) fan-in merge, OFAC sanction, and legal hold pipeline."""
    jcl_file = FIXTURES_JCL_DIR / "AMLCHK12_12step.jcl"
    assert jcl_file.is_file(), f"Missing fixture: {jcl_file}"

    job = parse_jcl_file(jcl_file)
    assert job.job_name == "AMLCHK12"
    assert len(job.steps) == 12

    # Step 4: SORT Merge step with multiple inputs
    s4 = job.get_step("S04MRGE")
    assert s4.target == "SORT"
    assert len(s4.dd_statements) >= 3
    # SORTIN concatenation check
    sort_dds = [dd for dd in s4.dd_statements if dd.dd_name == "SORTIN" or dd.is_concatenation]
    assert len(sort_dds) == 2
    assert s4.get_dd("SORTOUT").io_type == DatasetIOType.OUTPUT

    # Step 6: TSO IKJEFT01 with CRECUST
    s6 = job.get_step("S06RISK")
    assert s6.target == "IKJEFT01"
    assert s6.actual_program == "CRECUST"
    assert s6.db2_plan == "AMLPLAN1"

    # Step 10: Legal hold with UPDACC
    s10 = job.get_step("S10HOLD")
    assert s10.target == "UPDACC"
    assert s10.get_dd("ACCMAST").io_type == DatasetIOType.INOUT

    # Graph and UI verification
    elements = render_jcl_cytoscape_elements(job)
    step_elements = [e for e in elements if e["data"].get("type") == "step"]
    assert len(step_elements) == 12

    html = render_jcl_html(job, manifest_program_ids=["XFRFUN", "BNK1TFN", "CRECUST", "UPDACC"])
    assert "AMLCHK12" in html
    assert "CRECUST" in html
    assert "S12DONE" in html
