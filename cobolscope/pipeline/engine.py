"""
cobolscope.pipeline.engine
~~~~~~~~~~~~~~~~~~~~~~~~~~

Deep Analysis Pipeline Engine unifying target discovery, content-addressed caching,
subprocess parsing, mainframe cross-referencing, artifact generation, and portal synthesis.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Union

from cobolscope.assets import AssetMode, copy_static_assets, resolve_asset_mode
from cobolscope.cache import CacheManager
from cobolscope.dictionary import generate_data_dictionary
from cobolscope.graph import build_procedure_cfg, generate_call_graph, GraphConfig
from cobolscope.graph.jcl_graph import render_jcl_graph_json
from cobolscope.models import ParagraphNode, ProgramModel
from cobolscope.models.jcl import JclJobModel
from cobolscope.parser import parse_jcl
from cobolscope.parser.runner import parse, parse_batch
from cobolscope.portal import generate_portal
from cobolscope.portfolio import link_portfolio
from cobolscope.portfolio.models import PortfolioModel
from cobolscope.reachability import PushdownReachabilityAnalyzer

from .models import (
    JobResult,
    PipelineConfig,
    PipelineResult,
    ProgramResult,
    ProgressEvent,
    ProgressEventType,
)

logger = logging.getLogger(__name__)

COBOL_EXTENSIONS = (".cbl", ".cob", ".cobol")
JCL_EXTENSIONS = (".jcl", ".job", ".cntl")


def _is_windows() -> bool:
    return os.name == "nt"


def resolve_output_path(raw_path: Union[str, Path]) -> Tuple[Path, Optional[str]]:
    """
    Resolves an output destination path cleanly across platforms.
    On Windows, interprets accidental leading-slash paths without a drive letter
    or UNC prefix (e.g. '/output_full') relative to the current working directory.
    """
    if _is_windows():
        raw_str = str(raw_path).strip()
        if raw_str.startswith(("/", "\\")) and not raw_str.startswith("\\\\") and not PureWindowsPath(raw_str).drive:
            rel = raw_str.lstrip("/\\")
            resolved = (Path.cwd() / rel).resolve() if rel else Path.cwd().resolve()
            return (
                resolved,
                f"Interpreting Windows leading-slash path '{raw_str}' relative to current directory -> '{resolved}' (pass an explicit drive letter like 'C:\\{rel}' to target the drive root).",
            )
    return (Path(raw_path).resolve(), None)


class AnalysisPipeline:
    """
    Unified Analysis Pipeline executing end-to-end analysis on single programs,
    standalone JCL jobs, or entire mainframe repositories.
    """

    def __init__(self, config: Optional[PipelineConfig] = None) -> None:
        self.config = config or PipelineConfig()

    @classmethod
    def run(
        cls,
        target: Union[str, Path],
        config: Optional[PipelineConfig] = None,
        output_dir: Optional[Union[str, Path]] = None,
        on_progress: Optional[Callable[[ProgressEvent], None]] = None,
    ) -> PipelineResult:
        """Convenience method executing the pipeline directly."""
        pipeline = cls(config=config)
        return pipeline.execute(target=target, output_dir=output_dir, on_progress=on_progress)

    def execute(
        self,
        target: Union[str, Path],
        output_dir: Optional[Union[str, Path]] = None,
        on_progress: Optional[Callable[[ProgressEvent], None]] = None,
    ) -> PipelineResult:
        """
        Executes analysis against the target path.
        """
        start_time = time.perf_counter()
        target_path = Path(target).resolve()
        if not target_path.exists():
            raise FileNotFoundError(f"Target path not found: {target_path}")

        is_batch = target_path.is_dir()

        def emit(event_type: ProgressEventType, message: str, level: str = "INFO", payload: Optional[Dict[str, Any]] = None, target_name: Optional[str] = None):
            if on_progress:
                evt = ProgressEvent(
                    event_type=event_type,
                    message=message,
                    target=target_name,
                    level=level,
                    payload=payload or {},
                )
                try:
                    on_progress(evt)
                except Exception:
                    pass
            elif level == "ERROR":
                logger.error(message)
            elif level == "WARNING":
                logger.warning(message)
            elif level == "VERBOSE":
                logger.debug(message)
            else:
                logger.info(message)

        # 1. Target discovery
        cobol_files, jcl_files, is_single_json = self._discover_targets(target_path)
        emit(
            ProgressEventType.TARGET_DISCOVERED,
            f"Discovered {len(cobol_files)} COBOL programs and {len(jcl_files)} JCL jobs.",
            payload={"cobol_count": len(cobol_files), "jcl_count": len(jcl_files)},
        )

        if not cobol_files and not jcl_files and not is_single_json:
            emit(
                ProgressEventType.LOG_MESSAGE,
                f"No COBOL ({', '.join(COBOL_EXTENSIONS)}) or JCL ({', '.join(JCL_EXTENSIONS)}) source files found in {target_path}",
                level="ERROR",
            )
            return PipelineResult(target_path=target_path, is_batch=is_batch)

        # 2. Output directory and assets setup
        out_dir: Optional[Path] = None
        out_file: Optional[Path] = None
        if output_dir:
            out_p, out_note = resolve_output_path(output_dir)
            if out_note:
                emit(ProgressEventType.LOG_MESSAGE, out_note, level="WARNING")
            if is_batch:
                out_dir = out_p
            else:
                if not out_p.is_dir() and out_p.suffix:
                    out_file = out_p
                    out_dir = out_p.parent
                else:
                    out_dir = out_p
            out_dir.mkdir(parents=True, exist_ok=True)
        elif is_batch:
            out_dir = (Path("output") / target_path.name).resolve()
            out_dir.mkdir(parents=True, exist_ok=True)

        # Effective artifact flags & single-file portal resolution
        gen_graph = bool(self.config.generate_graph)
        gen_dict = bool(self.config.generate_dictionary)
        gen_reach = bool(self.config.generate_reachability or self.config.save_transitions)
        cfg_target = self.config.cfg_target
        requested_count = sum([gen_graph, gen_dict, gen_reach, bool(cfg_target)])

        if not is_batch and (cobol_files or is_single_json) and out_dir is not None:
            if requested_count == 0 and (out_file is None or out_file.suffix.lower() in (".html", ".htm")):
                gen_graph = True
                gen_dict = True
                requested_count = 2

        single_file_direct = bool(not is_batch and out_file is not None and requested_count == 1)
        if self.config.generate_portal is not None:
            should_gen_portal = bool(self.config.generate_portal)
        else:
            should_gen_portal = bool(
                is_batch
                or (
                    (cobol_files or is_single_json)
                    and out_dir is not None
                    and not single_file_direct
                    and (gen_graph or gen_dict)
                )
            )

        portal_dest: Optional[Path] = None
        if should_gen_portal and out_dir is not None:
            if not is_batch and out_file is not None and out_file.suffix.lower() in (".html", ".htm"):
                portal_dest = out_file
            else:
                portal_dest = out_dir / "index.html"

        ir_dir: Optional[Path] = (out_dir / "ir") if out_dir else None
        if ir_dir:
            ir_dir.mkdir(parents=True, exist_ok=True)

        # Static assets
        effective_asset_mode = resolve_asset_mode(
            self.config.asset_mode,
            is_batch=is_batch,
            output_path=out_file if out_file else out_dir,
        )
        if effective_asset_mode == AssetMode.EXTERNAL and out_dir:
            assets_dir = out_dir / "assets"
            copy_static_assets(assets_dir, portal_only=should_gen_portal)
            emit(ProgressEventType.LOG_MESSAGE, f"Copied static assets to {assets_dir}", level="VERBOSE")

        # 3. Cache setup
        cache_dir = self.config.cache_dir
        if cache_dir:
            cache_dir, cache_note = resolve_output_path(cache_dir)
            if cache_note:
                emit(ProgressEventType.LOG_MESSAGE, cache_note, level="WARNING")
        else:
            if out_dir:
                cache_dir = out_dir / ".cache"
            else:
                cache_dir = Path(".cache").resolve()
        native_parser = self.config.native_parser
        cache_manager = CacheManager(cache_dir=cache_dir, enabled=not self.config.no_cache)
        if self.config.clear_cache:
            cache_manager.clear_cache()
            emit(ProgressEventType.LOG_MESSAGE, f"Purged cache directory: {cache_dir}", level="VERBOSE")

        # 4. Parsing COBOL sources
        parser_config = {
            "parser": (
                f"native:{Path(native_parser).resolve()}"
                if native_parser is not None
                else "native:bundled"
            ),
            "format": self.config.format,
            "copybook_dirs": [str(Path(d).resolve()) for d in self.config.copybook_dirs],
            "copybook_exts": list(self.config.copybook_exts),
            "ignore_syntax_errors": self.config.ignore_syntax_errors,
        }

        program_results: Dict[str, ProgramResult] = {}
        hydrated_programs: List[ProgramModel] = []

        if is_single_json:
            # Single JSON AST file target
            json_text = target_path.read_text(encoding="utf-8")
            model = ProgramModel.from_json(json_text)
            prog_id = model.program_id or target_path.stem
            prog_res = ProgramResult(
                program_id=prog_id,
                source_path=target_path,
                status="SUCCESS",
                model=model,
            )
            program_results[prog_id] = prog_res
            hydrated_programs.append(model)
        elif is_batch:
            # Batch parsing with native parallel manifest runner and CAS cache
            batch_ir_paths: Dict[str, Path] = {}
            if cobol_files:
                dirty_files, batch_ir_paths = cache_manager.filter_dirty_files(
                    cobol_files, ir_dir or cache_dir, parser_config
                )
                emit(
                    ProgressEventType.CACHE_EVALUATED,
                    f"Cache evaluated: {len(batch_ir_paths)} hits, {len(dirty_files)} dirty files requiring parse.",
                    payload={"cached": len(batch_ir_paths), "dirty": len(dirty_files)},
                )

                if dirty_files:
                    cached_count = len(batch_ir_paths)
                    if cached_count > 0:
                        emit(
                            ProgressEventType.CACHE_EVALUATED,
                            f"Incremental parse: {len(dirty_files)} modified/new files, {cached_count} cache hits.",
                            payload={"cached": cached_count, "dirty": len(dirty_files)},
                        )
                    else:
                        emit(
                            ProgressEventType.PARSE_STARTED,
                            "Parsing COBOL sources via cobol-rs native parser...",
                        )

                    parse_start = time.perf_counter()

                    def on_parser_bridge_progress(channel: str, line: str):
                        if line.startswith("PARSED: "):
                            emit(ProgressEventType.PROGRAM_PARSED, f"[OK] {line[len('PARSED: '):]}")
                        elif line.startswith("ERROR: "):
                            emit(ProgressEventType.LOG_MESSAGE, f"[ERR] {line[len('ERROR: '):]}", level="ERROR")
                        elif line.startswith("WARNING: "):
                            emit(ProgressEventType.LOG_MESSAGE, f"[WARN] {line[len('WARNING: '):]}", level="WARNING")
                        else:
                            emit(ProgressEventType.LOG_MESSAGE, f"[Parser {channel}] {line}", level="VERBOSE")

                    freshly_parsed = parse_batch(
                        input_files=dirty_files,
                        output_dir=ir_dir or cache_dir,
                        format=self.config.format,
                        copybook_dirs=self.config.copybook_dirs if self.config.copybook_dirs else None,
                        copybook_exts=self.config.copybook_exts if self.config.copybook_exts else None,
                        ignore_syntax_errors=self.config.ignore_syntax_errors,
                        on_progress=on_parser_bridge_progress,
                        native_parser=native_parser,
                    )
                    parse_dur = (time.perf_counter() - parse_start) * 1000
                    emit(
                        ProgressEventType.LOG_MESSAGE,
                        f"Native batch parsing completed in {parse_dur:.2f} ms "
                        f"({len(freshly_parsed)}/{len(dirty_files)} parsed)",
                    )
                    for src_k, json_p in freshly_parsed.items():
                        cache_manager.store_cached_ir(src_k, json_p, parser_config)
                        batch_ir_paths[src_k] = json_p
                else:
                    emit(
                        ProgressEventType.CACHE_EVALUATED,
                        f"All {len(cobol_files)} COBOL sources up-to-date in cache. Bypassing parse.",
                        payload={"cached": len(cobol_files), "dirty": 0},
                    )

            # Hydrate ProgramModels
            for c_file in cobol_files:
                s_key = str(c_file.resolve())
                j_file = batch_ir_paths.get(s_key)
                if not j_file or not j_file.exists():
                    p_res = ProgramResult(
                        program_id=c_file.stem,
                        source_path=c_file,
                        status="FAILED",
                        error="Failed during COBOL AST extraction or missing copybook",
                    )
                    program_results[c_file.stem] = p_res
                    continue

                try:
                    raw_dict = json.loads(j_file.read_text(encoding="utf-8"))
                    m = ProgramModel.from_dict(raw_dict)
                    pid = m.program_id or c_file.stem
                    p_res = ProgramResult(
                        program_id=pid,
                        source_path=c_file,
                        status="SUCCESS",
                        model=m,
                    )
                    if out_dir:
                        rel_ir = str(j_file.relative_to(out_dir)).replace("\\", "/")
                        p_res.artifacts["ir"] = rel_ir
                    program_results[pid] = p_res
                    hydrated_programs.append(m)
                except Exception as e:
                    p_res = ProgramResult(
                        program_id=c_file.stem,
                        source_path=c_file,
                        status="FAILED",
                        error=str(e),
                    )
                    program_results[c_file.stem] = p_res

        elif cobol_files:
            # Single COBOL file parsing
            c_file = cobol_files[0]
            emit(ProgressEventType.PARSE_STARTED, f"Parsing single source: {c_file.name}")
            try:
                raw_dict = parse(
                    input_file=c_file,
                    format=self.config.format,
                    copybook_dirs=self.config.copybook_dirs if self.config.copybook_dirs else None,
                    copybook_exts=self.config.copybook_exts if self.config.copybook_exts else None,
                    ignore_syntax_errors=self.config.ignore_syntax_errors,
                    cache_manager=cache_manager,
                    native_parser=native_parser,
                )
                m = ProgramModel.from_dict(raw_dict)
                pid = m.program_id or c_file.stem
                p_res = ProgramResult(
                    program_id=pid,
                    source_path=c_file,
                    status="SUCCESS",
                    model=m,
                )
                if out_file and not (gen_graph or gen_dict or gen_reach or cfg_target):
                    out_file.write_text(json.dumps(raw_dict, indent=2), encoding="utf-8")
                    p_res.artifacts["ir"] = str(out_file)
                elif out_dir:
                    ir_dest = (ir_dir or out_dir) / f"{pid}.json"
                    ir_dest.write_text(json.dumps(raw_dict, indent=2), encoding="utf-8")
                    p_res.artifacts["ir"] = str(ir_dest.relative_to(out_dir)).replace("\\", "/")
                program_results[pid] = p_res
                hydrated_programs.append(m)
            except Exception as e:
                p_res = ProgramResult(
                    program_id=c_file.stem,
                    source_path=c_file,
                    status="FAILED",
                    error=str(e),
                )
                program_results[c_file.stem] = p_res

        # 5. Parsing JCL batch jobs
        job_results: Dict[str, JobResult] = {}
        hydrated_jobs: List[JclJobModel] = []
        known_progs = [p.program_id for p in hydrated_programs if p.program_id]

        if jcl_files:
            emit(ProgressEventType.PARSE_STARTED, f"Parsing {len(jcl_files)} JCL batch jobs...")
            for j_idx, jcl_path in enumerate(jcl_files, 1):
                try:
                    job_model = parse_jcl(jcl_path, cache_manager=cache_manager)
                    j_name = job_model.job_name or jcl_path.stem
                    j_res = JobResult(
                        job_name=j_name,
                        source_path=jcl_path,
                        status="SUCCESS",
                        model=job_model,
                    )

                    if out_dir:
                        jcl_ir_filename = f"{j_name}_jcl.json"
                        (out_dir / jcl_ir_filename).write_text(json.dumps(job_model.to_dict(), indent=2), encoding="utf-8")
                        j_res.artifacts["ir"] = jcl_ir_filename

                        jcl_graph_filename = f"{j_name}_jcl_graph.json"
                        (out_dir / jcl_graph_filename).write_text(render_jcl_graph_json(job_model), encoding="utf-8")
                        j_res.artifacts["graph"] = jcl_graph_filename

                        jcl_src_filename = f"{j_name}.jcl.txt"
                        (out_dir / jcl_src_filename).write_text(jcl_path.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
                        j_res.artifacts["source"] = jcl_src_filename

                    job_results[j_name] = j_res
                    hydrated_jobs.append(job_model)
                    emit(ProgressEventType.JOB_PARSED, f"[{j_idx}/{len(jcl_files)}] {j_name}: {len(job_model.steps)} steps parsed")
                except Exception as e:
                    j_res = JobResult(
                        job_name=jcl_path.stem,
                        source_path=jcl_path,
                        status="FAILED",
                        error=str(e),
                    )
                    job_results[jcl_path.stem] = j_res
                    emit(ProgressEventType.LOG_MESSAGE, f"Error parsing JCL file {jcl_path.name}: {e}", level="WARNING")

        # 6. Portfolio Cross-Reference Linking
        portfolio: Optional[PortfolioModel] = None
        portfolio_dict: Optional[Dict[str, Any]] = None
        if (hydrated_programs and hydrated_jobs) or ((is_batch or should_gen_portal) and hydrated_programs):
            emit(ProgressEventType.PORTFOLIO_LINKED, "Cross-referencing JCL batch jobs with COBOL programs, calls, copybooks, and datasets...")
            portfolio = link_portfolio(hydrated_programs, hydrated_jobs)
            portfolio_dict = {
                "summary": portfolio.summary.model_dump(mode="json"),
                "lineage": {k: v.model_dump(mode="json") for k, v in portfolio.lineage.items()},
                "call_bindings": [c.model_dump(mode="json") for c in portfolio.call_bindings],
                "utility_bridges": [u.model_dump(mode="json") for u in portfolio.utility_bridges],
                "copybook_usages": {k: v.model_dump(mode="json") for k, v in portfolio.copybook_usages.items()},
                "datastore_lineage": {k: v.model_dump(mode="json") for k, v in portfolio.datastore_lineage.items()},
            }
            emit(
                ProgressEventType.PORTFOLIO_LINKED,
                f"Portfolio linked: {portfolio.summary.linked_programs}/{len(hydrated_programs)} programs bound to JCL jobs, {portfolio.summary.total_datasets} datasets mapped.",
                payload=portfolio_dict,
            )

        # 7. Artifact Generation
        self._generate_artifacts(
            is_batch=is_batch,
            program_results=program_results,
            out_dir=out_dir,
            out_file=out_file,
            portfolio=portfolio,
            effective_asset_mode=effective_asset_mode,
            emit=emit,
            gen_graph=gen_graph,
            gen_dict=gen_dict,
            gen_reach=gen_reach,
            cfg_target=cfg_target,
            single_file_direct=single_file_direct,
            build_portal_html=should_gen_portal,
            portal_dest=portal_dest,
        )

        # 8. Portal Generation (for batch mode or multi-artifact single-file portal)
        manifest_data: Optional[Dict[str, Any]] = None
        portal_file: Optional[Path] = None

        if should_gen_portal and out_dir and portal_dest is not None:
            data_dir = out_dir / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            manifest_programs = []
            for p_res in program_results.values():
                if p_res.status == "FAILED" or not p_res.model:
                    err_msg = p_res.error if (p_res.error and str(p_res.error).strip().lower() not in ("null", "none", "unknown")) else "Failed during native AST extraction or missing copybook"
                    manifest_programs.append({
                        "program_id": p_res.program_id,
                        "status": "FAILED",
                        "error": err_msg,
                        "artifacts": {},
                    })
                else:
                    m = p_res.model
                    prog_file_mappings = [m_entry.model_dump(mode="json") for m_entry in portfolio.get_program_datasets(p_res.program_id)] if portfolio else []
                    prog_invocations = [inv.to_manifest_dict() for inv in portfolio.get_program_jobs(p_res.program_id)] if portfolio else []
                    total_stmts = sum(len(p.statements) for p in m.paragraphs)
                    unit_key = f"program:{p_res.program_id}"
                    unit_filename = f"{p_res.program_id}.js"
                    unit_payload: Dict[str, Any] = {
                        "unit_type": "program",
                        "program_id": p_res.program_id,
                        "source": m.source_code or "",
                    }
                    if gen_dict:
                        try:
                            from cobolscope.dictionary import DataDictionaryGenerator

                            dict_payload = DataDictionaryGenerator(
                                m,
                                hide_fillers=self.config.hide_fillers,
                                source_code=m.source_code,
                                file_mappings=prog_file_mappings,
                            ).to_portal_dict()
                            unit_payload["data_dictionary"] = dict_payload
                            cpy_sources = self._collect_copybook_sources(
                                p_res.source_path,
                                dict_payload.get("dictionary_rows", []),
                            )
                            if cpy_sources:
                                unit_payload["copybook_sources"] = cpy_sources
                        except Exception as exc:
                            logger.warning(
                                "Data dictionary unit payload failed for %s: %s",
                                p_res.program_id,
                                exc,
                            )
                    if gen_graph:
                        try:
                            from cobolscope.graph.builder import CallGraphBuilder
                            from cobolscope.graph.models import GraphConfig
                            from cobolscope.graph.renderers import build_call_graph_portal_payload

                            g_cfg = GraphConfig(
                                hide_fallthrough=not self.config.show_fallthrough,
                                collapse_exits=self.config.collapse_exits,
                                enable_clustering=self.config.enable_clustering,
                                cluster_mode=self.config.cluster_mode,
                                compact_nodes=not self.config.detailed_nodes,
                                concentrate=self.config.concentrate,
                                splines=self.config.splines,
                                initial_engine=self.config.graph_engine,
                                hide_error_traps=not self.config.show_error_traps,
                                enable_cloning=self.config.enable_cloning,
                                clone_mode=self.config.clone_mode,
                                clone_threshold=self.config.clone_threshold,
                                ranker=self.config.ranker,
                                nodesep=self.config.nodesep,
                                ranksep=self.config.ranksep,
                                dynamic_heuristics=self.config.dynamic_heuristics,
                            )
                            cg_model = CallGraphBuilder(
                                config=g_cfg, rules=self.config.rules
                            ).build(m)
                            unit_payload["call_graph"] = build_call_graph_portal_payload(
                                cg_model, config=g_cfg
                            )
                        except Exception as exc:
                            logger.warning(
                                "Call graph unit payload failed for %s: %s",
                                p_res.program_id,
                                exc,
                            )
                    safe_unit_json = json.dumps(unit_payload, separators=(",", ":")).replace("</", "<\\/")
                    (data_dir / unit_filename).write_text(
                        f"window.__COBOLSCOPE_LOAD_UNIT__({json.dumps(unit_key)}, {safe_unit_json});\n",
                        encoding="utf-8",
                    )
                    p_res.artifacts["unit_data"] = f"data/{unit_filename}"
                    manifest_programs.append({
                        "program_id": p_res.program_id,
                        "total_paragraphs": len(m.paragraphs),
                        "total_statements": total_stmts,
                        "status": "SUCCESS",
                        "jcl_invocations": prog_invocations,
                        "file_mappings": prog_file_mappings,
                        "artifacts": p_res.artifacts,
                    })

            manifest_jobs = []
            for j_res in job_results.values():
                if j_res.status == "SUCCESS" and j_res.model:
                    j_model = j_res.model
                    progs_run = [s.target for s in j_model.steps if s.step_type == "PGM" and s.target]
                    unit_key = f"job:{j_res.job_name}"
                    unit_filename = f"job_{j_res.job_name}.js"
                    job_src = ""
                    if out_dir and j_res.artifacts.get("source"):
                        src_path = out_dir / j_res.artifacts["source"]
                        if src_path.is_file():
                            job_src = src_path.read_text(encoding="utf-8", errors="replace")
                    from cobolscope.graph.jcl_graph import render_jcl_cytoscape_elements

                    unit_payload: Dict[str, Any] = {
                        "unit_type": "job",
                        "job_name": j_res.job_name,
                        "source": job_src,
                        "programs_executed": progs_run,
                        "jcl_graph": render_jcl_cytoscape_elements(j_model),
                        "jcl_model": j_model.to_dict(),
                    }
                    safe_unit_json = json.dumps(unit_payload, separators=(",", ":")).replace("</", "<\\/")
                    (data_dir / unit_filename).write_text(
                        f"window.__COBOLSCOPE_LOAD_UNIT__({json.dumps(unit_key)}, {safe_unit_json});\n",
                        encoding="utf-8",
                    )
                    j_res.artifacts["unit_data"] = f"data/{unit_filename}"
                    manifest_jobs.append({
                        "job_name": j_res.job_name,
                        "source_file": j_res.source_path.name,
                        "steps_count": len(j_model.steps),
                        "programs_executed": progs_run,
                        "artifacts": j_res.artifacts,
                    })

            total_dur_ms = round((time.perf_counter() - start_time) * 1000, 2)
            batch_summary: Dict[str, Any] = {
                "source_directory": str(target_path),
                "total_programs_found": len(cobol_files),
                "succeeded": sum(1 for p in program_results.values() if p.status == "SUCCESS"),
                "failed": sum(1 for p in program_results.values() if p.status == "FAILED"),
                "total_jobs_found": len(jcl_files),
                "format": self.config.format,
                "duration_ms": total_dur_ms,
            }

            if portfolio is not None:
                portfolio_graph = portfolio.to_portfolio_graph()
                graph_dict = portfolio_graph.to_compact_dict()
                graph_json_path = out_dir / "portfolio_graph.json"
                graph_json_text = json.dumps(graph_dict, separators=(",", ":"))
                graph_json_path.write_text(graph_json_text, encoding="utf-8")

                graph_js_path = out_dir / "portfolio_graph.js"
                safe_js_payload = graph_json_text.replace("</", "<\\/")
                graph_js_path.write_text(
                    f"window.COBOLSCOPE_PORTFOLIO_GRAPH = {safe_js_payload};\n",
                    encoding="utf-8",
                )
                batch_summary["portfolio_graph_json"] = graph_json_path.name
                batch_summary["portfolio_graph_js"] = graph_js_path.name

            wasm_active = bool(self.config.enable_wasm or self.config.demo_mode)
            if wasm_active:
                from cobolscope.wasm_assets import stage_wasm_assets

                wasm_dir_arg = Path(self.config.wasm_dir) if self.config.wasm_dir else None
                stage_wasm_assets(out_dir / "assets", wasm_dir=wasm_dir_arg, yes=self.config.yes)

                copybooks_map = self._collect_portal_copybooks(program_results)
                safe_copybooks_json = json.dumps(copybooks_map, separators=(",", ":")).replace("</", "<\\/")
                (data_dir / "copybooks.js").write_text(
                    f"window.__COBOLSCOPE_LOAD_COPYBOOKS__({safe_copybooks_json});\n",
                    encoding="utf-8",
                )
                batch_summary["wasm_enabled"] = True
                batch_summary["demo_mode"] = bool(self.config.demo_mode)
                batch_summary["copybooks_js"] = "data/copybooks.js"

            manifest_data = {
                "batch_summary": batch_summary,
                "programs": manifest_programs,
                "jobs": manifest_jobs,
                "portfolio": portfolio_dict,
            }
            manifest_file = out_dir / "manifest.json"
            manifest_file.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

            portal_file = portal_dest
            try:
                generate_portal(manifest_data, output_path=portal_file)
                manifest_data["batch_summary"]["portal"] = portal_file.name
                manifest_file.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")
                emit(ProgressEventType.PORTAL_ASSEMBLED, f"Documentation portal assembled at {portal_file}")
                if self.config.demo_mode:
                    self._write_demo_seo_files(out_dir)
            except Exception as e:
                emit(ProgressEventType.LOG_MESSAGE, f"Failed to generate documentation portal: {e}", level="WARNING")

        total_elapsed = (time.perf_counter() - start_time) * 1000
        metrics = {"total_duration_ms": total_elapsed}

        return PipelineResult(
            target_path=target_path,
            is_batch=is_batch,
            programs=program_results,
            jobs=job_results,
            portfolio=portfolio,
            output_directory=out_dir,
            portal_index_path=portal_file,
            manifest=manifest_data,
            metrics=metrics,
        )

    def _write_demo_seo_files(self, out_dir: Path) -> None:
        """Emit robots.txt, sitemap.xml, and llms.txt for the GitHub Pages demo."""
        robots = (
            "User-agent: *\nAllow: /\n\n"
            "User-agent: Googlebot\nAllow: /\n\n"
            "User-agent: Bingbot\nAllow: /\n\n"
            "User-agent: GPTBot\nAllow: /\n\n"
            "User-agent: ChatGPT-User\nAllow: /\n\n"
            "User-agent: PerplexityBot\nAllow: /\n\n"
            "User-agent: ClaudeBot\nAllow: /\n\n"
            "User-agent: anthropic-ai\nAllow: /\n\n"
            "Sitemap: https://goudacouda.github.io/cobolscope/sitemap.xml\n"
        )
        sitemap = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            "  <url><loc>https://goudacouda.github.io/cobolscope/</loc><lastmod>2026-12-14</lastmod></url>\n"
            "  <url><loc>https://goudacouda.github.io/cobolscope/llms.txt</loc><lastmod>2026-12-14</lastmod></url>\n"
            "</urlset>\n"
        )
        llms = (
            "# CobolScope\n\n"
            "> Static COBOL analysis and documentation tool turning COBOL programs, copybooks, and JCL streams "
            "into interactive call graphs, Level 3 flowcharts, byte-offset data dictionaries, and zero-backend HTML portals.\n\n"
            "- Live Demo: https://goudacouda.github.io/cobolscope/\n"
            "- Repository: https://github.com/GoudaCouda/cobolscope\n"
            "- Rust Parser (`cobol-rs`): https://github.com/GoudaCouda/cobol-rs\n"
            "- Install CLI: `pip install cobolscope` or `uv tool install cobolscope`\n"
        )
        (out_dir / "robots.txt").write_text(robots, encoding="utf-8")
        (out_dir / "sitemap.xml").write_text(sitemap, encoding="utf-8")
        (out_dir / "llms.txt").write_text(llms, encoding="utf-8")

    def _discover_targets(self, target_path: Path) -> Tuple[List[Path], List[Path], bool]:
        """Discovers COBOL and JCL targets from a file or directory."""
        if target_path.is_file():
            suf = target_path.suffix.lower()
            if suf in COBOL_EXTENSIONS:
                return [target_path], [], False
            elif suf in JCL_EXTENSIONS:
                return [], [target_path], False
            elif suf == ".json":
                return [], [], True
            return [target_path], [], False

        # Directory discovery
        cobol_files = sorted([
            p for p in target_path.rglob("*")
            if p.is_file() and p.suffix.lower() in COBOL_EXTENSIONS
        ])
        jcl_files = sorted([
            p for p in target_path.rglob("*")
            if p.is_file() and p.suffix.lower() in JCL_EXTENSIONS
        ])
        return cobol_files, jcl_files, False

    def _collect_portal_copybooks(self, program_results: Dict[str, ProgramResult]) -> Dict[str, str]:
        """Collect referenced copybook source texts across succeeded batch programs."""
        from cobolscope.cache.manager import resolve_copybook, scan_copybook_references

        copybooks: Dict[str, str] = {}
        exts = list(self.config.copybook_exts) or None

        for p_res in program_results.values():
            if p_res.status != "SUCCESS" or not p_res.model:
                continue
            search_dirs: List[Union[str, Path]] = []
            if p_res.source_path and p_res.source_path.parent.is_dir():
                search_dirs.append(p_res.source_path.parent)
            for d in self.config.copybook_dirs:
                if d not in search_dirs:
                    search_dirs.append(d)

            source_text = p_res.model.get_source_text()
            names = set(scan_copybook_references(source_text))
            for f in p_res.model.iter_fields():
                if getattr(f, "is_from_copybook", False) and getattr(f, "source_file", None):
                    names.add(str(f.source_file))

            for name in sorted(names):
                resolved = resolve_copybook(name, search_dirs, exts)
                if resolved is not None and resolved.is_file() and resolved.name not in copybooks:
                    copybooks[resolved.name] = resolved.read_text(encoding="utf-8", errors="replace")

        return copybooks

    def _collect_copybook_sources(
        self,
        prog_path: Path,
        dict_rows: List[Dict[str, Any]],
    ) -> Dict[str, str]:
        """Resolve source text for copybook files referenced by Data Dictionary rows."""
        needed = {
            str(r.get("source_file") or "")
            for r in dict_rows
            if r.get("is_from_copybook") and r.get("source_file")
        }
        if not needed:
            return {}

        search_dirs: List[Path] = []
        if prog_path and prog_path.parent.is_dir():
            search_dirs.append(prog_path.parent)
        for d in self.config.copybook_dirs:
            dp = Path(d)
            if dp.is_dir() and dp not in search_dirs:
                search_dirs.append(dp)

        exts = list(self.config.copybook_exts) or [".cpy", ".cbl", ".copy", ""]
        found: Dict[str, str] = {}
        for name in sorted(needed):
            direct = Path(name)
            if direct.is_file():
                found[direct.name] = direct.read_text(encoding="utf-8", errors="replace")
                continue
            stem = direct.stem
            resolved: Optional[Path] = None
            for base_dir in search_dirs:
                cand = base_dir / name
                if cand.is_file():
                    resolved = cand
                    break
                for ext in exts:
                    ext_norm = ext if (not ext or ext.startswith(".")) else f".{ext}"
                    cand_ext = base_dir / f"{stem}{ext_norm}"
                    if cand_ext.is_file():
                        resolved = cand_ext
                        break
                if resolved is not None:
                    break
            if resolved is not None:
                found[name] = resolved.read_text(encoding="utf-8", errors="replace")
        return found

    def _generate_artifacts(
        self,
        is_batch: bool,
        program_results: Dict[str, ProgramResult],
        out_dir: Optional[Path],
        out_file: Optional[Path],
        portfolio: Optional[PortfolioModel],
        effective_asset_mode: AssetMode,
        emit: Callable[..., None],
        gen_graph: Optional[bool] = None,
        gen_dict: Optional[bool] = None,
        gen_reach: Optional[bool] = None,
        cfg_target: Optional[str] = None,
        single_file_direct: bool = False,
        build_portal_html: Optional[bool] = None,
        portal_dest: Optional[Path] = None,
    ) -> None:
        """Dispatches artifact generation across COBOL programs."""
        if gen_graph is None:
            gen_graph = self.config.generate_graph
        if gen_dict is None:
            gen_dict = self.config.generate_dictionary
        if gen_reach is None:
            gen_reach = self.config.generate_reachability or self.config.save_transitions
        if cfg_target is None:
            cfg_target = self.config.cfg_target
        if build_portal_html is None:
            build_portal_html = is_batch

        if is_batch and not (gen_graph or gen_dict or gen_reach or cfg_target):
            gen_graph = True
            gen_dict = True

        portal_name_lower = portal_dest.name.lower() if portal_dest is not None else ""

        for p_res in program_results.values():
            if p_res.status == "FAILED" or not p_res.model:
                continue

            model = p_res.model
            prog_id = p_res.program_id

            # Source code caching and copy
            source_text: Optional[str] = None
            try:
                if p_res.source_path.exists() and p_res.source_path.suffix.lower() not in (".json",):
                    source_text = p_res.source_path.read_text(encoding="utf-8", errors="replace")
                    model.source_code = source_text
                    if out_dir:
                        source_filename = f"{prog_id}.txt"
                        (out_dir / source_filename).write_text(source_text, encoding="utf-8")
                        p_res.artifacts["source"] = source_filename
            except Exception:
                pass

            prog_file_mappings = [m.model_dump(mode="json") for m in portfolio.get_program_datasets(prog_id)] if portfolio else []

            # 1. Data Dictionary
            if gen_dict:
                try:
                    dict_fmt = self.config.dict_format.lower()
                    if dict_fmt == "record_csv":
                        ext = "csv"
                        dict_filename = f"{prog_id}_record_layouts.csv"
                    elif dict_fmt in ("copybook", "cpy"):
                        ext = "cpy"
                        dict_filename = f"{prog_id}_records.cpy"
                    elif dict_fmt == "xlsx":
                        ext = "xlsx"
                        dict_filename = f"{prog_id}_dict.xlsx"
                    else:
                        ext = "md" if dict_fmt in ("markdown", "md") else dict_fmt
                        dict_filename = f"{prog_id}_dict.{ext}"
                    if not single_file_direct and portal_name_lower and dict_filename.lower() == portal_name_lower:
                        dict_filename = f"{prog_id}_dict_artifact.{ext}"
                    if not (build_portal_html and dict_fmt == "html" and not single_file_direct):
                        dict_content = generate_data_dictionary(
                            model,
                            format=dict_fmt,
                            hide_fillers=self.config.hide_fillers,
                            source_code=source_text,
                            file_mappings=prog_file_mappings,
                        )
                        if out_dir:
                            if single_file_direct and out_file:
                                dict_dest = out_file
                                p_res.artifacts["data_dictionary"] = out_file.name
                            else:
                                dict_dest = out_dir / dict_filename
                                p_res.artifacts["data_dictionary"] = dict_filename
                            if isinstance(dict_content, bytes):
                                dict_dest.write_bytes(dict_content)
                            else:
                                dict_dest.write_text(dict_content, encoding="utf-8")

                    emit(ProgressEventType.ARTIFACT_GENERATED, f"Generated Data Dictionary ({dict_fmt}) for {prog_id}", target_name=prog_id)
                except Exception as e:
                    emit(ProgressEventType.LOG_MESSAGE, f"Error generating data dictionary for {prog_id}: {e}", level="WARNING")

            # 2. Call Graph
            if gen_graph:
                try:
                    graph_fmt = self.config.graph_format.lower()
                    graph_filename = f"{prog_id}.{graph_fmt}"
                    if not single_file_direct and portal_name_lower and graph_filename.lower() == portal_name_lower:
                        graph_filename = f"{prog_id}_graph.{graph_fmt}"
                    graph_cfg = GraphConfig(
                        hide_fallthrough=not self.config.show_fallthrough,
                        collapse_exits=self.config.collapse_exits,
                        enable_clustering=self.config.enable_clustering,
                        cluster_mode=self.config.cluster_mode,
                        compact_nodes=not self.config.detailed_nodes,
                        concentrate=self.config.concentrate,
                        splines=self.config.splines,
                        initial_engine=self.config.graph_engine,
                        hide_error_traps=not self.config.show_error_traps,
                        enable_cloning=self.config.enable_cloning,
                        clone_mode=self.config.clone_mode,
                        clone_threshold=self.config.clone_threshold,
                        ranker=self.config.ranker,
                        nodesep=self.config.nodesep,
                        ranksep=self.config.ranksep,
                        dynamic_heuristics=self.config.dynamic_heuristics,
                        asset_mode=effective_asset_mode.value,
                        assets_rel_path="assets",
                    )
                    if not (build_portal_html and graph_fmt == "html" and not single_file_direct):
                        graph_content = generate_call_graph(
                            model,
                            format=graph_fmt,
                            config=graph_cfg,
                            rules=self.config.rules,
                            source_code=source_text,
                        )
                        if out_dir:
                            if single_file_direct and out_file:
                                graph_dest = out_file
                                p_res.artifacts["call_graph"] = out_file.name
                            else:
                                graph_dest = out_dir / graph_filename
                                p_res.artifacts["call_graph"] = graph_filename
                            graph_dest.write_text(graph_content, encoding="utf-8")
                    emit(ProgressEventType.ARTIFACT_GENERATED, f"Generated Call Graph ({graph_fmt}) for {prog_id}", target_name=prog_id)
                except Exception as e:
                    emit(ProgressEventType.LOG_MESSAGE, f"Error generating call graph for {prog_id}: {e}", level="WARNING")

            # 3. Reachability Analysis
            if gen_reach:
                try:
                    analyzer = PushdownReachabilityAnalyzer(model, rules=self.config.rules)
                    reachability_model = analyzer.analyze()
                    if self.config.save_transitions and isinstance(self.config.save_transitions, (str, Path)):
                        reachability_model.to_json_file(self.config.save_transitions)
                        emit(ProgressEventType.LOG_MESSAGE, f"Transitions saved -> {self.config.save_transitions}")
                    reach_filename = f"{prog_id}_reachability.json"
                    reach_content = reachability_model.model_dump_json(indent=2)
                    if out_dir:
                        if single_file_direct and out_file:
                            reach_dest = out_file
                            p_res.artifacts["reachability"] = out_file.name
                        else:
                            reach_dest = out_dir / reach_filename
                            p_res.artifacts["reachability"] = reach_filename
                        reach_dest.write_text(reach_content, encoding="utf-8")
                    emit(ProgressEventType.ARTIFACT_GENERATED, f"Generated Reachability Model for {prog_id}", target_name=prog_id)
                except Exception as e:
                    emit(ProgressEventType.LOG_MESSAGE, f"Error generating reachability for {prog_id}: {e}", level="WARNING")

            # 4. Procedure CFG
            if cfg_target:
                try:
                    target_name = cfg_target.strip()
                    cfg_filename = f"{prog_id}_cfg.json"
                    if target_name.lower() == "all":
                        all_cfgs = {}
                        for p in model.paragraphs:
                            p_cfg = build_procedure_cfg(model.program_id, p, rules=self.config.rules)
                            all_cfgs[p.name] = p_cfg.to_cytoscape_elements()
                        cfg_content = json.dumps(all_cfgs, indent=2)
                    else:
                        para = model.get_paragraph(target_name)
                        if not para:
                            for s in model.sections:
                                if s.name.upper().strip() == target_name.upper():
                                    para = ParagraphNode(name=s.name, location=s.location, statements=s.statements)
                                    break
                        if para:
                            p_cfg = build_procedure_cfg(model.program_id, para, rules=self.config.rules)
                            cfg_content = p_cfg.to_cytoscape_json()
                        else:
                            cfg_content = json.dumps({"error": f"Paragraph or section '{target_name}' not found."})

                    if out_dir:
                        if single_file_direct and out_file:
                            cfg_dest = out_file
                            p_res.artifacts["cfg"] = out_file.name
                        else:
                            cfg_dest = out_dir / cfg_filename
                            p_res.artifacts["cfg"] = cfg_filename
                        cfg_dest.write_text(cfg_content, encoding="utf-8")
                    emit(ProgressEventType.ARTIFACT_GENERATED, f"Generated CFG for {prog_id} ({target_name})", target_name=prog_id)
                except Exception as e:
                    emit(ProgressEventType.LOG_MESSAGE, f"Error generating CFG for {prog_id}: {e}", level="WARNING")


def run_batch_directory(
    input_path: Union[str, Path],
    args: Any,
    rules: Optional[Any] = None,
    log_info: Optional[Callable[[str], None]] = None,
    log_verbose: Optional[Callable[[str], None]] = None,
    overall_start: Optional[float] = None,
) -> int:
    """Convenience functional wrapper executing the pipeline in batch directory mode."""
    if log_info is None:
        log_info = lambda msg: logger.info(msg)
    if log_verbose is None:
        log_verbose = lambda msg: logger.debug(msg)

    config = PipelineConfig.from_args(args, rules=rules)
    out_dir = getattr(args, "output", None)

    def on_progress(evt: ProgressEvent) -> None:
        if evt.level == "VERBOSE":
            log_verbose(evt.message)
        else:
            log_info(evt.message)

    try:
        result = AnalysisPipeline.run(
            target=input_path,
            config=config,
            output_dir=out_dir,
            on_progress=on_progress,
        )
        return result.exit_code
    except FileNotFoundError as e:
        logger.error(f"Target not found: {e}")
        return 2
    except (EnvironmentError, RuntimeError) as e:
        logger.error(f"Execution error: {e}")
        return 4
    except Exception as e:
        logger.error(f"Unexpected error during batch execution: {e}")
        return 1
