"""
cobolscope.parser.jcl_parser
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Deterministic, compiler-grade Job Control Language (JCL) parser.
Parses mainframe batch streams, JOBS, EXEC steps, DD statements, inline data,
and dataset parameter structures into canonical JclJobModel representations.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from cobolscope.models.base import SourceLocation
from cobolscope.models.jcl import (
    JCL_SCHEMA_VERSION,
    DatasetIOType,
    JclDdStatementNode,
    JclJobModel,
    JclStepNode,
    split_gdg_dsn,
)


_RE_JCL_SYMBOL = re.compile(r"(?<!&)&([A-Z0-9#@$]+)(\.)?", re.IGNORECASE)
_EXEC_RESERVED_KEYWORDS = {
    "PGM", "PROGRAM", "PROC", "PROCEDURE", "PARM", "COND",
    "REGION", "TIME", "ACCT", "DYNAMNBR", "ADDRSPC", "PERFORM",
    "RD", "RLSTMOUT",
}


def _substitute_symbols(text: str, symbols: Dict[str, str]) -> str:
    """Substitutes &SYM and &SYM. tokens in JCL operands while preserving &&TEMP names."""
    if not text or not symbols or "&" not in text:
        return text

    def _replace(match: re.Match[str]) -> str:
        sym = match.group(1).upper()
        if sym in symbols:
            return symbols[sym]
        return match.group(0)

    return _RE_JCL_SYMBOL.sub(_replace, text)


def _parse_symbol_assignments(
    operands_raw: str,
    current_symbols: Dict[str, str],
    ignore_keys: Optional[set[str]] = None,
) -> Dict[str, str]:
    """Parses KEY=VALUE symbolic assignments from SET, PROC, or EXEC operands."""
    parsed: Dict[str, str] = {}
    for tok in _split_operands(operands_raw):
        if "=" not in tok:
            continue
        k, v = _parse_key_value(tok)
        sym = k.lstrip("&").upper()
        if not sym or (ignore_keys and sym in ignore_keys):
            continue
        parsed[sym] = _substitute_symbols(v, current_symbols)
    return parsed


def _split_operands(operand_str: str) -> List[str]:
    """
    Splits comma-separated JCL operands while respecting quoted strings
    (with doubled quotes '' / "") and nested parentheses.
    Examples:
      - "PGM=INQCUST,PARM='MODE=BATCH,TEST=1',COND=(4,LT)"
        -> ["PGM=INQCUST", "PARM='MODE=BATCH,TEST=1'", "COND=(4,LT)"]
    """
    tokens: List[str] = []
    current: List[str] = []
    in_quote = False
    quote_char = ""
    paren_depth = 0

    i = 0
    n = len(operand_str)
    while i < n:
        ch = operand_str[i]
        if in_quote:
            current.append(ch)
            if ch == quote_char:
                # Check for doubled quote escape
                if i + 1 < n and operand_str[i + 1] == quote_char:
                    current.append(operand_str[i + 1])
                    i += 1
                else:
                    in_quote = False
                    quote_char = ""
        else:
            if ch in ("'", '"'):
                in_quote = True
                quote_char = ch
                current.append(ch)
            elif ch == "(":
                paren_depth += 1
                current.append(ch)
            elif ch == ")":
                if paren_depth > 0:
                    paren_depth -= 1
                current.append(ch)
            elif ch == "," and paren_depth == 0:
                token = "".join(current).strip()
                if token:
                    tokens.append(token)
                current = []
            else:
                current.append(ch)
        i += 1

    token = "".join(current).strip()
    if token:
        tokens.append(token)

    return tokens


def _parse_key_value(token: str) -> Tuple[str, str]:
    """Splits a KEY=VALUE token, or returns (token, "") if positional."""
    idx = token.find("=")
    if idx >= 0:
        k = token[:idx].strip().upper()
        v = token[idx + 1:].strip()
        # Clean enclosing quotes if simple value
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        v = v.replace("''", "'")
        return k, v
    return token.strip().upper(), ""


def _parse_disp(val: str) -> List[str]:
    """Parses DISP operand preserving positional entries e.g. '(NEW,CATLG,DELETE)' or '(,CATLG)'."""
    val = val.strip()
    if val.startswith("(") and val.endswith(")"):
        val = val[1:-1]
    return [p.strip().upper() for p in val.split(",")]


def _infer_io_type(
    dd_name: str,
    dsn: Optional[str],
    disp: List[str],
    is_inline: bool,
    is_sysout: bool,
    is_dummy: bool,
) -> DatasetIOType:
    """
    Classifies dataset I/O direction according to standard JCL 3-positional
    DISP semantics (status, normal, abnormal), DSN naming, and DD conventions.
    """
    if is_sysout:
        return DatasetIOType.SYSOUT
    if is_dummy or (dsn and dsn.upper() == "NULLFILE"):
        return DatasetIOType.DUMMY
    if is_inline:
        return DatasetIOType.INLINE

    clean_disp = [d.upper().strip() for d in disp]
    status_disp = clean_disp[0] if len(clean_disp) > 0 and clean_disp[0] else ""
    normal_disp = clean_disp[1] if len(clean_disp) > 1 and clean_disp[1] else ""
    abnormal_disp = clean_disp[2] if len(clean_disp) > 2 and clean_disp[2] else ""

    # Default missing status to NEW
    if not status_disp:
        status_disp = "NEW"
    # If status is NEW and normal disp is omitted, default normal disp to DELETE
    if status_disp == "NEW" and not normal_disp:
        normal_disp = "DELETE"

    # Evaluate normal termination disposition
    if normal_disp in ("DELETE", "UNCATLG"):
        if status_disp == "NEW":
            return DatasetIOType.SCRATCH
        return DatasetIOType.DELETE

    if normal_disp == "PASS" or (dsn and (dsn.startswith("&") or dsn.startswith("*."))):
        return DatasetIOType.TEMPORARY

    if status_disp == "NEW":
        return DatasetIOType.OUTPUT
    if status_disp == "MOD":
        return DatasetIOType.INOUT
    if status_disp in ("SHR", "OLD"):
        return DatasetIOType.INPUT

    # Standard convention fallbacks based on DD name
    name_up = dd_name.upper()
    if name_up in ("SYSIN", "INPUT", "INFILE", "RAWIN") or name_up.endswith("IN"):
        return DatasetIOType.INPUT
    if name_up in ("SYSOUT", "OUTPUT", "OUTFILE", "REPORT") or name_up.endswith("OUT"):
        return DatasetIOType.OUTPUT

    return DatasetIOType.INPUT


def _extract_tso_systsin(sysin_text: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Inspects TSO / DB2 SYSTSIN cards to resolve the underlying COBOL program and DB2 plan.
    Matches:
      - DSN SYSTEM(...) RUN PROGRAM(prog) PLAN(plan)
      - CALL *(prog) or CALL '...(prog)' or CALL prog
    """
    if not sysin_text:
        return None, None

    prog_m = re.search(r"PROGRAM\s*\(\s*([A-Z0-9#@$]+)\s*\)", sysin_text, re.IGNORECASE)
    actual_prog = prog_m.group(1).upper() if prog_m else None

    plan_m = re.search(r"PLAN\s*\(\s*([A-Z0-9#@$]+)\s*\)", sysin_text, re.IGNORECASE)
    plan_name = plan_m.group(1).upper() if plan_m else None

    if not actual_prog:
        call_m = re.search(
            r"CALL\s+(?:(?:\*|[A-Z0-9.#@$]+)\s*\(\s*([A-Z0-9#@$]+)\s*\)|'[^']*\(([A-Z0-9#@$]+)\)'|([A-Z0-9#@$]+))",
            sysin_text,
            re.IGNORECASE,
        )
        if call_m:
            actual_prog = (call_m.group(1) or call_m.group(2) or call_m.group(3)).upper()

    return actual_prog, plan_name


