"""
tests.test_jcl_temporary_datasets
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Rigorous TDD test suite verifying temporary dataset lifecycle,
context-aware direction resolution across steps, Cytoscape graph
handoff linking, and portfolio lineage.
"""

from __future__ import annotations

import pytest

from cobolscope.models.jcl import DatasetIOType, JclDdStatementNode
from cobolscope.parser.jcl_parser import JclParser


def test_jcl_dd_statement_node_effective_direction_and_temporary_flag():
    """
    Verifies Seam 1: JclDdStatementNode properly reports `effective_direction`
    and `is_temporary` while maintaining backward-compatible `io_type`.
    """
    # 1. Producer: DISP=(NEW,PASS)
    dd_prod = JclDdStatementNode(
        dd_name="OUTFILE",
        dsn="&&TEMPFILE",
        disp=["NEW", "PASS"],
        io_type=DatasetIOType.TEMPORARY,
        is_temporary=True,
    )
    assert dd_prod.is_temporary is True
    assert dd_prod.io_type == DatasetIOType.TEMPORARY
    assert dd_prod.effective_direction == DatasetIOType.OUTPUT

    # 2. Consumer: DISP=(OLD,DELETE)
    dd_cons = JclDdStatementNode(
        dd_name="INFILE",
        dsn="&&TEMPFILE",
        disp=["OLD", "DELETE"],
        io_type=DatasetIOType.TEMPORARY,
        is_temporary=True,
    )
    assert dd_cons.is_temporary is True
    assert dd_cons.io_type == DatasetIOType.TEMPORARY
    assert dd_cons.effective_direction == DatasetIOType.INPUT

    # 3. Consumer: DISP=SHR on passed temp
    dd_shr = JclDdStatementNode(
        dd_name="INFILE",
        dsn="&&TEMPFILE",
        disp=["SHR"],
        io_type=DatasetIOType.INPUT,
        is_temporary=True,
    )
    assert dd_shr.is_temporary is True
    assert dd_shr.effective_direction == DatasetIOType.INPUT

    # 4. Appender: DISP=(MOD,PASS)
    dd_mod = JclDdStatementNode(
        dd_name="APPFILE",
        dsn="&&TEMPFILE",
        disp=["MOD", "PASS"],
        io_type=DatasetIOType.TEMPORARY,
        is_temporary=True,
    )
    assert dd_mod.is_temporary is True
    assert dd_mod.effective_direction == DatasetIOType.INOUT

    # 5. Non-temporary normal dataset
    dd_perm = JclDdStatementNode(
        dd_name="MASTOUT",
        dsn="PROD.MASTER.FILE",
        disp=["NEW", "CATLG"],
        io_type=DatasetIOType.OUTPUT,
        is_temporary=False,
    )
    assert dd_perm.is_temporary is False
    assert dd_perm.io_type == DatasetIOType.OUTPUT
    assert dd_perm.effective_direction == DatasetIOType.OUTPUT


def test_jcl_parser_context_aware_temporary_passing():
    """
    Verifies Seam 2: JclParser maintains job pipeline context for passed datasets.
    Downstream references to an active passed dataset with omitted or partial DISP
    resolve as consumers (INPUT).
    """
    jcl_source = """//TESTPASS JOB (ACCT),'PIPELINE-PASS',CLASS=A
//STEP01   EXEC PGM=PROGA
//TEMPOUT  DD DSN=&&WORKDATA,DISP=(NEW,PASS),UNIT=SYSDA,SPACE=(CYL,(1,1))
//STEP02   EXEC PGM=PROGB
//TEMPIN   DD DSN=&&WORKDATA,DISP=(OLD,DELETE)
//STEP03   EXEC PGM=PROGC
//PASSOUT  DD DSN=FIN.MONTHLY.STAGE,DISP=(NEW,PASS),UNIT=SYSDA
//STEP04   EXEC PGM=PROGD
//PASSIN   DD DSN=FIN.MONTHLY.STAGE
"""
    job = JclParser(jcl_source).parse()
    assert len(job.steps) == 4

    # Step 1: Producer of &&WORKDATA
    s1 = job.get_step("STEP01")
    assert s1 is not None
    s1_dd = s1.get_dd("TEMPOUT")
    assert s1_dd is not None
    assert s1_dd.dsn == "&&WORKDATA"
    assert s1_dd.is_temporary is True
    assert s1_dd.effective_direction == DatasetIOType.OUTPUT

    # Step 2: Consumer of &&WORKDATA
    s2 = job.get_step("STEP02")
    assert s2 is not None
    s2_dd = s2.get_dd("TEMPIN")
    assert s2_dd is not None
    assert s2_dd.dsn == "&&WORKDATA"
    assert s2_dd.is_temporary is True
    assert s2_dd.effective_direction == DatasetIOType.INPUT

    # Step 3: Producer of permanent-named passed dataset FIN.MONTHLY.STAGE
    s3 = job.get_step("STEP03")
    assert s3 is not None
    s3_dd = s3.get_dd("PASSOUT")
    assert s3_dd is not None
    assert s3_dd.dsn == "FIN.MONTHLY.STAGE"
    assert s3_dd.is_temporary is True
    assert s3_dd.effective_direction == DatasetIOType.OUTPUT

    # Step 4: Consumer with omitted DISP referencing active passed dataset
    s4 = job.get_step("STEP04")
    assert s4 is not None
    s4_dd = s4.get_dd("PASSIN")
    assert s4_dd is not None
    assert s4_dd.dsn == "FIN.MONTHLY.STAGE"
    assert s4_dd.is_temporary is True
    assert s4_dd.effective_direction == DatasetIOType.INPUT


