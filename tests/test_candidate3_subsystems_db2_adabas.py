"""
tests.test_candidate3_subsystems_db2_adabas
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

End-to-end behavioral verification for Candidate 3:
- EXEC SQL INCLUDE <MEMBER> preprocessor expansion preserving source line maps
- DATA DIVISION sqlDeclarations (DECLARE TABLE, DECLARE CURSOR)
- DB2 SELECT / FETCH [FROM] / INSERT / UPDATE / DELETE + host-variable & null-indicator binding
- Adabas CALL 'ADABAS' Control Block (FNR/CMD/RSP), Format Buffer (with nX skip), Search/Value Buffer
- Uniform DataStoreAccess & PortfolioModel.trace_datastore_lineage() across DB2 and Adabas
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cobolscope.cache import IR_SCHEMA_VERSION
from cobolscope.models import ProgramModel
from cobolscope.parser import parse
from cobolscope.portfolio import link_portfolio


DCLGEN_CUST = """\
           EXEC SQL DECLARE BANK.CUSTOMER TABLE
              ( CUST_ID   CHAR(8) NOT NULL,
                CUST_NAME CHAR(20),
                CUST_BAL  DECIMAL(9, 2),
                OPEN_DATE DATE )
           END-EXEC.
       01  DCLCUST.
           10 HV-CUST-ID    PIC X(8).
           10 HV-CUST-NAME  PIC X(15).
           10 HV-CUST-BAL   PIC S9(7)V99 COMP-3.
           10 HV-OPEN-DATE  PIC X(10).
"""

SYNTH_DB2_PGM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. CUSTSQL.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
           EXEC SQL INCLUDE DCLCUST END-EXEC.
       01  WS-BAL-IND       PIC S9(4) COMP.
       01  WS-KEY-ID        PIC X(8) VALUE 'C0000001'.
       PROCEDURE DIVISION.
       QUERY-PARA.
           EXEC SQL
               SELECT C.CUST_NAME, C.CUST_BAL, C.OPEN_DATE
               INTO :HV-CUST-NAME,
                    :HV-CUST-BAL:WS-BAL-IND,
                    :HV-OPEN-DATE
               FROM BANK.CUSTOMER C
               WHERE C.CUST_ID = :WS-KEY-ID
           END-EXEC.
           STOP RUN.
"""

ADABAS_PRODUCER_PGM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. ADAPROD.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  ADABAS-CB.
           05 CB-TYPE       PIC X(2)  VALUE '  '.
           05 CB-CMD        PIC X(2)  VALUE '  '.
           05 CB-CID        PIC X(4)  VALUE SPACES.
           05 CB-FNR        PIC 9(2)  VALUE 12.
           05 CB-RSP        PIC 9(2)  VALUE 0.
       01  WS-FB            PIC X(30) VALUE 'AA,8,A,AB,4,P,2X,AC,6,A.'.
       01  WS-RB.
           05 RB-CUST-ID    PIC X(8).
           05 RB-BALANCE    PIC S9(7) COMP-3.
           05 FILLER        PIC X(2).
           05 RB-BRANCH     PIC X(6).
       PROCEDURE DIVISION.
       STORE-PARA.
           MOVE 'N1' TO CB-CMD.
           MOVE 'C1000001' TO RB-CUST-ID.
           MOVE 'NYC001' TO RB-BRANCH.
           CALL 'ADABAS' USING ADABAS-CB, WS-FB, WS-RB.
           STOP RUN.