def _extract_card_operands_and_comment(
    text: str,
    in_open_quote: bool = False,
    open_quote_char: str = "",
) -> Tuple[str, str, bool, str]:
    """
    Extracts operands and trailing inline comment from text.
    Tracks quotes (and escaped quotes '') and paren depth.
    Returns: (operands, inline_comment, still_in_quote, quote_char)
    """
    in_quote = in_open_quote
    quote_char = open_quote_char
    paren_depth = 0
    operand_chars: List[str] = []
    comment_chars: List[str] = []
    is_in_comment = False

    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if is_in_comment:
            comment_chars.append(ch)
            i += 1
            continue

        if in_quote:
            operand_chars.append(ch)
            if ch == quote_char:
                if i + 1 < n and text[i + 1] == quote_char:
                    operand_chars.append(text[i + 1])
                    i += 1
                else:
                    in_quote = False
                    quote_char = ""
        else:
            if ch in ("'", '"'):
                in_quote = True
                quote_char = ch
                operand_chars.append(ch)
            elif ch == "(":
                paren_depth += 1
                operand_chars.append(ch)
            elif ch == ")":
                if paren_depth > 0:
                    paren_depth -= 1
                operand_chars.append(ch)
            elif ch.isspace() and paren_depth == 0:
                # Look at preceding and next non-space characters
                prev_non_space = ""
                for p_idx in range(len(operand_chars) - 1, -1, -1):
                    if not operand_chars[p_idx].isspace():
                        prev_non_space = operand_chars[p_idx]
                        break
                next_non_space = ""
                for n_idx in range(i + 1, n):
                    if not text[n_idx].isspace():
                        next_non_space = text[n_idx]
                        break

                if prev_non_space == "=" or next_non_space == "=":
                    # Whitespace around '=' in KEY = VALUE assignment
                    operand_chars.append(ch)
                else:
                    # Delimiter between operands and comment field
                    is_in_comment = True
            else:
                operand_chars.append(ch)
        i += 1

    operands = "".join(operand_chars).strip()
    inline_comment = "".join(comment_chars).strip()
    return operands, inline_comment, in_quote, quote_char