def test_jcl_graph_temporary_dataset_handoff_linking():
    """
    Verifies Seam 3: render_jcl_cytoscape_elements correctly links producer and consumer
    steps via temporary passed dataset nodes with amber dataflow edges, while excluding
    intra-step scratches.
    """
    from cobolscope.graph.jcl_graph import render_jcl_cytoscape_elements

    jcl_source = """//FLOWJOB  JOB (ACCT),'TEMP-FLOW',CLASS=A
//STEP01   EXEC PGM=EXTRACT
//OUTTEMP  DD DSN=&&PIPEWORK,DISP=(NEW,PASS),UNIT=SYSDA,SPACE=(CYL,(2,1))
//SCROK    DD DSN=&&INTERNAL,DISP=(NEW,DELETE),UNIT=SYSDA
//STEP02   EXEC PGM=TRANSFORM
//INTEMP   DD DSN=&&PIPEWORK,DISP=(OLD,DELETE)
"""
    job = JclParser(jcl_source).parse()
    elements = render_jcl_cytoscape_elements(job)

    # 1. Dataset Nodes
    dsn_nodes = [e for e in elements if e["data"].get("type") == "dataset"]
    # Only &&PIPEWORK should exist as a dataset node; &&INTERNAL scratch must be excluded
    dsn_names = [e["data"]["dsn"] for e in dsn_nodes]
    assert dsn_names == ["&&PIPEWORK"]

    temp_node = dsn_nodes[0]
    assert temp_node["data"]["id"] == "dsn___PIPEWORK"
    assert temp_node["data"]["is_temp"] is True
    assert temp_node["data"]["is_handoff"] is True
    assert "jcl-dsn-temp" in temp_node["classes"]

    # 2. Edges
    write_edges = [e for e in elements if e["data"].get("type") == "data_write"]
    read_edges = [e for e in elements if e["data"].get("type") == "data_read"]

    assert len(write_edges) == 1
    w_edge = write_edges[0]
    assert w_edge["data"]["source"] == "step_FLOWJOB_STEP01"
    assert w_edge["data"]["target"] == "dsn___PIPEWORK"
    assert "jcl-data-edge-temp" in w_edge["classes"]

    assert len(read_edges) == 1
    r_edge = read_edges[0]
    assert r_edge["data"]["source"] == "dsn___PIPEWORK"
    assert r_edge["data"]["target"] == "step_FLOWJOB_STEP02"
    assert "jcl-data-edge-temp" in r_edge["classes"]


def test_portfolio_linker_temporary_dataset_producers_and_consumers():
    """
    Verifies Seam 4: link_portfolio records producer and consumer references
    on temporary passed datasets in dataset lineage.
    """
    from cobolscope.portfolio.linker import link_portfolio

    jcl_source = """//LINKJOB  JOB (ACCT),'TEMP-LINK',CLASS=A
//STEP01   EXEC PGM=PROGA
//OUTDD    DD DSN=&&SHARED,DISP=(NEW,PASS),UNIT=SYSDA,SPACE=(CYL,(1,1))
//STEP02   EXEC PGM=PROGB
//INDD     DD DSN=&&SHARED,DISP=(OLD,DELETE)
"""
    job = JclParser(jcl_source).parse()
    portfolio = link_portfolio(jobs=[job], programs=[])

    assert "&&SHARED" in portfolio.lineage
    node = portfolio.lineage["&&SHARED"]
    assert node.is_temporary is True

    # Exactly 1 producer (STEP01) and 1 consumer (STEP02)
    assert len(node.producers) == 1
    assert node.producers[0].step_name == "STEP01"
    assert node.producers[0].dd_name == "OUTDD"

    assert len(node.consumers) == 1
    assert node.consumers[0].step_name == "STEP02"
    assert node.consumers[0].dd_name == "INDD"



