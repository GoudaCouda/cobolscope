"""
tests.test_jcl_parser
~~~~~~~~~~~~~~~~~~~~~

Unit tests for deterministic JCL parser, AST models, and caching runner.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
import pytest

from cobolscope.cache import CacheManager
from cobolscope.models.jcl import DatasetIOType, JclJobModel
from cobolscope.parser.jcl_parser import JclParser, parse_jcl_file
from cobolscope.parser.jcl_runner import parse_jcl, parse_jcl_batch


SAMPLE_JCL = """//CUSTJOB  JOB (ACCT999),'BANK OF Z - NIGHTLY',CLASS=A,MSGCLASS=X,NOTIFY=&SYSUID
//* ===============================================================
//* Nightly Customer Account Batch Cycle
//* ===============================================================
//STEP01   EXEC PGM=INQCUST,PARM='MODE=BATCH,LIMIT=5000',COND=(4,LT)
//STEPLIB  DD DSN=BANK.LOADLIB,DISP=SHR
//         DD DSN=SYS1.LINKLIB,DISP=SHR
//CUSTFILE DD DSN=BANK.PROD.CUSTOMER.VSAM,DISP=SHR
//REPORT   DD SYSOUT=*
//SYSIN    DD *
OPTION=FULL_AUDIT
REGION=EAST
/*
//*
//STEP02   EXEC PGM=UPDACC,COND=(0,NE,STEP01)
//ACCFILE  DD DSN=BANK.PROD.ACCOUNT.DATA,DISP=(MOD,KEEP,KEEP)
//TRANIN   DD DSN=&&DAILYTRAN,DISP=(OLD,PASS)
//AUDITOUT DD DSN=BANK.PROD.AUDIT.LOG,
//            DISP=(NEW,CATLG,DELETE),
//            UNIT=SYSDA,
//            SPACE=(CYL,(25,10),RLSE)
//DUMMYDD  DD DUMMY
//STEP03   EXEC PROC=CLEANUP,PARM='PURGE'
"""


def test_jcl_parser_job_card():
    parser = JclParser(SAMPLE_JCL, filename="CUSTJOB.jcl")
    job = parser.parse()

    assert job.job_name == "CUSTJOB"
    assert job.job_card.get("account") == "(ACCT999)"
    assert job.job_card.get("CLASS") == "A"
    assert job.job_card.get("MSGCLASS") == "X"
    assert job.source_file == "CUSTJOB.jcl"
    assert len(job.steps) == 3


def test_jcl_parser_steps():
    parser = JclParser(SAMPLE_JCL)
    job = parser.parse()

    s1 = job.get_step("STEP01")
    assert s1 is not None
    assert s1.name == "STEP01"
    assert s1.step_type == "PGM"
    assert s1.target == "INQCUST"
    assert s1.parm == "MODE=BATCH,LIMIT=5000"
    assert s1.cond == "(4,LT)"

    s2 = job.get_step("STEP02")
    assert s2 is not None
    assert s2.name == "STEP02"
    assert s2.step_type == "PGM"
    assert s2.target == "UPDACC"
    assert s2.cond == "(0,NE,STEP01)"

    s3 = job.get_step("STEP03")
    assert s3 is not None
    assert s3.name == "STEP03"
    assert s3.step_type == "PROC"
    assert s3.target == "CLEANUP"
    assert s3.parm == "PURGE"


def test_jcl_parser_dd_statements():
    parser = JclParser(SAMPLE_JCL)
    job = parser.parse()

    s1 = job.get_step("STEP01")
    assert s1 is not None

    # STEPLIB + concatenation
    steplib = s1.get_dd("STEPLIB")
    assert steplib is not None
    assert steplib.dsn == "BANK.LOADLIB"
    assert steplib.io_type == DatasetIOType.INPUT
    assert steplib.disp == ["SHR"]

    concat_dd = s1.dd_statements[1]
    assert concat_dd.is_concatenation is True
    assert concat_dd.dsn == "SYS1.LINKLIB"

    # CUSTFILE
    custfile = s1.get_dd("CUSTFILE")
    assert custfile is not None
    assert custfile.dsn == "BANK.PROD.CUSTOMER.VSAM"
    assert custfile.io_type == DatasetIOType.INPUT

    # SYSOUT
    report = s1.get_dd("REPORT")
    assert report is not None
    assert report.io_type == DatasetIOType.SYSOUT
    assert report.sysout == "*"

    # SYSIN inline data
    sysin = s1.get_dd("SYSIN")
    assert sysin is not None
    assert sysin.io_type == DatasetIOType.INLINE
    assert "OPTION=FULL_AUDIT" in (sysin.sysin_data or "")
    assert "REGION=EAST" in (sysin.sysin_data or "")

    # Step 2 DD statements
    s2 = job.get_step("STEP02")
    assert s2 is not None

    # MOD disposition -> INOUT
    accfile = s2.get_dd("ACCFILE")
    assert accfile is not None
    assert accfile.dsn == "BANK.PROD.ACCOUNT.DATA"
    assert accfile.io_type == DatasetIOType.INOUT
    assert accfile.disp == ["MOD", "KEEP", "KEEP"]

    # Temporary dataset
    tranin = s2.get_dd("TRANIN")
    assert tranin is not None
    assert tranin.dsn == "&&DAILYTRAN"
    assert tranin.io_type == DatasetIOType.TEMPORARY

    # Multi-line continuation DD
    auditout = s2.get_dd("AUDITOUT")
    assert auditout is not None
    assert auditout.dsn == "BANK.PROD.AUDIT.LOG"
    assert auditout.io_type == DatasetIOType.OUTPUT
    assert auditout.disp == ["NEW", "CATLG", "DELETE"]
    assert auditout.unit == "SYSDA"
    assert auditout.space == "(CYL,(25,10),RLSE)"

    # DUMMY dataset
    dummy = s2.get_dd("DUMMYDD")
    assert dummy is not None
    assert dummy.io_type == DatasetIOType.DUMMY


def test_jcl_serialization_roundtrip():
    parser = JclParser(SAMPLE_JCL, filename="SAMPLE.jcl")
    job = parser.parse()

    d = job.to_dict()
    assert isinstance(d, dict)
    assert d["job_name"] == "CUSTJOB"
    assert len(d["steps"]) == 3

    reconstituted = JclJobModel.from_dict(d)
    assert reconstituted.job_name == job.job_name
    assert len(reconstituted.steps) == len(job.steps)
    assert reconstituted.steps[0].target == "INQCUST"
    assert reconstituted.steps[1].dd_statements[0].io_type == DatasetIOType.INOUT


def test_jcl_runner_caching(tmp_path: Path):
    jcl_file = tmp_path / "TESTJOB.jcl"
    jcl_file.write_text(SAMPLE_JCL, encoding="utf-8")

    cache_dir = tmp_path / ".cache"
    cm = CacheManager(cache_dir=cache_dir, enabled=True)

    # First parse: writes to cache
    model1 = parse_jcl(jcl_file, cache_manager=cm)
    assert model1.job_name == "CUSTJOB"
    assert len(model1.steps) == 3

    # Verify CAS file was written
    cas_files = list((cache_dir / "jcl").glob("*.json"))
    assert len(cas_files) == 1

    # Second parse: should load from CAS file
    model2 = parse_jcl(jcl_file, cache_manager=cm)
    assert model2.job_name == model1.job_name
    assert len(model2.steps) == len(model1.steps)
    assert model2.steps[0].target == "INQCUST"


def test_jcl_runner_batch(tmp_path: Path):
    f1 = tmp_path / "JOB1.jcl"
    f2 = tmp_path / "JOB2.job"
    f1.write_text("//JOB1 JOB (1),'TEST'\n//STEP1 EXEC PGM=PROG1\n", encoding="utf-8")
    f2.write_text("//JOB2 JOB (2),'TEST'\n//STEP1 EXEC PGM=PROG2\n", encoding="utf-8")

    models = parse_jcl_batch([f1, f2])
    assert len(models) == 2
    assert str(f1.resolve()) in models
    assert str(f2.resolve()) in models
    assert models[str(f1.resolve())].job_name == "JOB1"
    assert models[str(f2.resolve())].job_name == "JOB2"


def test_jcl_multiline_parm_continuation_across_comments():
    """Tests the exact user scenario: unclosed string quote continued across intervening comments."""
    jcl_text = """//TESTJOB JOB (ACCT1),'QUOTE TEST'
//STEP1   EXEC PGM=TESTPGM,
//parm = 'tesitn g shmn test test tst
//* this is a comment to check on the parm
//        now end the parm'
//DD1     DD DISP=SHR,DSN=TEST.FILE
"""
    job = JclParser(jcl_text, filename="TESTJOB.jcl").parse()
    assert job.job_name == "TESTJOB"
    assert len(job.steps) == 1

    s1 = job.steps[0]
    assert s1.name == "STEP1"
    assert s1.target == "TESTPGM"
    # Verify parameter has combined text across comment line
    assert s1.parm == "tesitn g shmn test test tst now end the parm"
    # Verify the comment was preserved
    assert any("this is a comment to check on the parm" in c for c in s1.comments)


def test_jcl_disp_3tuple_scratch_delete_and_output():
    """Tests the 3-positional DISP evaluation distinguishing SCRATCH, DELETE, and OUTPUT."""
    jcl_text = """//DISPJOB JOB (ACCT2),'DISP TEST'
//STEP1   EXEC PGM=IEFBR14
//SCRATCH1 DD DSN=TEMP.WORK.FILE,DISP=(NEW,DELETE)
//SCRATCH2 DD DSN=TEMP.SORTWK,DISP=(,DELETE)
//DELETE1  DD DSN=OLD.DATASET.DEL,DISP=(OLD,DELETE)
//DELETE2  DD DSN=SHR.DATASET.DEL,DISP=(SHR,DELETE)
//OUTPUT1  DD DSN=PROD.NEW.CATLG,DISP=(NEW,CATLG,DELETE)
//OUTPUT2  DD DSN=PROD.NEW.DEFAULT,DISP=(,CATLG)
//INOUT1   DD DSN=PROD.MOD.DATA,DISP=MOD
//INPUT1   DD DSN=PROD.SHR.DATA,DISP=SHR
"""
    job = JclParser(jcl_text).parse()
    step = job.steps[0]

    sc1 = step.get_dd("SCRATCH1")
    assert sc1 is not None and sc1.io_type == DatasetIOType.SCRATCH

    sc2 = step.get_dd("SCRATCH2")
    assert sc2 is not None and sc2.io_type == DatasetIOType.SCRATCH

    del1 = step.get_dd("DELETE1")
    assert del1 is not None and del1.io_type == DatasetIOType.DELETE

    del2 = step.get_dd("DELETE2")
    assert del2 is not None and del2.io_type == DatasetIOType.DELETE

    out1 = step.get_dd("OUTPUT1")
    assert out1 is not None and out1.io_type == DatasetIOType.OUTPUT

    out2 = step.get_dd("OUTPUT2")
    assert out2 is not None and out2.io_type == DatasetIOType.OUTPUT

    mod1 = step.get_dd("INOUT1")
    assert mod1 is not None and mod1.io_type == DatasetIOType.INOUT

    inp1 = step.get_dd("INPUT1")
    assert inp1 is not None and inp1.io_type == DatasetIOType.INPUT


def test_jcl_tso_ikjeft01_systsin_resolution():
    """Tests resolving actual COBOL programs and DB2 plans executed under TSO IKJEFT01."""
    jcl_text = """//DB2JOB   JOB (DB2ACCT),'TSO RUN'
//STEPDB2  EXEC PGM=IKJEFT01
//STEPLIB  DD DISP=SHR,DSN=DSN120.SDSNLOAD
//         DD DISP=SHR,DSN=PROD.LOADLIB
//SYSTSPRT DD SYSOUT=*
//SYSTSIN  DD *
  DSN SYSTEM(DB2P)
  RUN PROGRAM(COBDB2) PLAN(PLAN100)
  END
/*
//STEPCALL EXEC PGM=IKJEFT1A
//SYSTSIN  DD *
  CALL *(COBCALL)
/*
"""
    job = JclParser(jcl_text).parse()
    assert len(job.steps) == 2

    s1 = job.steps[0]
    assert s1.target == "IKJEFT01"
    assert s1.actual_program == "COBDB2"
    assert s1.db2_plan == "PLAN100"
    assert "DSN120.SDSNLOAD" in s1.steplib
    assert "PROD.LOADLIB" in s1.steplib

    s2 = job.steps[1]
    assert s2.target == "IKJEFT1A"
    assert s2.actual_program == "COBCALL"


def test_jcl_mapa_testdata_suite():
    """Tests parsing real-world JCL files from the mapa repository test suite."""
    mapa_testdata_dir = Path("C:/Users/austi/.cache/mapa/jcl/testdata")
    if not mapa_testdata_dir.is_dir():
        pytest.skip("mapa testdata directory not present")

    sample_tests = ["test0001.jcl", "test0004.jcl", "test0009.jcl", "test0010.jcl"]
    for test_file in sample_tests:
        p = mapa_testdata_dir / test_file
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="replace")
            job = JclParser(text, filename=test_file).parse()
            assert job is not None
            assert job.job_name != ""
            assert isinstance(job.steps, list)