class JclLogicalStatement:
    """Represents a pre-processed multi-line JCL statement."""
    def __init__(
        self,
        name: str,
        op: str,
        operands_raw: str,
        start_line: int,
        end_line: int,
        raw_lines: List[str],
        comments: Optional[List[str]] = None,
    ):
        self.name = name.strip()
        self.operation = op.strip().upper()
        self.operands_raw = operands_raw.strip()
        self.start_line = start_line
        self.end_line = end_line
        self.raw_lines = raw_lines
        self.comments: List[str] = comments or []
        self.inline_data: Optional[str] = None
        self.proc_name: Optional[str] = None

    def clone(
        self,
        *,
        name: Optional[str] = None,
        operands_raw: Optional[str] = None,
        proc_name: Optional[str] = None,
    ) -> JclLogicalStatement:
        """Creates a shallow structural copy with optional overrides for PROC/symbol expansion."""
        copy_stmt = JclLogicalStatement(
            name=self.name if name is None else name,
            op=self.operation,
            operands_raw=self.operands_raw if operands_raw is None else operands_raw,
            start_line=self.start_line,
            end_line=self.end_line,
            raw_lines=list(self.raw_lines),
            comments=list(self.comments),
        )
        copy_stmt.inline_data = self.inline_data
        copy_stmt.proc_name = self.proc_name if proc_name is None else proc_name
        return copy_stmt


