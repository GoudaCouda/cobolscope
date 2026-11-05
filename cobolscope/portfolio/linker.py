"""
cobolscope.portfolio.linker
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Mainframe Cross-Reference Linker.
Correlates JCL batch execution pipelines with COBOL programs, matching:
1. JCL EXEC PGM=<NAME> <-> COBOL PROGRAM-ID <NAME>
2. JCL DD <NAME> DSN=<DSN> <-> COBOL SELECT <FILE> ASSIGN TO <NAME>
3. Inter-job dataset producer/consumer lineage graphs.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Set

from cobolscope.models.jcl import DatasetIOType, JclJobModel
from cobolscope.models.program import ProgramModel
from .models import (
    DatasetLineageNode,
    DatasetReference,
    PortfolioModel,
    PortfolioSummary,
    ProgramFileMapping,
    ProgramJclBinding,
)

# Mainframe device prefixes commonly prepended in ASSIGN TO clauses
# e.g. "SELECT MYFILE ASSIGN TO UT-S-INPUT01" -> "INPUT01"
_RE_ASSIGN_CLEAN = re.compile(r"^(?:(?:UT|DA|UR|SQ)-(?:S|D|I|R)-)?(.+)$", re.IGNORECASE)


def clean_assign_to(assign_to: Optional[str]) -> str:
    """Strips mainframe device qualifiers and quotes from COBOL ASSIGN TO names."""
    if not assign_to:
        return ""
    val = assign_to.strip().strip("'\"").strip().upper()
    match = _RE_ASSIGN_CLEAN.match(val)
    if match:
        return match.group(1).strip()
    return val


def link_portfolio(
    programs: Sequence[ProgramModel],
    jobs: Sequence[JclJobModel],
) -> PortfolioModel:
    """
    Links a collection of COBOL programs and JCL batch jobs into a unified
    PortfolioModel with resolved execution paths and physical dataset lineage.
    """
    programs_map: Dict[str, ProgramModel] = {}
    for p in programs:
        pid = (p.program_id or "").upper().strip()
        if pid:
            programs_map[pid] = p

    jobs_map: Dict[str, JclJobModel] = {}
    for j in jobs:
        jname = (j.job_name or "").upper().strip()
        if jname:
            jobs_map[jname] = j

    bindings: Dict[str, ProgramJclBinding] = {
        pid: ProgramJclBinding(program_id=pid) for pid in programs_map
    }
    lineage: Dict[str, DatasetLineageNode] = {}

    total_steps = 0
    all_datasets: Set[str] = set()

    # 1. Walk JCL jobs and link steps to programs & datasets
    for jname, job in jobs_map.items():
        for step in job.steps:
            total_steps += 1
            target_prog = (step.target or "").upper().strip()
            # If target didn't match directly, check if resolved actual_program exists (e.g. TSO IKJEFT01)
            if target_prog not in programs_map and step.actual_program:
                act = step.actual_program.upper().strip()
                if act in programs_map:
                    target_prog = act

            is_linked = target_prog in programs_map
            prog = programs_map.get(target_prog)

            if is_linked:
                binding = bindings[target_prog]
                binding.invoked_by.append({
                    "job": job.job_name,
                    "step": step.name,
                    "parm": step.parm or "",
                    "cond": step.cond or "",
                })

            # Check DD statements
            for dd in step.dd_statements:
                dsn = dd.dsn
                if not dsn:
                    continue

                dsn_clean = dsn.upper().strip()
                all_datasets.add(dsn_clean)

                # Intra-step scratch files (e.g. SORTWK*, (NEW,DELETE)) are not inter-job assets
                if dd.io_type == DatasetIOType.SCRATCH:
                    continue

                if dsn_clean not in lineage:
                    lineage[dsn_clean] = DatasetLineageNode(
                        dsn=dsn_clean,
                        is_temporary=dsn_clean.startswith("&&") or dd.io_type == DatasetIOType.TEMPORARY,
                    )

                ref = DatasetReference(
                    job_name=job.job_name,
                    step_name=step.name,
                    program_id=target_prog if is_linked else None,
                    dd_name=dd.dd_name,
                    disp=dd.disp,
                    io_type=dd.io_type,
                )

                eff_dir = getattr(dd, "effective_direction", dd.io_type)
                if eff_dir in (DatasetIOType.OUTPUT, DatasetIOType.INOUT):
                    lineage[dsn_clean].producers.append(ref)
                elif eff_dir == DatasetIOType.INPUT:
                    lineage[dsn_clean].consumers.append(ref)

                # Match with COBOL file control entries
                if prog and prog.file_control:
                    for fc in prog.file_control:
                        fc_assign = clean_assign_to(fc.assign_to)
                        if fc_assign and fc_assign == dd.dd_name.upper().strip():
                            binding = bindings[target_prog]
                            binding.file_mappings.append(ProgramFileMapping(
                                select_name=fc.select_name,
                                assign_to=fc.assign_to or fc_assign,
                                dd_name=dd.dd_name,
                                dsn=dsn_clean,
                                job_name=job.job_name,
                                step_name=step.name,
                                io_type=dd.io_type,
                            ))

    linked_count = sum(1 for b in bindings.values() if b.invoked_by)

    summary = PortfolioSummary(
        total_jobs=len(jobs_map),
        total_steps=total_steps,
        total_programs=len(programs_map),
        total_datasets=len(all_datasets),
        linked_programs=linked_count,
    )

    return PortfolioModel(
        jobs=jobs_map,
        programs=programs_map,
        bindings=bindings,
        lineage=lineage,
        summary=summary,
    )
