"""
tests.test_portfolio_linker
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Unit and integration tests for Mainframe Cross-Reference Linker and JCL Graph generator.
"""

from __future__ import annotations

import pytest

from cobolscope.graph.jcl_graph import render_jcl_cytoscape_elements, render_jcl_graph_json
from cobolscope.models import (
    DataDictionary,
    FileControlEntry,
    DatasetIOType,
    JclJobModel,
    ProgramModel,
)
from cobolscope.parser.jcl_parser import JclParser
from cobolscope.portfolio.linker import clean_assign_to, link_portfolio


def test_clean_assign_to():
    assert clean_assign_to("UT-S-INPUT01") == "INPUT01"
    assert clean_assign_to("DA-I-CUSTMST") == "CUSTMST"
    assert clean_assign_to("SQ-R-REPFIL") == "REPFIL"
    assert clean_assign_to("'CUST.DAT'") == "CUST.DAT"
    assert clean_assign_to('"SYSIN"') == "SYSIN"
    assert clean_assign_to("SIMPLE") == "SIMPLE"
    assert clean_assign_to("") == ""
    assert clean_assign_to(None) == ""


def test_portfolio_cross_reference_linking():
    # 1. Create mock COBOL programs with FileControl entries
    p1 = ProgramModel(
        program_id="PROGA",
        data_dictionary=DataDictionary(
            file_controls=[
                FileControlEntry(select_name="CUST-IN", assign_to="UT-S-INPUTDD"),
                FileControlEntry(select_name="REP-OUT", assign_to="REPDD"),
            ]
        ),
    )
    p2 = ProgramModel(
        program_id="PROGB",
        data_dictionary=DataDictionary(
            file_controls=[
                FileControlEntry(select_name="AUDIT-LOG", assign_to="AUDITDD"),
            ]
        ),
    )

    # 2. Create JCL Job that calls PROGA and PROGB
    jcl_source = """//NIGHTLY JOB (1234),'CYCLE',CLASS=A
//STEP01  EXEC PGM=PROGA,PARM='RUN1'
//INPUTDD DD DSN=BANK.CUSTOMER.MASTER,DISP=SHR
//REPDD   DD DSN=BANK.DAILY.REPORT,DISP=(NEW,CATLG)
//STEP02  EXEC PGM=PROGB
//AUDITDD DD DSN=BANK.DAILY.REPORT,DISP=SHR
//STEP03  EXEC PGM=UNKNOWNPGM
//SYSUT1  DD DSN=BANK.ARCHIVE.FILE,DISP=(NEW,CATLG)
"""
    job = JclParser(jcl_source).parse()

    # 3. Link portfolio
    portfolio = link_portfolio([p1, p2], [job])

    assert portfolio.summary.total_jobs == 1
    assert portfolio.summary.total_steps == 3
    assert portfolio.summary.total_programs == 2
    assert portfolio.summary.linked_programs == 2
    assert portfolio.summary.total_datasets == 3  # MASTER, REPORT, ARCHIVE

    # Check PROGA bindings
    p1_jobs = portfolio.get_program_jobs("PROGA")
    assert len(p1_jobs) == 1
    assert p1_jobs[0]["job"] == "NIGHTLY"
    assert p1_jobs[0]["step"] == "STEP01"
    assert p1_jobs[0]["parm"] == "RUN1"

    p1_datasets = portfolio.get_program_datasets("PROGA")
    assert len(p1_datasets) == 2
    select_map = {m.select_name: m for m in p1_datasets}
    assert "CUST-IN" in select_map
    assert select_map["CUST-IN"].dd_name == "INPUTDD"
    assert select_map["CUST-IN"].dsn == "BANK.CUSTOMER.MASTER"
    assert select_map["CUST-IN"].io_type == DatasetIOType.INPUT

    assert "REP-OUT" in select_map
    assert select_map["REP-OUT"].dd_name == "REPDD"
    assert select_map["REP-OUT"].dsn == "BANK.DAILY.REPORT"
    assert select_map["REP-OUT"].io_type == DatasetIOType.OUTPUT

    # Check Dataset Lineage (PROGA produces BANK.DAILY.REPORT, PROGB consumes it)
    assert "BANK.DAILY.REPORT" in portfolio.lineage
    rep_node = portfolio.lineage["BANK.DAILY.REPORT"]
    assert len(rep_node.producers) == 1
    assert rep_node.producers[0].program_id == "PROGA"
    assert rep_node.producers[0].step_name == "STEP01"

    assert len(rep_node.consumers) == 1
    assert rep_node.consumers[0].program_id == "PROGB"
    assert rep_node.consumers[0].step_name == "STEP02"