"""

ADABAS_CONSUMER_PGM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. ADACONS.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  ADABAS-CB.
           05 CB-TYPE       PIC X(2)  VALUE '  '.
           05 CB-CMD        PIC X(2)  VALUE 'L1'.
           05 CB-CID        PIC X(4)  VALUE SPACES.
           05 CB-FNR        PIC 9(2)  VALUE 12.
           05 CB-RSP        PIC 9(2)  VALUE 0.
       01  WS-FB            PIC X(30) VALUE 'AA,8,A,AB,4,P,2X,AC,6,A.'.
       01  WS-RB.
           05 RD-CUST-ID    PIC X(8).
           05 RD-BALANCE    PIC S9(7) COMP-3.
           05 FILLER        PIC X(2).
           05 RD-BRANCH     PIC X(6).
       01  WS-SB            PIC X(15) VALUE 'AA,8,A.'.
       01  WS-VB.
           05 VB-CUST-KEY   PIC X(8) VALUE 'C1000001'.
       PROCEDURE DIVISION.
       FIND-AND-READ-PARA.
           MOVE 'S1' TO CB-CMD.
           CALL 'ADABAS' USING ADABAS-CB, WS-FB, WS-RB, WS-SB, WS-VB.
           MOVE 'L1' TO CB-CMD.
           CALL 'ADABAS' USING ADABAS-CB, WS-FB, WS-RB.
           STOP RUN.
"""