class JclParser:
    """
    Parser for IBM z/OS Job Control Language (JCL).
    Constructs JclJobModel instances with complete step, DD graphs, comments, and program linkages.
    """

    def __init__(self, source_text: str, filename: Optional[str] = None):
        self.source_text = source_text
        self.filename = filename or "UNKNOWN.jcl"
        self.lines = source_text.splitlines()

    def parse(self) -> JclJobModel:
        """Parses the source text and returns a JclJobModel."""
        logical_stmts = self._preprocess_logical_statements()
        return self._build_job_model(logical_stmts)

    def _preprocess_logical_statements(self) -> List[JclLogicalStatement]:
        """
        Processes JCL cards into logical statements, correctly merging continuation
        lines (even across intervening //* comment lines and inside unclosed quotes)
        and capturing inline streams (DD * / DD DATA).
        """
        logical_stmts: List[JclLogicalStatement] = []
        pending_comments: List[str] = []
        active_stmt: Optional[JclLogicalStatement] = None
        in_open_quote = False
        open_quote_char = ""

        JCL_VERBS = {
            "JOB", "EXEC", "DD", "PROC", "PEND", "SET", "JCLLIB", "INCLUDE",
            "IF", "THEN", "ELSE", "ENDIF", "CNTL", "ENDCNTL", "OUTPUT"
        }

        i = 0
        n = len(self.lines)
        while i < n:
            raw_line = self.lines[i]
            line_num = i + 1
            clean_line = raw_line.rstrip()

            # Skip blank lines
            if not clean_line:
                i += 1
                continue

            # Comment card: //*
            if clean_line.startswith("//*"):
                cm = clean_line[3:].strip()
                if cm:
                    pending_comments.append(cm)
                    if active_stmt is not None:
                        active_stmt.comments.append(cm)
                i += 1
                continue

            # Delimiter card: /*
            if clean_line.startswith("/*"):
                if active_stmt is not None:
                    logical_stmts.append(active_stmt)
                    active_stmt = None
                    in_open_quote = False
                    open_quote_char = ""
                i += 1
                continue

            # Non-JCL card (not starting with //)
            if not clean_line.startswith("//"):
                i += 1
                continue

            content = clean_line[2:]

            # Check if this card is a continuation of active_stmt:
            is_continuation = False
            if active_stmt is not None:
                if in_open_quote:
                    is_continuation = True
                elif active_stmt.operands_raw.endswith(","):
                    is_continuation = True
                elif content and content[0].isspace():
                    parts = content.split(None, 1)
                    first_word = parts[0].upper() if parts else ""
                    if first_word not in JCL_VERBS:
                        is_continuation = True

            if is_continuation and active_stmt is not None:
                was_in_open_quote = in_open_quote
                cont_text = content.strip()
                cont_ops, cont_comm, in_open_quote, open_quote_char = _extract_card_operands_and_comment(
                    cont_text, in_open_quote=in_open_quote, open_quote_char=open_quote_char
                )
                if was_in_open_quote:
                    sep = " " if not active_stmt.operands_raw.endswith(" ") else ""
                    active_stmt.operands_raw += sep + cont_ops
                else:
                    active_stmt.operands_raw += cont_ops

                active_stmt.raw_lines.append(raw_line)
                active_stmt.end_line = line_num
                if cont_comm:
                    active_stmt.comments.append(cont_comm)
                i += 1
                continue

            # Not a continuation -> commit previous active_stmt
            if active_stmt is not None:
                logical_stmts.append(active_stmt)
                active_stmt = None
                in_open_quote = False
                open_quote_char = ""

            # Parse new statement
            name = ""
            rest = ""
            if content and not content[0].isspace():
                parts = content.split(None, 1)
                name = parts[0]
                rest = parts[1] if len(parts) > 1 else ""
            else:
                rest = content.strip()

            rest_parts = rest.split(None, 1)
            operation = rest_parts[0].upper() if rest_parts else ""
            rest_operands = rest_parts[1] if len(rest_parts) > 1 else ""

            ops, inline_comm, in_open_quote, open_quote_char = _extract_card_operands_and_comment(
                rest_operands, False, ""
            )

            stmt = JclLogicalStatement(
                name=name,
                op=operation,
                operands_raw=ops,
                start_line=line_num,
                end_line=line_num,
                raw_lines=[raw_line],
                comments=list(pending_comments),
            )
            if inline_comm:
                stmt.comments.append(inline_comm)
            pending_comments.clear()

            # Handle instream data stream for DD * or DD DATA
            if operation == "DD" and (ops.startswith("*") or ops.startswith("DATA")):
                inline_lines: List[str] = []
                i += 1
                while i < n:
                    dl = self.lines[i]
                    if dl.startswith("/*") or dl.startswith("//"):
                        i -= 1
                        break
                    inline_lines.append(dl)
                    i += 1
                stmt.inline_data = "\n".join(inline_lines)
                logical_stmts.append(stmt)
                active_stmt = None
                in_open_quote = False
                open_quote_char = ""
            else:
                active_stmt = stmt

            i += 1

        if active_stmt is not None:
            logical_stmts.append(active_stmt)

        return logical_stmts

    def _prepare_execution_stream(
        self,
        logical_stmts: List[JclLogicalStatement],
    ) -> List[JclLogicalStatement]:
        """
        Extracts in-stream PROC ... PEND definitions, expands SET and symbolic
        parameters (&SYM), and flattens in-stream PROC invocations with DD overrides.
        """
        instream_procs: Dict[str, Tuple[str, List[JclLogicalStatement]]] = {}
        outer_stmts: List[JclLogicalStatement] = []

        in_proc = False
        current_proc_name = ""
        current_proc_operands = ""
        current_proc_body: List[JclLogicalStatement] = []

        for stmt in logical_stmts:
            op = stmt.operation
            if in_proc:
                if op == "PEND":
                    if current_proc_name:
                        instream_procs[current_proc_name] = (
                            current_proc_operands,
                            current_proc_body,
                        )
                    in_proc = False
                    current_proc_name = ""
                    current_proc_operands = ""
                    current_proc_body = []
                else:
                    current_proc_body.append(stmt)
                continue

            if op == "PROC" and stmt.name:
                in_proc = True
                current_proc_name = stmt.name.upper().strip()
                current_proc_operands = stmt.operands_raw
                current_proc_body = []
                continue

            outer_stmts.append(stmt)

        # Fallback if a file had an unclosed PROC block
        if in_proc and current_proc_name:
            instream_procs[current_proc_name] = (current_proc_operands, current_proc_body)

        expanded: List[JclLogicalStatement] = []
        active_symbols: Dict[str, str] = {}

        idx = 0
        total = len(outer_stmts)
        while idx < total:
            stmt = outer_stmts[idx]
            op = stmt.operation

            if op == "SET":
                active_symbols.update(
                    _parse_symbol_assignments(stmt.operands_raw, active_symbols)
                )
                idx += 1
                continue

            if op == "EXEC":
                resolved_ops = _substitute_symbols(stmt.operands_raw, active_symbols)
                step_type = "PGM"
                target = ""
                for tok in _split_operands(resolved_ops):
                    k, v = _parse_key_value(tok)
                    if k in ("PGM", "PROGRAM"):
                        step_type = "PGM"
                        target = v.upper()
                    elif k in ("PROC", "PROCEDURE"):
                        step_type = "PROC"
                        target = v.upper()
                    elif not target and "=" not in tok and not k.startswith("&"):
                        step_type = "PROC"
                        target = k.upper()

                if step_type == "PROC" and target in instream_procs:
                    proc_defaults_raw, proc_body = instream_procs[target]
                    proc_defaults = _parse_symbol_assignments(proc_defaults_raw, active_symbols)
                    exec_overrides = _parse_symbol_assignments(
                        resolved_ops,
                        active_symbols,
                        ignore_keys=_EXEC_RESERVED_KEYWORDS,
                    )
                    proc_symbols = {**active_symbols, **proc_defaults, **exec_overrides}

                    # Gather override DD groups immediately following EXEC
                    override_groups: Dict[Tuple[Optional[str], str], List[JclLogicalStatement]] = {}
                    last_override_key: Optional[Tuple[Optional[str], str]] = None
                    j = idx + 1
                    while j < total and outer_stmts[j].operation == "DD":
                        ov_stmt = outer_stmts[j]
                        if ov_stmt.name:
                            raw_name = ov_stmt.name.upper().strip()
                            if "." in raw_name:
                                pstep, dname = raw_name.split(".", 1)
                                last_override_key = (pstep.strip(), dname.strip())
                            else:
                                last_override_key = (None, raw_name)
                            override_groups[last_override_key] = [
                                ov_stmt.clone(
                                    name=last_override_key[1],
                                    operands_raw=_substitute_symbols(ov_stmt.operands_raw, proc_symbols),
                                )
                            ]
                        elif last_override_key is not None:
                            override_groups[last_override_key].append(
                                ov_stmt.clone(
                                    name="",
                                    operands_raw=_substitute_symbols(ov_stmt.operands_raw, proc_symbols),
                                )
                            )
                        j += 1

                    # Partition proc_body into step blocks + DD groups
                    proc_steps: List[Tuple[JclLogicalStatement, List[List[JclLogicalStatement]]]] = []
                    cur_pexec: Optional[JclLogicalStatement] = None
                    cur_dd_groups: List[List[JclLogicalStatement]] = []
                    for p_stmt in proc_body:
                        if p_stmt.operation == "EXEC":
                            if cur_pexec is not None:
                                proc_steps.append((cur_pexec, cur_dd_groups))
                            cur_pexec = p_stmt
                            cur_dd_groups = []
                        elif p_stmt.operation == "DD" and cur_pexec is not None:
                            if p_stmt.name or not cur_dd_groups:
                                cur_dd_groups.append([p_stmt])
                            else:
                                cur_dd_groups[-1].append(p_stmt)
                    if cur_pexec is not None:
                        proc_steps.append((cur_pexec, cur_dd_groups))

                    consumed_overrides: set[Tuple[Optional[str], str]] = set()
                    invoke_step = stmt.name.upper().strip()
                    for p_idx, (p_exec, p_dd_groups) in enumerate(proc_steps, start=1):
                        raw_p_name = p_exec.name.upper().strip() or f"PSTEP{p_idx:02d}"
                        expanded_name = f"{invoke_step}.{raw_p_name}" if invoke_step else raw_p_name
                        expanded.append(
                            p_exec.clone(
                                name=expanded_name,
                                operands_raw=_substitute_symbols(p_exec.operands_raw, proc_symbols),
                                proc_name=target,
                            )
                        )
                        for dd_grp in p_dd_groups:
                            dd_key_name = dd_grp[0].name.upper().strip()
                            ov_key: Optional[Tuple[Optional[str], str]] = None
                            if (raw_p_name, dd_key_name) in override_groups:
                                ov_key = (raw_p_name, dd_key_name)
                            elif p_idx == 1 and (None, dd_key_name) in override_groups:
                                ov_key = (None, dd_key_name)

                            if ov_key is not None:
                                consumed_overrides.add(ov_key)
                                expanded.extend(override_groups[ov_key])
                            else:
                                for d_stmt in dd_grp:
                                    expanded.append(
                                        d_stmt.clone(
                                            operands_raw=_substitute_symbols(d_stmt.operands_raw, proc_symbols),
                                        )
                                    )

                        # Append new DD overrides targeting this proc step
                        for ov_key, ov_stmts in override_groups.items():
                            if ov_key in consumed_overrides:
                                continue
                            if ov_key[0] == raw_p_name or (p_idx == 1 and ov_key[0] is None):
                                consumed_overrides.add(ov_key)
                                expanded.extend(ov_stmts)

                    idx = j
                    continue

                expanded.append(stmt.clone(operands_raw=resolved_ops))
                idx += 1
                continue

            if op == "DD":
                expanded.append(
                    stmt.clone(operands_raw=_substitute_symbols(stmt.operands_raw, active_symbols))
                )
            else:
                expanded.append(stmt)
            idx += 1

        return expanded

    def _build_job_model(self, logical_stmts: List[JclLogicalStatement]) -> JclJobModel:
        """Constructs JclJobModel hierarchy from logical statements."""
        logical_stmts = self._prepare_execution_stream(logical_stmts)
        job_name = Path(self.filename).stem.upper()
        job_card: Dict[str, Any] = {}
        job_comments: List[str] = []
        joblib: List[str] = []
        steps: List[JclStepNode] = []
        current_step: Optional[JclStepNode] = None
        active_passed_datasets: set[str] = set()

        job_start_line = 1
        job_end_line = len(self.lines)

        def _finalize_step(step: Optional[JclStepNode]) -> None:
            if not step:
                return
            # Extract STEPLIB datasets (only from STEPLIB and its direct concatenations)
            last_named_dd = ""
            for dd in step.dd_statements:
                dd_up = dd.dd_name.upper().strip()
                if not dd.is_concatenation and dd_up != "CONCAT":
                    last_named_dd = dd_up
                if last_named_dd == "STEPLIB" and dd.dsn:
                    step.steplib.append(dd.dsn)

            # Check if executing TSO monitor program (IKJEFT01/1A/1B) and resolve underlying COBOL
            if step.target in ("IKJEFT01", "IKJEFT1A", "IKJEFT1B", "IKJEFT1C"):
                sysin_dd = step.get_dd("SYSTSIN")
                if sysin_dd and sysin_dd.sysin_data:
                    act_prog, plan = _extract_tso_systsin(sysin_dd.sysin_data)
                    if act_prog:
                        step.actual_program = act_prog
                        step.db2_plan = plan

        for stmt in logical_stmts:
            op = stmt.operation

            if op == "JOB":
                if stmt.name:
                    job_name = stmt.name
                job_start_line = stmt.start_line
                tokens = _split_operands(stmt.operands_raw)
                for tok in tokens:
                    k, v = _parse_key_value(tok)
                    if v:
                        job_card[k] = v
                    elif not job_card.get("account"):
                        job_card["account"] = k
                job_comments.extend(stmt.comments)

            elif op == "EXEC":
                _finalize_step(current_step)

                step_name = stmt.name or f"STEP{len(steps)+1:02d}"
                step_type = "PGM"
                target = ""
                parm: Optional[str] = None
                cond: Optional[str] = None

                tokens = _split_operands(stmt.operands_raw)
                for tok in tokens:
                    k, v = _parse_key_value(tok)
                    if k in ("PGM", "PROGRAM"):
                        step_type = "PGM"
                        target = v.upper()
                    elif k in ("PROC", "PROCEDURE"):
                        step_type = "PROC"
                        target = v.upper()
                    elif k == "PARM":
                        parm = v
                    elif k == "COND":
                        cond = v
                    elif not target and not k.startswith("&"):
                        step_type = "PROC"
                        target = k.upper()

                current_step = JclStepNode(
                    name=step_name,
                    step_type=step_type,
                    target=target,
                    proc_name=stmt.proc_name,
                    parm=parm,
                    cond=cond,
                    comments=list(stmt.comments),
                    raw_text="\n".join(stmt.raw_lines),
                    location=SourceLocation(
                        start_line=stmt.start_line,
                        end_line=stmt.end_line,
                        source_file=self.filename,
                    ),
                )
                steps.append(current_step)

            elif op == "DD":
                dd_name = stmt.name
                is_concatenation = not bool(dd_name)
                dsn: Optional[str] = None
                disp: List[str] = []
                unit: Optional[str] = None
                space: Optional[str] = None
                sysout: Optional[str] = None
                is_dummy = False
                is_inline = bool(stmt.inline_data is not None)

                tokens = _split_operands(stmt.operands_raw)
                for tok in tokens:
                    tok_clean = tok.strip()
                    if tok_clean.upper() == "DUMMY":
                        is_dummy = True
                        continue
                    if tok_clean == "*":
                        is_inline = True
                        continue

                    k, v = _parse_key_value(tok)
                    if k in ("DSN", "DSNAME"):
                        dsn = v.upper()
                    elif k == "DISP":
                        disp = _parse_disp(v)
                    elif k == "UNIT":
                        unit = v.upper()
                    elif k == "SPACE":
                        space = v
                    elif k == "SYSOUT":
                        sysout = v

                dsn_clean = dsn.upper().strip() if dsn else None
                clean_disp = [d.upper().strip() for d in disp]
                normal_disp = clean_disp[1] if len(clean_disp) > 1 and clean_disp[1] else ""

                is_temp = False
                if dsn_clean:
                    if dsn_clean.startswith("&") or dsn_clean.startswith("*."):
                        is_temp = True
                    elif dsn_clean in active_passed_datasets:
                        is_temp = True
                    elif normal_disp == "PASS":
                        is_temp = True

                # If this DSN is an active passed dataset and DISP was omitted,
                # default DISP to (OLD,PASS) according to standard JCL rules
                if dsn_clean and dsn_clean in active_passed_datasets and not disp:
                    disp = ["OLD", "PASS"]
                    clean_disp = ["OLD", "PASS"]

                if normal_disp == "PASS" and dsn_clean:
                    active_passed_datasets.add(dsn_clean)
                elif normal_disp in ("DELETE", "UNCATLG", "CATLG", "KEEP") and dsn_clean:
                    active_passed_datasets.discard(dsn_clean)

                io_type = _infer_io_type(
                    dd_name=dd_name,
                    dsn=dsn,
                    disp=disp,
                    is_inline=is_inline,
                    is_sysout=bool(sysout),
                    is_dummy=is_dummy,
                )

                base_dsn, gdg_gen = split_gdg_dsn(dsn)
                dd_node = JclDdStatementNode(
                    dd_name=dd_name if dd_name else "CONCAT",
                    dsn=dsn,
                    base_dsn=base_dsn,
                    gdg_generation=gdg_gen,
                    disp=disp,
                    io_type=io_type,
                    is_temporary=is_temp,
                    unit=unit,
                    space=space,
                    sysout=sysout,
                    sysin_data=stmt.inline_data,
                    is_concatenation=is_concatenation,
                    raw_text="\n".join(stmt.raw_lines),
                    location=SourceLocation(
                        start_line=stmt.start_line,
                        end_line=stmt.end_line,
                        source_file=self.filename,
                    ),
                )

                if current_step:
                    current_step.dd_statements.append(dd_node)
                else:
                    # Job-level DD (e.g. JOBLIB)
                    if dd_name.upper() == "JOBLIB" or is_concatenation:
                        if dsn:
                            joblib.append(dsn)

        # Finalize the last step
        _finalize_step(current_step)

        return JclJobModel(
            job_name=job_name,
            job_card=job_card,
            joblib=joblib,
            comments=job_comments,
            steps=steps,
            source_file=self.filename,
            raw_source=self.source_text,
            location=SourceLocation(
                start_line=job_start_line,
                end_line=job_end_line,
                source_file=self.filename,
            ),
        )