def test_jcl_graph_elements():
    jcl_source = """//TESTJOB JOB (1),'TEST'
//STEP1   EXEC PGM=PROG1
//INFILE  DD DSN=DATA.IN,DISP=SHR
//OUTFILE DD DSN=DATA.OUT,DISP=(NEW,CATLG)
//STEP2   EXEC PGM=PROG2
//INFILE  DD DSN=DATA.OUT,DISP=SHR
"""
    job = JclParser(jcl_source).parse()
    elements = render_jcl_cytoscape_elements(job)

    assert len(elements) > 0
    # Container node
    container = next((el for el in elements if el["data"].get("type") == "job_container"), None)
    assert container is not None
    assert container["data"]["id"] == "job_TESTJOB"

    # Step nodes
    steps = [el for el in elements if el["data"].get("type") == "step"]
    assert len(steps) == 2
    assert steps[0]["data"]["step_name"] == "STEP1"
    assert steps[1]["data"]["step_name"] == "STEP2"

    # Step sequential flow edge
    flow_edge = next((el for el in elements if el["data"].get("type") == "step_flow"), None)
    assert flow_edge is not None
    assert flow_edge["data"]["source"] == "step_TESTJOB_STEP1"
    assert flow_edge["data"]["target"] == "step_TESTJOB_STEP2"

    # Dataset nodes: By default (only_handoff_datasets=True), DATA.OUT is a pipeline handoff
    # while DATA.IN is an external read embedded directly in STEP1's card metadata
    dataset_nodes = [el for el in elements if el["data"].get("type") == "dataset"]
    assert len(dataset_nodes) == 1
    assert dataset_nodes[0]["data"]["dsn"] == "DATA.OUT"

    # When all datasets requested, both DATA.IN and DATA.OUT are rendered
    all_elements = render_jcl_cytoscape_elements(job, only_handoff_datasets=False)
    all_dataset_nodes = [el for el in all_elements if el["data"].get("type") == "dataset"]
    assert len(all_dataset_nodes) == 2
    dsn_ids = {d["data"]["dsn"] for d in all_dataset_nodes}
    assert "DATA.IN" in dsn_ids
    assert "DATA.OUT" in dsn_ids

    # I/O edges: STEP1 writes DATA.OUT, STEP2 reads DATA.OUT
    write_edges = [el for el in elements if el["data"].get("type") == "data_write"]
    read_edges = [el for el in elements if el["data"].get("type") == "data_read"]
    assert len(write_edges) == 1
    assert len(read_edges) == 1

    # JSON export
    json_str = render_jcl_graph_json(job)
    assert "job_TESTJOB" in json_str


def test_portfolio_tso_linking_and_scratch_filter():
    """Verifies IKJEFT01 SYSTSIN RUN PROGRAM links to COBOL and SCRATCH datasets are excluded from lineage."""
    p1 = ProgramModel(
        program_id="COBDB2",
        data_dictionary=DataDictionary(
            file_controls=[
                FileControlEntry(select_name="OUTPUT-FILE", assign_to="OUTDD"),
            ]
        ),
    )

    jcl_source = """//DB2BATCH JOB (9999),'DB2 CYCLE'
//STEP01   EXEC PGM=IKJEFT01
//SYSTSIN  DD *
  DSN SYSTEM(DB2P)
  RUN PROGRAM(COBDB2) PLAN(PLAN01)
  END
/*
//OUTDD    DD DSN=BANK.DB2.REPORT,DISP=(NEW,CATLG)
//SORTWK01 DD DSN=TEMP.SORTWK01,DISP=(NEW,DELETE)
"""
    job = JclParser(jcl_source).parse()
    portfolio = link_portfolio([p1], [job])

    assert portfolio.summary.linked_programs == 1
    p1_jobs = portfolio.get_program_jobs("COBDB2")
    assert len(p1_jobs) == 1
    assert p1_jobs[0]["job"] == "DB2BATCH"
    assert p1_jobs[0]["step"] == "STEP01"

    # Lineage: BANK.DB2.REPORT should be present, but TEMP.SORTWK01 (SCRATCH) should NOT be in lineage
    assert "BANK.DB2.REPORT" in portfolio.lineage
    assert "TEMP.SORTWK01" not in portfolio.lineage