class Candidate3SubsystemTests(unittest.TestCase):
    def _parse_text(
        self,
        tmp_path: Path,
        filename: str,
        source: str,
        copybook_dirs: list[str | Path] | None = None,
    ) -> ProgramModel:
        f = tmp_path / filename
        f.write_text(source, encoding="utf-8")
        raw = parse(
            str(f),
            copybook_dirs=copybook_dirs,
            format="FIXED",
            ignore_syntax_errors=False,
        )
        return ProgramModel.from_dict(raw)

    def test_bank_of_z_db2_include_cursor_and_cross_program_lineage(self) -> None:
        fixture_dir = Path("tests/fixtures/bank_of_z/cobol")
        copy_dir = Path("tests/fixtures/bank_of_z/copy")
        if not fixture_dir.is_dir() or not copy_dir.is_dir():
            self.skipTest("Bank of Z COBOL/copybook fixtures not present")

        parsed: dict[str, ProgramModel] = {}
        for name in ("CREACC", "UPDACC", "INQACC", "DELACC"):
            raw = parse(
                str(fixture_dir / f"{name}.cbl"),
                copybook_dirs=[str(copy_dir)],
                format="FIXED",
                ignore_syntax_errors=True,
            )
            self.assertEqual(raw.get("irSchemaVersion"), IR_SCHEMA_VERSION)
            parsed[name] = ProgramModel.from_dict(raw)

        # 1. EXEC SQL INCLUDE ACCDB2 expands ACCDB2.cpy & captures ACCOUNT table declaration
        updacc = parsed["UPDACC"]
        tables = updacc.get_db2_tables()
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0].table_name, "ACCOUNT")
        self.assertEqual(len(tables[0].columns), 12)

        # 2. UPDACC SELECT INTO and UPDATE SET resolve exact COBOL DataField IDs
        upd_ops = updacc.get_db2_accesses()
        select_acc = next(a for a in upd_ops if a.operation == "SELECT")
        self.assertEqual(select_acc.tables, ["ACCOUNT"])
        into_map = {b.store_field: b for b in select_acc.host_bindings if b.role == "INTO"}
        self.assertEqual(into_map["ACCOUNT_TYPE"].cobol_field_name, "HV-ACCOUNT-ACC-TYPE")
        self.assertIsNotNone(into_map["ACCOUNT_TYPE"].cobol_field_id)
        where_map = {b.store_field: b for b in select_acc.host_bindings if b.role == "WHERE"}
        self.assertEqual(where_map["ACCOUNT_SORTCODE"].cobol_field_name, "HV-ACCOUNT-SORTCODE")
        self.assertEqual(where_map["ACCOUNT_NUMBER"].cobol_field_name, "HV-ACCOUNT-ACC-NO")

        update_acc = next(a for a in upd_ops if a.operation == "UPDATE")
        set_cols = {b.store_field for b in update_acc.host_bindings if b.role == "SET"}
        self.assertEqual(
            set_cols,
            {"ACCOUNT_TYPE", "ACCOUNT_INTEREST_RATE", "ACCOUNT_OVERDRAFT_LIMIT"},
        )

        # Host variables appear in ProgramModel.get_field_references()
        hv_refs = [p.name for p in updacc.get_field_references("HV-ACCOUNT-ACC-TYPE")]
        self.assertIn("UAD010", hv_refs)

        # 3. INQACC CURSOR + FETCH FROM ACC-CURSOR pairs all 12 ACCOUNT columns
        inqacc = parsed["INQACC"]
        fetch_acc = next(a for a in inqacc.get_db2_accesses() if a.operation == "FETCH")
        self.assertEqual(fetch_acc.cursor_name, "ACC-CURSOR")
        self.assertEqual(fetch_acc.tables, ["ACCOUNT"])
        self.assertEqual(len(fetch_acc.host_bindings), 12)
        fetch_map = {b.store_field: b for b in fetch_acc.host_bindings}
        self.assertEqual(fetch_map["ACCOUNT_ACTUAL_BALANCE"].cobol_field_name, "HV-ACCOUNT-ACTUAL-BAL")

        # 4. Cross-Program DB2 datastore lineage across CREACC, UPDACC, INQACC, DELACC
        portfolio = link_portfolio(list(parsed.values()), [])
        acct_node = portfolio.trace_datastore_lineage("ACCOUNT")
        self.assertIsNotNone(acct_node)
        assert acct_node is not None
        self.assertEqual(acct_node.store_key, "DB2:ACCOUNT")
        self.assertEqual({w.program_id for w in acct_node.writers}, {"CREACC", "UPDACC", "DELACC"})
        self.assertEqual({r.program_id for r in acct_node.readers}, {"UPDACC", "INQACC", "DELACC"})

        acc_type_flows = [
            f for f in acct_node.field_flows
            if f.store_field == "ACCOUNT_TYPE"
            and f.writer_program == "UPDACC"
            and f.reader_program == "INQACC"
        ]
        self.assertEqual({f.reader_operation for f in acc_type_flows}, {"FETCH", "SELECT"})
        fetch_flow = next(f for f in acc_type_flows if f.reader_operation == "FETCH")
        self.assertEqual(fetch_flow.writer_field_name, "HV-ACCOUNT-ACC-TYPE")
        self.assertEqual(fetch_flow.reader_field_name, "HV-ACCOUNT-ACC-TYPE")

    def test_db2_dclgen_indicator_and_length_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dcl_dir = tmp_path / "dclgen"
            dcl_dir.mkdir(parents=True, exist_ok=True)
            (dcl_dir / "DCLCUST.cpy").write_text(DCLGEN_CUST, encoding="utf-8")

            pgm = self._parse_text(
                tmp_path,
                "CUSTSQL.cbl",
                SYNTH_DB2_PGM,
                copybook_dirs=[str(dcl_dir)],
            )
            # DCLGEN host vars retain copybook_field_id while DECLARE TABLE populates db2_tables
            cust_name_field = pgm.find_field("HV-CUST-NAME")
            self.assertIsNotNone(cust_name_field)
            assert cust_name_field is not None
            self.assertEqual(cust_name_field.copybook_field_id, "DCLCUST:L9")

            tables = pgm.get_db2_tables()
            self.assertEqual(len(tables), 1)
            self.assertEqual(tables[0].qualified_name, "BANK.CUSTOMER")

            select_acc = pgm.get_db2_accesses()[0]
            self.assertEqual(select_acc.tables, ["BANK.CUSTOMER"])
            by_col = {b.store_field: b for b in select_acc.host_bindings}

            # CUST_NAME CHAR(20) vs PIC X(15) -> length mismatch flagged!
            self.assertEqual(by_col["CUST_NAME"].store_byte_length, 20)
            self.assertEqual(by_col["CUST_NAME"].cobol_byte_length, 15)
            self.assertTrue(by_col["CUST_NAME"].length_mismatch)

            # CUST_BAL DECIMAL(9, 2) -> (9+2)//2 = 5 bytes vs S9(7)V99 COMP-3 = 5 bytes, with WS-BAL-IND null indicator
            self.assertEqual(by_col["CUST_BAL"].store_byte_length, 5)
            self.assertEqual(by_col["CUST_BAL"].cobol_byte_length, 5)
            self.assertFalse(by_col["CUST_BAL"].length_mismatch)
            self.assertEqual(by_col["CUST_BAL"].indicator_field_name, "WS-BAL-IND")
            self.assertIsNotNone(by_col["CUST_BAL"].indicator_field_id)

            ind_refs = [p.name for p in pgm.get_field_references("WS-BAL-IND")]
            self.assertIn("QUERY-PARA", ind_refs)

    def test_adabas_control_block_format_buffer_and_cross_program_lineage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            prod = self._parse_text(tmp_path, "ADAPROD.cbl", ADABAS_PRODUCER_PGM)
            cons = self._parse_text(tmp_path, "ADACONS.cbl", ADABAS_CONSUMER_PGM)

            # 1. Producer Adabas N1 (INSERT) on FNR 12 with 2X skip before AC
            prod_calls = prod.get_adabas_accesses()
            self.assertEqual(len(prod_calls), 1)
            p_call = prod_calls[0]
            self.assertEqual(p_call.command_code, "N1")
            self.assertEqual(p_call.operation, "INSERT")
            self.assertEqual(p_call.file_number, 12)

            p_map = {b.store_field: b for b in p_call.field_bindings}
            self.assertEqual(p_map["AA"].cobol_field_name, "RB-CUST-ID")
            self.assertEqual(p_map["AA"].relative_offset, 0)
            self.assertEqual(p_map["AA"].direction, "COBOL_TO_STORE")
            self.assertEqual(p_map["AB"].cobol_field_name, "RB-BALANCE")
            self.assertEqual(p_map["AB"].relative_offset, 8)
            self.assertEqual(p_map["AC"].cobol_field_name, "RB-BRANCH")
            self.assertEqual(p_map["AC"].relative_offset, 14)

            # 2. Consumer has S1 (SEARCH with SB/VB) followed by L1 (READ) in same paragraph
            cons_calls = cons.get_adabas_accesses()
            self.assertEqual(len(cons_calls), 2)
            s1_call, l1_call = cons_calls
            self.assertEqual(s1_call.command_code, "S1")
            self.assertEqual(s1_call.operation, "SEARCH")
            self.assertEqual(s1_call.file_number, 12)
            vb_bindings = [b for b in s1_call.field_bindings if b.role == "VALUE_BUFFER"]
            self.assertEqual(len(vb_bindings), 1)
            self.assertEqual(vb_bindings[0].store_field, "AA")
            self.assertEqual(vb_bindings[0].cobol_field_name, "VB-CUST-KEY")
            self.assertEqual(vb_bindings[0].direction, "FILTER")

            self.assertEqual(l1_call.command_code, "L1")
            self.assertEqual(l1_call.operation, "READ")
            l1_rb = {b.store_field: b for b in l1_call.field_bindings if b.role == "RECORD_BUFFER"}
            self.assertEqual(l1_rb["AC"].cobol_field_name, "RD-BRANCH")
            self.assertEqual(l1_rb["AC"].direction, "STORE_TO_COBOL")

            # 3. Cross-Program Adabas lineage through uniform PortfolioModel.trace_datastore_lineage
            portfolio = link_portfolio([prod, cons], [])
            fnr_node = portfolio.trace_datastore_lineage("FNR:12")
            self.assertIsNotNone(fnr_node)
            assert fnr_node is not None
            self.assertEqual(fnr_node.store_type, "ADABAS")
            self.assertEqual(len(fnr_node.writers), 1)
            self.assertEqual(len(fnr_node.readers), 2)

            ac_flows = [
                f for f in fnr_node.field_flows
                if f.store_field == "AC" and f.reader_operation == "READ"
            ]
            self.assertEqual(len(ac_flows), 1)
            self.assertEqual(ac_flows[0].writer_program, "ADAPROD")
            self.assertEqual(ac_flows[0].writer_field_name, "RB-BRANCH")
            self.assertEqual(ac_flows[0].reader_program, "ADACONS")
            self.assertEqual(ac_flows[0].reader_field_name, "RD-BRANCH")


if __name__ == "__main__":
    unittest.main()
