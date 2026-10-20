"""
cobolscope.batch.runner
~~~~~~~~~~~~~~~~~~~~~~~

Batch processing engine for multi-program COBOL repositories and directories.
Orchestrates parallel or single-JVM ProLeap parsing, artifact generation (Call Graphs,
Data Dictionaries, Pushdown Reachability, CFGs), manifest synthesis, and documentation portal assembly.
"""

from __future__ import annotations
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from cobolscope.parser.runner import parse_batch
from cobolscope.models import ProgramModel, ParagraphNode
from cobolscope.data_dictionary import generate_data_dictionary
from cobolscope.graph import generate_call_graph, build_procedure_cfg
from cobolscope.portal import generate_portal
from cobolscope.assets import AssetMode, copy_static_assets, resolve_asset_mode
from cobolscope.cache import CacheManager
from cobolscope.parser.jcl_runner import parse_jcl
from cobolscope.graph.jcl_graph import render_jcl_graph_json, render_jcl_html
from cobolscope.portfolio import link_portfolio
from cobolscope.models.jcl import JclJobModel

logger = logging.getLogger(__name__)


def run_batch_directory(
    input_path: Union[str, Path],
    args: Any,
    rules: Optional[Any] = None,
    log_info: Optional[Callable[[str], None]] = None,
    log_verbose: Optional[Callable[[str], None]] = None,
    overall_start: Optional[float] = None,
) -> int:
    """
    Execute CobolScope in batch mode on a directory of COBOL programs using a single JVM run.

    Args:
        input_path: Path to the directory containing COBOL source files.
        args: Command arguments or configuration object carrying formatting and artifact flags.
        rules: Optional parsed business/abend rules.
        log_info: Optional callback for user-facing progress messages.
        log_verbose: Optional callback for debug/verbose messages.
        overall_start: Optional starting timestamp for duration calculation.

    Returns:
        0 on complete success, 1 on partial failures, >1 on fatal setup/execution errors.
    """
    if log_info is None:
        log_info = lambda msg: logger.info(msg)
    if log_verbose is None:
        log_verbose = lambda msg: logger.debug(msg)
    if overall_start is None:
        overall_start = time.perf_counter()

    input_path = Path(input_path).resolve()
    cobol_exts = (".cbl", ".cob", ".cobol")
    cobol_files = sorted([
        p for p in input_path.rglob("*")
        if p.is_file() and p.suffix.lower() in cobol_exts
    ])
    jcl_exts = (".jcl", ".job", ".cntl")
    jcl_files = sorted([
        p for p in input_path.rglob("*")
        if p.is_file() and p.suffix.lower() in jcl_exts
    ])
    if not cobol_files and not jcl_files:
        print(f"ERROR: No COBOL (*.cbl, *.cob, *.cobol) or JCL (*.jcl, *.job, *.cntl) source files found in {input_path}", file=sys.stderr)
        return 2

    out_dir = (Path(args.output) if getattr(args, "output", None) else Path("output") / input_path.name).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ir_dir = out_dir / "ir"
    ir_dir.mkdir(parents=True, exist_ok=True)

    effective_asset_mode = resolve_asset_mode(getattr(args, "asset_mode", None), is_batch=True, output_path=out_dir)
    if effective_asset_mode == AssetMode.EXTERNAL:
        assets_dir = out_dir / "assets"
        copy_static_assets(assets_dir)
        log_verbose(f"Copied static assets to {assets_dir}")


    log_desc = f"{len(cobol_files)} COBOL programs"
    if jcl_files:
        log_desc += f", {len(jcl_files)} JCL jobs"
    log_info(f"Target directory: {input_path.resolve()} ({log_desc} found)")

    # Cache setup & filtering
    cache_dir = getattr(args, "cache_dir", None)
    if not cache_dir:
        cache_dir = out_dir / ".cache"
    no_cache = getattr(args, "no_cache", False)
    cache_manager = CacheManager(cache_dir=cache_dir, enabled=not no_cache)

    if getattr(args, "clear_cache", False):
        cache_manager.clear_cache()
        log_verbose(f"Purged cache directory: {cache_dir}")

    parser_config = {
        "format": getattr(args, "format", "FIXED"),
        "copybook_dirs": [str(Path(d).resolve()) for d in getattr(args, "copybook_dirs", []) or []],
        "copybook_exts": list(getattr(args, "copybook_exts", []) or []),
        "ignore_syntax_errors": getattr(args, "ignore_syntax_errors", False),
    }

    batch_results: Dict[str, Path] = {}
    if cobol_files:
        dirty_files, batch_results = cache_manager.filter_dirty_files(cobol_files, ir_dir, parser_config)

        def on_parser_progress(channel: str, line: str) -> None:
            if line.startswith("PARSED: "):
                info = line[len("PARSED: "):]
                log_info(f"  [OK] {info}")
            elif line.startswith("ERROR: "):
                err = line[len("ERROR: "):]
                log_info(f"  [ERR] {err}")
            elif line.startswith("WARNING: "):
                warn = line[len("WARNING: "):]
                log_info(f"  [WARN] {warn}")
            else:
                log_verbose(f"[Java {channel}] {line}")

        if dirty_files:
            cached_count = len(batch_results)
            if cached_count > 0:
                log_info(f"Incremental parse: {len(dirty_files)} modified/new files, {cached_count} cache hits.")
            else:
                log_info("Parsing COBOL sources via single-JVM ProLeap bridge (streaming)...")

            parse_start = time.perf_counter()
            try:
                freshly_parsed = parse_batch(
                    input_files=dirty_files,
                    output_dir=ir_dir,
                    format=getattr(args, "format", "FIXED"),
                    copybook_dirs=getattr(args, "copybook_dirs", None),
                    copybook_exts=getattr(args, "copybook_exts", None),
                    ignore_syntax_errors=getattr(args, "ignore_syntax_errors", False),
                    jar_path=getattr(args, "jar", None),
                    runner_cp=getattr(args, "runner_cp", None),
                    java_exe=getattr(args, "java_exe", None) or "java",
                    extra_java_args=getattr(args, "java_args", None),
                    on_progress=on_parser_progress,
                )
            except (FileNotFoundError, EnvironmentError) as e:
                print(f"ERROR: Environment setup error: {e}", file=sys.stderr)
                return 5
            except RuntimeError as e:
                print(f"ERROR: {e}", file=sys.stderr)
                return 4
            except Exception as e:
                print(f"ERROR: Batch parsing failed: {e}", file=sys.stderr)
                return 1

            parse_dur = (time.perf_counter() - parse_start) * 1000
            log_info(f"Java batch parsing completed in {parse_dur:.2f} ms ({len(freshly_parsed)}/{len(dirty_files)} parsed)")

            for src_key, json_path in freshly_parsed.items():
                cache_manager.store_cached_ir(src_key, json_path, parser_config)
                batch_results[src_key] = json_path
        else:
            log_info(f"All {len(cobol_files)} COBOL sources up-to-date in cache. Bypassing Java ProLeap parse.")

    # 1. Pre-hydrate COBOL AST models
    hydrated_models: Dict[str, ProgramModel] = {}
    for cobol_file in cobol_files:
        src_key = str(cobol_file.resolve())
        json_file = batch_results.get(src_key)
        if json_file and json_file.exists():
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    raw_dict = json.load(f)
                m = ProgramModel.from_dict(raw_dict)
                hydrated_models[src_key] = m
            except Exception:
                pass

    all_hydrated_programs: List[ProgramModel] = list(hydrated_models.values())

    # 2. JCL Processing & Standalone HTML Generation
    manifest_jobs = []
    jcl_models: Dict[str, JclJobModel] = {}
    if jcl_files:
        log_info(f"Processing {len(jcl_files)} JCL batch jobs...")
        known_progs = [p.program_id for p in all_hydrated_programs if p.program_id]
        for jcl_idx, jcl_f in enumerate(jcl_files, 1):
            try:
                j_model = parse_jcl(jcl_f, cache_manager=cache_manager)
                jcl_models[j_model.job_name] = j_model

                jcl_ir_filename = f"{j_model.job_name}_jcl.json"
                (out_dir / jcl_ir_filename).write_text(json.dumps(j_model.to_dict(), indent=2), encoding="utf-8")

                jcl_graph_filename = f"{j_model.job_name}_jcl_graph.json"
                (out_dir / jcl_graph_filename).write_text(render_jcl_graph_json(j_model), encoding="utf-8")

                jcl_src_filename = f"{j_model.job_name}.jcl.txt"
                (out_dir / jcl_src_filename).write_text(jcl_f.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")

                jcl_html_filename = f"{j_model.job_name}_job.html"
                (out_dir / jcl_html_filename).write_text(
                    render_jcl_html(j_model, manifest_program_ids=known_progs, assets_rel_path="assets"),
                    encoding="utf-8",
                )

                progs_run = [s.target for s in j_model.steps if s.step_type == "PGM" and s.target]
                manifest_jobs.append({
                    "job_name": j_model.job_name,
                    "source_file": jcl_f.name,
                    "steps_count": len(j_model.steps),
                    "programs_executed": progs_run,
                    "artifacts": {
                        "ir": jcl_ir_filename,
                        "graph": jcl_graph_filename,
                        "html": jcl_html_filename,
                        "source": jcl_src_filename,
                    }
                })
                log_info(f"  -> [{jcl_idx}/{len(jcl_files)}] {j_model.job_name}: {len(j_model.steps)} steps parsed")
            except Exception as e:
                log_verbose(f"Error parsing JCL file {jcl_f.name}: {e}")

    # 3. Mainframe Cross-Reference Linking
    portfolio = None
    portfolio_data = None
    if jcl_models and all_hydrated_programs:
        log_info("Cross-referencing JCL batch jobs with COBOL programs and datasets...")
        portfolio = link_portfolio(all_hydrated_programs, list(jcl_models.values()))
        portfolio_data = {
            "summary": portfolio.summary.model_dump(),
            "lineage": {k: v.model_dump() for k, v in portfolio.lineage.items()},
        }
        log_info(f"Portfolio linked: {portfolio.summary.linked_programs}/{len(all_hydrated_programs)} programs bound to JCL jobs, {portfolio.summary.total_datasets} datasets mapped.")

    manifest_programs = []
    success_count = 0
    fail_count = 0

    active_modes = []
    if getattr(args, "generate_graph", False):
        active_modes.append(f"Call Graph ({getattr(args, 'graph_format', 'html')})")
    if getattr(args, "generate_dictionary", False):
        active_modes.append(f"Data Dict ({getattr(args, 'dict_format', 'markdown')})")
    if getattr(args, "generate_reachability", False) or getattr(args, "save_transitions", False):
        active_modes.append("Reachability")
    if getattr(args, "cfg_target", None):
        active_modes.append(f"CFG ({args.cfg_target})")
    if not active_modes:
        active_modes.append("Canonical IR")

    log_info(f"Generating artifacts [{', '.join(active_modes)}] for {len(batch_results)} programs...")

    for idx, cobol_file in enumerate(cobol_files, 1):
        src_key = str(cobol_file.resolve())
        json_file = batch_results.get(src_key)

        if not json_file or not json_file.exists():
            fail_count += 1
            manifest_programs.append({
                "program_id": cobol_file.stem,
                "status": "FAILED",
                "error": "Failed during Java AST extraction or missing copybook",
                "artifacts": {},
            })
            continue

        try:
            model = hydrated_models.get(src_key)
            if model is None:
                with open(json_file, "r", encoding="utf-8") as f:
                    raw_dict = json.load(f)
                model = ProgramModel.from_dict(raw_dict)
            prog_id = model.program_id or cobol_file.stem

            source_text = None
            artifacts_source = None
            try:
                source_text = cobol_file.read_text(encoding="utf-8", errors="replace")
                model.source_code = source_text
                source_filename = f"{prog_id}.txt"
                (out_dir / source_filename).write_text(source_text, encoding="utf-8")
                artifacts_source = source_filename
            except Exception:
                pass

            artifacts = {
                "ir": str(json_file.relative_to(out_dir)).replace("\\", "/")
            }
            if artifacts_source:
                artifacts["source"] = artifacts_source

            prog_file_mappings = [m.model_dump() for m in portfolio.get_program_datasets(prog_id)] if portfolio else []
            prog_invocations = portfolio.get_program_jobs(prog_id) if portfolio else []

            # A. Data Dictionary Generation
            if getattr(args, "generate_dictionary", False):
                dict_fmt = getattr(args, "dict_format", "markdown")
                ext = "md" if dict_fmt in ("markdown", "md") else dict_fmt
                dict_filename = f"{prog_id}_dict.{ext}"
                dict_path = out_dir / dict_filename
                dict_content = generate_data_dictionary(
                    model,
                    format=dict_fmt,
                    hide_fillers=getattr(args, "hide_fillers", False),
                    source_code=source_text,
                    file_mappings=prog_file_mappings,
                )
                dict_path.write_text(dict_content, encoding="utf-8")
                artifacts["data_dictionary"] = dict_filename

                # Also generate interactive HTML data dictionary for portal embedding if not already HTML
                if dict_fmt != "html":
                    html_dict_filename = f"{prog_id}_dict.html"
                    html_dict_path = out_dir / html_dict_filename
                    html_dict_content = generate_data_dictionary(
                        model,
                        format="html",
                        hide_fillers=getattr(args, "hide_fillers", False),
                        source_code=source_text,
                        file_mappings=prog_file_mappings,
                    )
                    html_dict_path.write_text(html_dict_content, encoding="utf-8")
                    artifacts["data_dictionary_html"] = html_dict_filename

            # B. Call Graph Generation
            if getattr(args, "generate_graph", False):
                graph_fmt = getattr(args, "graph_format", "html")
                graph_filename = f"{prog_id}.{graph_fmt}"
                graph_path = out_dir / graph_filename
                graph_content = generate_call_graph(
                    model,
                    format=graph_fmt,
                    hide_fallthrough=not getattr(args, "show_fallthrough", False),
                    collapse_exits=getattr(args, "collapse_exits", False),
                    enable_clustering=getattr(args, "enable_clustering", False),
                    cluster_mode=getattr(args, "cluster_mode", "none"),
                    compact_nodes=not getattr(args, "detailed_nodes", False),
                    concentrate=getattr(args, "concentrate", True),
                    splines=getattr(args, "splines", "ortho"),
                    initial_engine=getattr(args, "graph_engine", "cytoscape"),
                    rules=rules,
                    hide_error_traps=not getattr(args, "show_error_traps", False),
                    source_code=source_text,
                    enable_cloning=getattr(args, "enable_cloning", False),
                    clone_mode=getattr(args, "clone_mode", "section"),
                    clone_threshold=getattr(args, "clone_threshold", 3),
                    ranker=getattr(args, "ranker", None),
                    nodesep=getattr(args, "nodesep", None),
                    ranksep=getattr(args, "ranksep", None),
                    dynamic_heuristics=getattr(args, "dynamic_heuristics", True),
                    asset_mode=effective_asset_mode.value,
                    assets_rel_path="assets",
                )
                graph_path.write_text(graph_content, encoding="utf-8")
                artifacts["call_graph"] = graph_filename


            # C. Reachability
            if getattr(args, "generate_reachability", False) or getattr(args, "save_transitions", False):
                from cobolscope.reachability import PushdownReachabilityAnalyzer
                analyzer = PushdownReachabilityAnalyzer(model, rules=rules)
                reachability_model = analyzer.analyze()
                reach_filename = f"{prog_id}_reachability.json"
                reach_path = out_dir / reach_filename
                reach_path.write_text(reachability_model.model_dump_json(indent=2), encoding="utf-8")
                artifacts["reachability"] = reach_filename

            # D. Level 3 CFG
            cfg_target = getattr(args, "cfg_target", None)
            if cfg_target:
                target_name = cfg_target.strip()
                cfg_filename = f"{prog_id}_cfg.json"
                cfg_path = out_dir / cfg_filename
                cfg_fmt = getattr(args, "cfg_format", "cytoscape")
                if target_name.lower() == "all":
                    all_cfgs = {}
                    for p in model.paragraphs:
                        p_cfg = build_procedure_cfg(model.program_id, p, rules=rules)
                        all_cfgs[p.name] = p_cfg.to_cytoscape_elements() if cfg_fmt == "cytoscape" else p_cfg.model_dump()
                    cfg_path.write_text(json.dumps(all_cfgs, indent=2), encoding="utf-8")
                else:
                    para = model.get_paragraph(target_name)
                    if not para:
                        for s in model.sections:
                            if s.name.upper().strip() == target_name.upper():
                                para = ParagraphNode(name=s.name, location=s.location, statements=s.statements)
                                break
                    if para:
                        p_cfg = build_procedure_cfg(model.program_id, para, rules=rules)
                        content = p_cfg.to_cytoscape_json() if cfg_fmt == "cytoscape" else p_cfg.model_dump_json(indent=2)
                        cfg_path.write_text(content, encoding="utf-8")
                artifacts["cfg"] = cfg_filename

            # Stats calculation
            total_stmts = sum(len(p.statements) for p in model.paragraphs)

            manifest_programs.append({
                "program_id": prog_id,
                "total_paragraphs": len(model.paragraphs),
                "total_statements": total_stmts,
                "status": "SUCCESS",
                "jcl_invocations": prog_invocations,
                "file_mappings": prog_file_mappings,
                "artifacts": artifacts,
            })
            success_count += 1
            generated_list = [k for k in artifacts if k != "ir"]
            summary_str = f"generated {', '.join(generated_list)}" if generated_list else "IR saved"
            log_info(f"  -> [{idx}/{len(cobol_files)}] {prog_id}: {summary_str}")

        except Exception as e:
            fail_count += 1
            manifest_programs.append({
                "program_id": cobol_file.stem,
                "status": "ERROR",
                "error": str(e),
                "artifacts": {},
            })
            log_info(f"  [ERR] [{idx}/{len(cobol_files)}] {cobol_file.name}: {e}")

    total_dur_ms = round((time.perf_counter() - overall_start) * 1000, 2)
    manifest = {
        "batch_summary": {
            "total_programs_found": len(cobol_files),
            "succeeded": success_count,
            "failed": fail_count,
            "total_jobs_found": len(jcl_files),
            "format": getattr(args, "format", "FIXED"),
            "duration_ms": total_dur_ms,
        },
        "programs": manifest_programs,
        "jobs": manifest_jobs,
        "portfolio": portfolio_data,
    }
    manifest_file = out_dir / "manifest.json"
    manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    portal_file = out_dir / "index.html"
    try:
        generate_portal(manifest, output_path=portal_file)
        manifest["batch_summary"]["portal"] = portal_file.name
        manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        portal_note = f", portal: {portal_file.name}"
    except Exception as e:
        log_verbose(f"Failed to generate documentation portal: {e}")
        portal_note = ""

    total_s = total_dur_ms / 1000.0
    summary_msg = f"{success_count}/{len(cobol_files)} programs"
    if jcl_files:
        summary_msg += f", {len(manifest_jobs)}/{len(jcl_files)} jobs"
    log_info(f"Batch completed: {summary_msg} processed in {total_s:.2f}s -> {out_dir.resolve()} (manifest: {manifest_file.name}{portal_note})")
    return 0 if fail_count == 0 else 1
