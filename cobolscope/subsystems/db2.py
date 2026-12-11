"""
cobolscope.subsystems.db2
~~~~~~~~~~~~~~~~~~~~~~~~~

Deep semantic extractor for DB2 Embedded SQL (EXEC SQL ... END-EXEC):
- Parses DCLGEN EXEC SQL DECLARE [schema.]table TABLE (...) declarations
- Parses EXEC SQL DECLARE <cursor> CURSOR FOR SELECT ... definitions
- Extracts CRUD operations (SELECT, FETCH, INSERT, UPDATE, DELETE, OPEN, CLOSE)
- Binds :HOST-VARIABLE references (and null :INDICATORs) directly to COBOL DataField IDs
- Emits both Db2SqlAccess and uniform DataStoreAccess records.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from cobolscope.models.base import SourceLocation
from cobolscope.models.data import DataField
from cobolscope.models.program import ProgramModel
from cobolscope.models.statements import ExecSqlStatementNode
from cobolscope.models.subsystems import (
    DataStoreAccess,
    DataStoreFieldBinding,
    Db2ColumnSpec,
    Db2CursorDeclaration,
    Db2SqlAccess,
    Db2TableDeclaration,
)

_RE_STRIP_WRAPPER = re.compile(r"^\s*EXEC\s+SQL\s+|\s+END-EXEC\.?\s*$", re.IGNORECASE)
_RE_DECLARE_TABLE = re.compile(
    r"^\s*DECLARE\s+([A-Z0-9#@$_]+(?:\.[A-Z0-9#@$_]+)?)\s+TABLE\s*\((.+)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_RE_DECLARE_CURSOR = re.compile(
    r"^\s*DECLARE\s+([A-Z0-9#@$_-]+)\s+CURSOR(?:\s+WITH\s+HOLD)?(?:\s+WITH\s+RETURN(?:\s+TO\s+(?:CALLER|CLIENT))?)?\s+FOR\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_RE_COLUMN_DEF = re.compile(
    r"^\s*([A-Z0-9#@$_]+)\s+([A-Z]+)(?:\s*\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?(.*)$",
    re.IGNORECASE | re.DOTALL,
)
_RE_HOST_VAR_WITH_IND = re.compile(
    r":([A-Z0-9#@$_-]+(?:\.[A-Z0-9#@$_-]+)*)(?:\s*(?::|\bINDICATOR\s*:)\s*([A-Z0-9#@$_-]+(?:\.[A-Z0-9#@$_-]+)*))?",
    re.IGNORECASE,
)
_RE_FETCH = re.compile(
    r"^\s*FETCH(?:\s+(?:NEXT|PRIOR|FIRST|LAST))?(?:\s+FROM)?\s+([A-Z0-9#@$_-]+)\s+INTO\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_RE_INSERT = re.compile(
    r"^\s*INSERT\s+INTO\s+([A-Z0-9#@$_]+(?:\.[A-Z0-9#@$_]+)?)\s*(?:\(([^)]*)\))?\s*VALUES\s*\((.+)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_RE_UPDATE = re.compile(
    r"^\s*UPDATE\s+([A-Z0-9#@$_]+(?:\.[A-Z0-9#@$_]+)?)(?:\s+(?:AS\s+)?(?!SET\b)([A-Z0-9#@$_]+))?\s+SET\s+(.+?)(?:\s+WHERE\s+(.+))?$",
    re.IGNORECASE | re.DOTALL,
)
_RE_DELETE = re.compile(
    r"^\s*DELETE\s+FROM\s+([A-Z0-9#@$_]+(?:\.[A-Z0-9#@$_]+)?)(?:\s+(?:AS\s+)?(?!WHERE\b)([A-Z0-9#@$_]+))?(?:\s+WHERE\s+(.+))?$",
    re.IGNORECASE | re.DOTALL,
)
_RE_INCLUDE = re.compile(r"^\s*INCLUDE\s+([A-Z0-9#@$_-]+)\s*$", re.IGNORECASE)
_RE_OPEN_CLOSE = re.compile(r"^\s*(OPEN|CLOSE)\s+([A-Z0-9#@$_-]+)\s*$", re.IGNORECASE)

_RE_SELECT_SUFFIX_STOP = re.compile(
    r"\b(?:ORDER\s+BY|GROUP\s+BY|HAVING|FOR\s+FETCH\s+ONLY|FOR\s+READ\s+ONLY|FOR\s+UPDATE\s+OF|FETCH\s+FIRST|OPTIMIZE\s+FOR|WITH\s+(?:UR|CS|RS|RR))\b",
    re.IGNORECASE,
)

_WRITER_OPS = {"INSERT", "UPDATE", "DELETE"}
_READER_OPS = {"SELECT", "FETCH", "OPEN", "DECLARE_CURSOR"}


def _clean_sql_body(raw_sql: str) -> str:
    """Strips EXEC SQL / END-EXEC wrappers, *>EXECSQL tags, and inline comments."""
    if not raw_sql:
        return ""
    text = raw_sql.replace("*>EXECSQL", " ").replace("}", " ")
    text = re.sub(r"--[^\n]*", " ", text)
    text = _RE_STRIP_WRAPPER.sub(" ", text)
    text = " ".join(text.split())
    return text.strip()


def _split_sql_csv(text: str) -> List[str]:
    """Splits SQL comma-separated items while respecting quotes and nested parentheses."""
    items: List[str] = []
    buf: List[str] = []
    depth = 0
    in_quote = False
    quote_ch = ""

    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_quote:
            buf.append(ch)
            if ch == quote_ch:
                if i + 1 < n and text[i + 1] == quote_ch:
                    buf.append(text[i + 1])
                    i += 1
                else:
                    in_quote = False
            i += 1
            continue

        if ch in ("'", '"'):
            in_quote = True
            quote_ch = ch
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            if depth > 0:
                depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            part = "".join(buf).strip()
            if part:
                items.append(part)
            buf = []
        else:
            buf.append(ch)
        i += 1

    part = "".join(buf).strip()
    if part:
        items.append(part)
    return items


def _find_top_level_keyword(text: str, keyword: str, start: int = 0) -> int:
    """Returns index of top-level SQL keyword outside parentheses and quotes, or -1."""
    upper_text = text.upper()
    kw_up = keyword.upper()
    kw_len = len(kw_up)
    n = len(text)
    depth = 0
    in_quote = False
    quote_ch = ""

    i = start
    while i < n:
        ch = text[i]
        if in_quote:
            if ch == quote_ch:
                in_quote = False
            i += 1
            continue
        if ch in ("'", '"'):
            in_quote = True
            quote_ch = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            if depth > 0:
                depth -= 1
        elif depth == 0 and upper_text.startswith(kw_up, i):
            prev_ok = i == 0 or not (upper_text[i - 1].isalnum() or upper_text[i - 1] == "_")
            end_pos = i + kw_len
            next_ok = end_pos >= n or not (upper_text[end_pos].isalnum() or upper_text[end_pos] in ("_", "-"))
            if prev_ok and next_ok:
                return i
        i += 1
    return -1


def _estimate_db2_byte_length(sql_type: str, length: Optional[int]) -> Optional[int]:
    """Computes mainframe host storage length corresponding to a DB2 column SQL type."""
    t = sql_type.upper()
    if t in ("CHAR", "CHARACTER", "VARCHAR", "LONGVARCHAR", "CLOB"):
        return length
    if t in ("GRAPHIC", "VARGRAPHIC"):
        return length * 2 if length is not None else None
    if t in ("DECIMAL", "DEC", "NUMERIC") and length is not None:
        return (length + 2) // 2
    if t == "SMALLINT":
        return 2
    if t in ("INTEGER", "INT"):
        return 4
    if t == "BIGINT":
        return 8
    if t in ("REAL",):
        return 4
    if t in ("DOUBLE", "FLOAT"):
        return 8 if t == "DOUBLE" or (length is not None and length > 24) else 4
    if t == "DATE":
        return 10
    if t == "TIME":
        return 8
    if t == "TIMESTAMP":
        return 26
    return length


def _parse_declare_table(
    body: str,
    location: Optional[SourceLocation],
) -> Optional[Db2TableDeclaration]:
    m = _RE_DECLARE_TABLE.match(body)
    if not m:
        return None

    full_name = m.group(1).upper().strip()
    if "." in full_name:
        schema_name, table_name = full_name.split(".", 1)
    else:
        schema_name, table_name = None, full_name

    cols: List[Db2ColumnSpec] = []
    for raw_col in _split_sql_csv(m.group(2)):
        cm = _RE_COLUMN_DEF.match(raw_col)
        if not cm:
            continue
        col_name = cm.group(1).upper().strip()
        sql_type = cm.group(2).upper().strip()
        length = int(cm.group(3)) if cm.group(3) else None
        scale = int(cm.group(4)) if cm.group(4) else None
        rest = (cm.group(5) or "").upper()
        nullable = "NOT NULL" not in rest
        cols.append(Db2ColumnSpec(
            name=col_name,
            sql_type=sql_type,
            length=length,
            scale=scale,
            byte_length=_estimate_db2_byte_length(sql_type, length),
            nullable=nullable,
        ))

    return Db2TableDeclaration(
        schema_name=schema_name,
        table_name=table_name,
        qualified_name=full_name,
        columns=cols,
        source_member=location.source_file if location else None,
        location=location,
    )


def _resolve_cobol_host_field(program: ProgramModel, raw_token: str) -> Tuple[Optional[DataField], str]:
    clean = raw_token.lstrip(":").strip()
    if not clean:
        return None, ""
    # ProLeap stores qualified host vars as GROUP.FIELD or COBOL OF style
    field = program.find_field(clean)
    if field is None and "." in clean:
        field = program.find_field(clean.rsplit(".", 1)[-1])
    return field, clean.upper()


def _parse_host_var_token(
    expr: str,
    program: ProgramModel,
) -> Optional[Tuple[Optional[DataField], str, Optional[DataField], Optional[str]]]:
    m = _RE_HOST_VAR_WITH_IND.search(expr)
    if not m:
        return None
    hv_field, hv_name = _resolve_cobol_host_field(program, m.group(1))
    ind_field: Optional[DataField] = None
    ind_name: Optional[str] = None
    if m.group(2):
        ind_field, ind_name = _resolve_cobol_host_field(program, m.group(2))
    return hv_field, hv_name, ind_field, ind_name


def _canonical_table_name(raw_table: str, tables_by_key: Dict[str, Db2TableDeclaration]) -> str:
    clean = raw_table.upper().strip()
    decl = tables_by_key.get(clean)
    if decl:
        return decl.qualified_name
    return clean


def _lookup_column_spec(
    col_ref: str,
    tables: List[str],
    tables_by_key: Dict[str, Db2TableDeclaration],
) -> Tuple[str, Optional[Db2ColumnSpec]]:
    clean = col_ref.strip()
    if "." in clean:
        col_name = clean.rsplit(".", 1)[-1].upper().strip()
    else:
        col_name = clean.upper().strip()

    for tbl in tables:
        decl = tables_by_key.get(tbl.upper().strip())
        if decl:
            for col in decl.columns:
                if col.name == col_name:
                    return col_name, col
    return col_name, None


def _make_binding(
    *,
    col_ref: str,
    expr: str,
    direction: str,
    role: str,
    program: ProgramModel,
    tables: List[str],
    tables_by_key: Dict[str, Db2TableDeclaration],
) -> Optional[DataStoreFieldBinding]:
    parsed = _parse_host_var_token(expr, program)
    if parsed is None:
        return None
    hv_field, hv_name, ind_field, ind_name = parsed
    col_name, col_spec = _lookup_column_spec(col_ref, tables, tables_by_key)

    cobol_len = hv_field.byte_length if hv_field else None
    store_len = col_spec.byte_length if col_spec else None
    length_mismatch = (
        cobol_len is not None
        and store_len is not None
        and cobol_len != store_len
    )
    type_spec: Optional[str] = None
    if col_spec:
        if col_spec.length is not None and col_spec.scale is not None:
            type_spec = f"{col_spec.sql_type}({col_spec.length},{col_spec.scale})"
        elif col_spec.length is not None:
            type_spec = f"{col_spec.sql_type}({col_spec.length})"
        else:
            type_spec = col_spec.sql_type

    return DataStoreFieldBinding(
        store_field=col_name or expr.upper().strip(),
        cobol_field_id=hv_field.id if hv_field else None,
        cobol_field_name=hv_field.name if hv_field else hv_name,
        direction=direction,  # type: ignore[arg-type]
        role=role,
        store_type_spec=type_spec,
        cobol_pic=hv_field.pic if hv_field else None,
        cobol_byte_length=cobol_len,
        store_byte_length=store_len,
        match_kind="EXACT_OFFSET_MATCH" if not length_mismatch else "LENGTH_MISMATCH",
        indicator_field_id=ind_field.id if ind_field else None,
        indicator_field_name=ind_field.name if ind_field else ind_name,
        length_mismatch=length_mismatch,
    )


def _parse_from_clause(
    from_text: str,
    tables_by_key: Dict[str, Db2TableDeclaration],
) -> Tuple[List[str], Dict[str, str]]:
    """Extracts table names and table aliases from a FROM / JOIN clause."""
    tables: List[str] = []
    aliases: Dict[str, str] = {}

    # Normalize JOIN clauses into comma-separated segments and drop ON conditions
    cleaned = re.sub(
        r"\b(?:LEFT|RIGHT|FULL|INNER|CROSS)?\s*(?:OUTER\s+)?JOIN\b",
        ",",
        from_text,
        flags=re.IGNORECASE,
    )
    for part in _split_sql_csv(cleaned):
        segment = re.split(r"\bON\b", part, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        words = [w for w in segment.split() if w.upper() != "AS"]
        if not words:
            continue
        tbl_name = _canonical_table_name(words[0], tables_by_key)
        if tbl_name not in tables:
            tables.append(tbl_name)
        if len(words) >= 2 and words[1].upper() not in ("WHERE", "SET", "ORDER", "GROUP", "FOR", "WITH"):
            aliases[words[1].upper()] = tbl_name

    return tables, aliases


def _extract_where_bindings(
    where_text: str,
    program: ProgramModel,
    tables: List[str],
    tables_by_key: Dict[str, Db2TableDeclaration],
) -> Tuple[List[str], List[DataStoreFieldBinding]]:
    """Extracts column predicates against :HOST-VARIABLEs from WHERE / HAVING expressions."""
    if not where_text:
        return [], []
    cols: List[str] = []
    bindings: List[DataStoreFieldBinding] = []

    # Strip outer parens iteratively for single-clause predicates and split AND/OR uniformly
    normalized = where_text.replace("(", " ").replace(")", " ")
    clauses = re.split(r"\b(?:AND|OR)\b", normalized, flags=re.IGNORECASE)
    for clause in clauses:
        if ":" not in clause:
            continue
        c_trim = clause.strip()
        # Handle: COL BETWEEN :HV1 AND ... (already split on AND above; grab :HV directly)
        comp = re.match(
            r"^([A-Z0-9#@$_]+(?:\.[A-Z0-9#@$_]+)?)\s*(?:=|<>|!=|>=|<=|>|<|(?:NOT\s+)?LIKE|(?:NOT\s+)?IN)\s*(.+)$",
            c_trim,
            re.IGNORECASE,
        )
        if comp:
            col_ref = comp.group(1)
            rhs = comp.group(2)
            col_clean = col_ref.rsplit(".", 1)[-1].upper()
            if col_clean not in cols:
                cols.append(col_clean)
            for hm in _RE_HOST_VAR_WITH_IND.finditer(rhs):
                b = _make_binding(
                    col_ref=col_ref,
                    expr=hm.group(0),
                    direction="FILTER",
                    role="WHERE",
                    program=program,
                    tables=tables,
                    tables_by_key=tables_by_key,
                )
                if b:
                    bindings.append(b)
            continue

        # Reverse comparison: :HV = COL
        rev = re.match(
            r"^(:[A-Z0-9#@$_-]+(?:\.[A-Z0-9#@$_-]+)*(?:\s*(?::|\bINDICATOR\s*:)\s*[A-Z0-9#@$_-]+)?)\s*(?:=|<>|!=|>=|<=|>|<)\s*([A-Z0-9#@$_]+(?:\.[A-Z0-9#@$_]+)?)$",
            c_trim,
            re.IGNORECASE,
        )
        if rev:
            hv_expr = rev.group(1)
            col_ref = rev.group(2)
            col_clean = col_ref.rsplit(".", 1)[-1].upper()
            if col_clean not in cols:
                cols.append(col_clean)
            b = _make_binding(
                col_ref=col_ref,
                expr=hv_expr,
                direction="FILTER",
                role="WHERE",
                program=program,
                tables=tables,
                tables_by_key=tables_by_key,
            )
            if b:
                bindings.append(b)
            continue

        # Fallback: attach any unbound host variables in the predicate fragment
        col_cand = re.match(r"^(?:NOT\s+)?([A-Z_][A-Z0-9#@$_]*(?:\.[A-Z_][A-Z0-9#@$_]*)?)\b", c_trim, re.IGNORECASE)
        fallback_col = col_cand.group(1) if col_cand else "PREDICATE"
        if col_cand and col_cand.group(1).upper() not in ("NOT", "EXISTS"):
            clean_c = fallback_col.rsplit(".", 1)[-1].upper()
            if clean_c not in cols:
                cols.append(clean_c)
        for hm in _RE_HOST_VAR_WITH_IND.finditer(c_trim):
            b = _make_binding(
                col_ref=fallback_col,
                expr=hm.group(0),
                direction="FILTER",
                role="WHERE",
                program=program,
                tables=tables,
                tables_by_key=tables_by_key,
            )
            if b:
                bindings.append(b)

    return cols, bindings


def _parse_select_statement(
    select_sql: str,
    program: ProgramModel,
    tables_by_key: Dict[str, Db2TableDeclaration],
) -> Tuple[List[str], List[str], Dict[str, str], List[DataStoreFieldBinding]]:
    """Parses SELECT <cols> [INTO <:hvs>] FROM <tables> [WHERE <pred>]."""
    body = select_sql.strip()
    if not body.upper().startswith("SELECT"):
        return [], [], {}, []

    rest = body[len("SELECT"):].strip()
    rest = re.sub(r"^(?:DISTINCT|ALL)\s+", "", rest, flags=re.IGNORECASE)

    # Trim trailing ORDER BY / FOR FETCH ONLY / OPTIMIZE FOR clauses for structural slicing
    stop_m = _RE_SELECT_SUFFIX_STOP.search(rest)
    # Only slice at top-level stop keywords
    core = rest
    if stop_m:
        for kw in ("ORDER", "GROUP", "HAVING", "FOR", "FETCH", "OPTIMIZE", "WITH"):
            pos = _find_top_level_keyword(core, kw)
            if pos != -1 and core[pos:].upper().startswith((
                "ORDER BY", "GROUP BY", "HAVING", "FOR FETCH", "FOR READ",
                "FOR UPDATE", "FETCH FIRST", "OPTIMIZE FOR", "WITH UR",
                "WITH CS", "WITH RS", "WITH RR",
            )):
                core = core[:pos].strip()

    into_idx = _find_top_level_keyword(core, "INTO")
    from_idx = _find_top_level_keyword(core, "FROM")
    where_idx = _find_top_level_keyword(core, "WHERE")

    if into_idx != -1 and (from_idx == -1 or into_idx < from_idx):
        cols_part = core[:into_idx].strip()
        into_end = from_idx if from_idx != -1 else (where_idx if where_idx != -1 else len(core))
        into_part = core[into_idx + 4:into_end].strip()
    elif from_idx != -1:
        cols_part = core[:from_idx].strip()
        into_part = ""
    else:
        cols_part = core
        into_part = ""

    from_part = ""
    if from_idx != -1:
        from_end = where_idx if where_idx != -1 else len(core)
        from_part = core[from_idx + 4:from_end].strip()
    where_part = core[where_idx + 5:].strip() if where_idx != -1 else ""

    tables, aliases = _parse_from_clause(from_part, tables_by_key) if from_part else ([], {})
    selected_cols_raw = _split_sql_csv(cols_part)
    selected_cols: List[str] = []
    for c_expr in selected_cols_raw:
        c_clean = c_expr.split()[-1] if " AS " in c_expr.upper() else c_expr
        if c_clean.strip() == "*":
            for tbl in tables:
                decl = tables_by_key.get(tbl)
                if decl:
                    selected_cols.extend(col.name for col in decl.columns)
        else:
            col_name = c_clean.rsplit(".", 1)[-1].upper().strip()
            selected_cols.append(col_name)

    bindings: List[DataStoreFieldBinding] = []
    if into_part:
        into_items = _split_sql_csv(into_part)
        for idx, hv_expr in enumerate(into_items):
            col_ref = selected_cols[idx] if idx < len(selected_cols) else f"COL_{idx + 1}"
            b = _make_binding(
                col_ref=col_ref,
                expr=hv_expr,
                direction="STORE_TO_COBOL",
                role="INTO",
                program=program,
                tables=tables,
                tables_by_key=tables_by_key,
            )
            if b:
                bindings.append(b)

    where_cols, where_bindings = _extract_where_bindings(where_part, program, tables, tables_by_key)
    for wc in where_cols:
        if wc not in selected_cols:
            selected_cols.append(wc)
    bindings.extend(where_bindings)

    return tables, selected_cols, aliases, bindings


def _dedupe_strs(items: List[str]) -> List[str]:
    out: List[str] = []
    for x in items:
        if x and x not in out:
            out.append(x)
    return out


def extract_db2_semantics(
    program: ProgramModel,
) -> Tuple[
    List[Db2TableDeclaration],
    List[Db2CursorDeclaration],
    List[Db2SqlAccess],
    List[DataStoreAccess],
]:
    """Extracts DCLGEN tables, cursors, SQL statement accesses, and uniform DataStoreAccesses."""
    tables_list: List[Db2TableDeclaration] = []
    tables_by_key: Dict[str, Db2TableDeclaration] = {}
    cursors_list: List[Db2CursorDeclaration] = []
    cursors_by_name: Dict[str, Db2CursorDeclaration] = {}
    sql_accesses: List[Db2SqlAccess] = []
    datastore_accesses: List[DataStoreAccess] = []

    raw_blocks: List[Tuple[str, Optional[str], Optional[SourceLocation]]] = []
    if program.data_dictionary and program.data_dictionary.sql_declarations:
        for blk in program.data_dictionary.sql_declarations:
            raw_blocks.append((blk.raw_sql, None, blk.location))

    # Walk all Procedure Division EXEC_SQL statements cleanly in source sequence
    proc_stmts: List[Tuple[str, Optional[str], Optional[SourceLocation]]] = []
    for sec in program.sections:
        for st in sec.statements:
            for sub in st.walk_tree():
                if isinstance(sub, ExecSqlStatementNode):
                    proc_stmts.append((sub.raw_payload or sub.raw_text or "", f"SECTION:{sec.name}", sub.location))
    for para in program.paragraphs:
        for st in para.statements:
            for sub in st.walk_tree():
                if isinstance(sub, ExecSqlStatementNode):
                    proc_stmts.append((sub.raw_payload or sub.raw_text or "", para.name, sub.location))

    # Pass 1: Extract DECLARE TABLE and DECLARE CURSOR from DATA DIVISION + PROCEDURE DIVISION
    pending_proc_stmts: List[Tuple[str, Optional[str], Optional[SourceLocation]]] = []
    for raw_sql, para_name, loc in raw_blocks + proc_stmts:
        body = _clean_sql_body(raw_sql)
        if not body:
            continue

        tbl_decl = _parse_declare_table(body, loc)
        if tbl_decl is not None:
            tables_list.append(tbl_decl)
            tables_by_key[tbl_decl.table_name] = tbl_decl
            tables_by_key[tbl_decl.qualified_name] = tbl_decl
            continue

        cur_m = _RE_DECLARE_CURSOR.match(body)
        if cur_m is not None:
            decl_cursor_name = cur_m.group(1).upper().strip()
            select_sql = cur_m.group(2).strip()
            c_tables, c_cols, c_aliases, c_where_bindings = _parse_select_statement(
                select_sql, program, tables_by_key
            )
            cur_decl = Db2CursorDeclaration(
                cursor_name=decl_cursor_name,
                tables=c_tables,
                selected_columns=c_cols,
                table_aliases=c_aliases,
                raw_sql=body,
                location=loc,
            )
            cursors_list.append(cur_decl)
            cursors_by_name[decl_cursor_name] = cur_decl
            if c_where_bindings:
                acc = Db2SqlAccess(
                    program_id=program.program_id,
                    paragraph_name=para_name,
                    operation="DECLARE_CURSOR",
                    tables=c_tables,
                    cursor_name=decl_cursor_name,
                    columns_referenced=c_cols,
                    host_bindings=c_where_bindings,
                    raw_sql=body,
                    location=loc,
                )
                sql_accesses.append(acc)
            continue

        if para_name is not None:
            pending_proc_stmts.append((body, para_name, loc))

    # Pass 2: Extract operational Procedure Division SQL accesses
    for body, para_name, loc in pending_proc_stmts:
        upper = body.upper()
        op = upper.split(None, 1)[0] if upper else "UNKNOWN"
        tables: List[str] = []
        stmt_cursor_name: Optional[str] = None
        cols_ref: List[str] = []
        bindings: List[DataStoreFieldBinding] = []

        if op == "SELECT":
            tables, cols_ref, _, bindings = _parse_select_statement(body, program, tables_by_key)
        elif op == "FETCH":
            fm = _RE_FETCH.match(body)
            if fm:
                fetch_cursor = fm.group(1).upper().strip()
                stmt_cursor_name = fetch_cursor
                into_items = _split_sql_csv(fm.group(2))
                cur = cursors_by_name.get(fetch_cursor)
                tables = list(cur.tables) if cur else []
                sel_cols = list(cur.selected_columns) if cur else []
                for idx, hv_expr in enumerate(into_items):
                    col_ref = sel_cols[idx] if idx < len(sel_cols) else f"COL_{idx + 1}"
                    cols_ref.append(col_ref)
                    b = _make_binding(
                        col_ref=col_ref,
                        expr=hv_expr,
                        direction="STORE_TO_COBOL",
                        role="INTO",
                        program=program,
                        tables=tables,
                        tables_by_key=tables_by_key,
                    )
                    if b:
                        bindings.append(b)
        elif op == "INSERT":
            im = _RE_INSERT.match(body)
            if im:
                tbl = _canonical_table_name(im.group(1), tables_by_key)
                tables = [tbl]
                explicit_cols = [c.upper().strip() for c in _split_sql_csv(im.group(2))] if im.group(2) else []
                if not explicit_cols and tbl in tables_by_key:
                    explicit_cols = [c.name for c in tables_by_key[tbl].columns]
                val_items = _split_sql_csv(im.group(3))
                for idx, val_expr in enumerate(val_items):
                    col_ref = explicit_cols[idx] if idx < len(explicit_cols) else f"COL_{idx + 1}"
                    cols_ref.append(col_ref)
                    b = _make_binding(
                        col_ref=col_ref,
                        expr=val_expr,
                        direction="COBOL_TO_STORE",
                        role="VALUES",
                        program=program,
                        tables=tables,
                        tables_by_key=tables_by_key,
                    )
                    if b:
                        bindings.append(b)
        elif op == "UPDATE":
            um = _RE_UPDATE.match(body)
            if um:
                tbl = _canonical_table_name(um.group(1), tables_by_key)
                tables = [tbl]
                set_part = um.group(3)
                where_part = um.group(4) or ""
                for assign_expr in _split_sql_csv(set_part):
                    if "=" not in assign_expr:
                        continue
                    lhs, rhs = assign_expr.split("=", 1)
                    col_ref = lhs.rsplit(".", 1)[-1].upper().strip()
                    cols_ref.append(col_ref)
                    for hm in _RE_HOST_VAR_WITH_IND.finditer(rhs):
                        b = _make_binding(
                            col_ref=col_ref,
                            expr=hm.group(0),
                            direction="COBOL_TO_STORE",
                            role="SET",
                            program=program,
                            tables=tables,
                            tables_by_key=tables_by_key,
                        )
                        if b:
                            bindings.append(b)
                w_cols, w_bindings = _extract_where_bindings(where_part, program, tables, tables_by_key)
                cols_ref.extend(w_cols)
                bindings.extend(w_bindings)
        elif op == "DELETE":
            dm = _RE_DELETE.match(body)
            if dm:
                tbl = _canonical_table_name(dm.group(1), tables_by_key)
                tables = [tbl]
                where_part = dm.group(3) or ""
                w_cols, w_bindings = _extract_where_bindings(where_part, program, tables, tables_by_key)
                cols_ref.extend(w_cols)
                bindings.extend(w_bindings)
        elif op in ("OPEN", "CLOSE"):
            om = _RE_OPEN_CLOSE.match(body)
            if om:
                oc_cursor = om.group(2).upper().strip()
                stmt_cursor_name = oc_cursor
                cur = cursors_by_name.get(oc_cursor)
                if cur:
                    tables = list(cur.tables)
        elif op == "INCLUDE":
            inc_m = _RE_INCLUDE.match(body)
            if inc_m:
                cols_ref = []
        elif op not in ("COMMIT", "ROLLBACK", "WHENEVER", "LOCK", "SAVEPOINT"):
            # Fallback host variable scan for unknown SQL statements
            for hm in _RE_HOST_VAR_WITH_IND.finditer(body):
                b = _make_binding(
                    col_ref=hm.group(1),
                    expr=hm.group(0),
                    direction="FILTER",
                    role="SQL",
                    program=program,
                    tables=[],
                    tables_by_key=tables_by_key,
                )
                if b:
                    bindings.append(b)

        cols_ref = _dedupe_strs(cols_ref)
        tables = _dedupe_strs(tables)
        sql_acc = Db2SqlAccess(
            program_id=program.program_id,
            paragraph_name=para_name,
            operation=op,
            tables=tables,
            cursor_name=stmt_cursor_name,
            columns_referenced=cols_ref,
            host_bindings=bindings,
            raw_sql=body,
            location=loc,
        )
        sql_accesses.append(sql_acc)

    # Materialize uniform DataStoreAccess entries for table-bound SQL operations
    for sql_acc in sql_accesses:
        if not sql_acc.tables or sql_acc.operation not in (_WRITER_OPS | _READER_OPS):
            continue
        for tbl in sql_acc.tables:
            # Attribute bindings to this table if table has declared columns or query is single-table
            decl = tables_by_key.get(tbl)
            if len(sql_acc.tables) == 1 or decl is None:
                tbl_bindings = list(sql_acc.host_bindings)
            else:
                decl_cols = {c.name for c in decl.columns}
                tbl_bindings = [b for b in sql_acc.host_bindings if b.store_field in decl_cols]
            datastore_accesses.append(DataStoreAccess(
                store_type="DB2",
                store_name=tbl,
                store_key=f"DB2:{tbl}",
                operation=sql_acc.operation,
                program_id=sql_acc.program_id,
                paragraph_name=sql_acc.paragraph_name,
                cursor_name=sql_acc.cursor_name,
                field_bindings=tbl_bindings,
                location=sql_acc.location,
            ))

    return tables_list, cursors_list, sql_accesses, datastore_accesses