def parse_jcl_file(file_path: Union[str, Path]) -> JclJobModel:
    """Parses a JCL source file into a canonical JclJobModel."""
    p = Path(file_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"JCL file not found: {p}")
    text = p.read_text(encoding="utf-8", errors="replace")
    parser = JclParser(text, filename=p.name)
    return parser.parse()


def parse_jcl(
    input_file: Union[str, Path],
    cache_manager: Optional[Any] = None,
) -> JclJobModel:
    """
    Parses a JCL source file, optionally utilizing CacheManager to bypass re-parsing.
    """
    p = Path(input_file).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"JCL file not found: {p}")

    if cache_manager and getattr(cache_manager, "enabled", False):
        from cobolscope.cache import compute_file_sha256
        content_sha = compute_file_sha256(p)
        jcl_cache_dir = cache_manager.cache_dir / "jcl"
        cas_file = jcl_cache_dir / f"{content_sha}_v{JCL_SCHEMA_VERSION}.json"

        if cas_file.is_file() and cas_file.stat().st_size > 0:
            try:
                data = json.loads(cas_file.read_text(encoding="utf-8"))
                return JclJobModel.from_dict(data)
            except Exception:
                pass

        # Parse freshly
        model = parse_jcl_file(p)
        try:
            jcl_cache_dir.mkdir(parents=True, exist_ok=True)
            cas_file.write_text(json.dumps(model.to_dict(), indent=2), encoding="utf-8")
        except Exception:
            pass
        return model

    return parse_jcl_file(p)


def parse_jcl_batch(
    jcl_files: List[Union[str, Path]],
    cache_manager: Optional[Any] = None,
) -> Dict[str, JclJobModel]:
    """
    Parses multiple JCL files and returns a dictionary mapping absolute file path strings
    to JclJobModel instances.
    """
    results: Dict[str, JclJobModel] = {}
    for f in jcl_files:
        p = Path(f).resolve()
        results[str(p)] = parse_jcl(p, cache_manager=cache_manager)
    return results
