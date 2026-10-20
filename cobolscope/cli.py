#!/usr/bin/env python3
"""
Python CLI entry point for ProLeap COBOL Parser, Data Dictionary,
Call Graph Visualizer, and Pushdown Reachability Analyzer.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Optional, Sequence

from cobolscope.parser import (
    VALID_FORMATS,
    check_java_available,
    find_jar,
    find_runner_classpath,
    parse,
    parse_batch,
)


def build_arg_parser() -> argparse.ArgumentParser:
    """Constructs the unified CLI argument parser with streamlined enterprise option groups."""
    parser = argparse.ArgumentParser(
        prog="cobolscope",
        description="Unified COBOL Documentation, Call Graph, and Data Dictionary Engine.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    # ---------------------------------------------------------
    # Positional Primary Input
    # ---------------------------------------------------------
    parser.add_argument(
        "input_file",
        nargs="?",
        default=None,
        metavar="input_path",
        help="Path to COBOL source file or directory (builds full portal by default).",
    )

    # ---------------------------------------------------------
    # Core Options
    # ---------------------------------------------------------
    core_group = parser.add_argument_group("Core Options")
    core_group.add_argument(
        "-o",
        "--output",
        dest="output",
        metavar="PATH",
        help="Output destination path (portal directory, HTML, Markdown, or JSON).",
    )
    core_group.add_argument(
        "-f",
        "--format",
        default="FIXED",
        choices=VALID_FORMATS,
        type=str.upper,
        help="COBOL source format: FIXED, TANDEM, VARIABLE (default: FIXED).",
    )
    core_group.add_argument(
        "-I",
        "--copybook-dir",
        action="append",
        dest="copybook_dirs",
        metavar="DIR",
        help="Directory containing copybooks to resolve (repeatable).",
    )
    core_group.add_argument(
        "--ignore-errors",
        "--ignore-syntax-errors",
        action="store_true",
        dest="ignore_syntax_errors",
        help="Ignore minor syntax errors during ASG construction.",
    )
    core_group.add_argument(
        "--cache-dir",
        dest="cache_dir",
        metavar="DIR",
        help="Custom directory for AST and artifact cache (default: <output>/.cache).",
    )
    core_group.add_argument(
        "--no-cache",
        action="store_true",
        dest="no_cache",
        help="Disable cache reading and writing, forcing fresh parsing.",
    )
    core_group.add_argument(
        "--clear-cache",
        action="store_true",
        dest="clear_cache",
        help="Purge cache before execution.",
    )
    core_group.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable detailed progress and timing telemetry.",
    )

    # ---------------------------------------------------------
    # Task Targets (Default: Full Portal for directories / Canonical IR for single files)
    # ---------------------------------------------------------
    task_group = parser.add_argument_group("Task Targets (Default: Full Portal / Canonical IR)")
    task_group.add_argument(
        "--graph",
        "--call-graph",
        action="store_true",
        dest="generate_graph",
        help="Generate procedure call graph visualization.",
    )
    task_group.add_argument(
        "--dict",
        "--dictionary",
        action="store_true",
        dest="generate_dictionary",
        help="Generate comprehensive data dictionary.",
    )
    task_group.add_argument(
        "--reachability",
        action="store_true",
        dest="generate_reachability",
        help="Run pushdown control-flow reachability analysis.",
    )
    task_group.add_argument(
        "--cfg",
        metavar="PARAGRAPH",
        dest="cfg_target",
        help="Generate intra-procedural CFG for a specific paragraph (or 'all').",
    )
    task_group.add_argument(
        "--portal",
        metavar="TARGET",
        nargs="?",
        const="",
        dest="portal_target",
        help="Generate or regenerate HTML documentation portal (index.html) from a batch output directory or manifest.json.",
    )

    # ---------------------------------------------------------
    # Graph & Dictionary Controls
    # ---------------------------------------------------------
    controls_group = parser.add_argument_group("Graph & Dictionary Controls")
    controls_group.add_argument(
        "--cluster-mode",
        choices=["auto", "none", "sections", "semantic"],
        default="none",
        help="Clustering hierarchy: none, auto, sections, semantic (default: none).",
    )
    controls_group.add_argument(
        "--disentangle",
        nargs="?",
        const="section",
        choices=["section", "caller"],
        default=None,
        help="Disentangle high-degree hubs using reference stubs (section, caller).",
    )
    controls_group.add_argument(
        "--show-fallthrough",
        action="store_true",
        dest="show_fallthrough",
        default=False,
        help="Include physical sequential fallthrough edges in graph.",
    )
    controls_group.add_argument(
        "--show-error-traps",
        action="store_true",
        dest="show_error_traps",
        default=False,
        help="Include abend / error trap handlers in call graph.",
    )
    controls_group.add_argument(
        "--hide-fillers",
        action="store_true",
        help="Hide FILLER variables in data dictionary output.",
    )

    # ---------------------------------------------------------
    # Configuration
    # ---------------------------------------------------------
    config_group = parser.add_argument_group("Configuration")
    config_group.add_argument(
        "-r",
        "--rules",
        metavar="FILE",
        dest="rules_file",
        help="Path to custom YAML rules file (default: ./cobolscope-rules.yaml).",
    )
    config_group.add_argument(
        "--init-rules",
        action="store_true",
        dest="init_rules",
        help="Generate a starter cobolscope-rules.yaml configuration file.",
    )

    # ---------------------------------------------------------
    # Suppressed Options (Preserved for backwards compatibility with test harnesses and power-users)
    # ---------------------------------------------------------
    parser.add_argument(
        "--copybook-ext",
        action="append",
        dest="copybook_exts",
        metavar="EXT",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--dict-format",
        choices=["markdown", "md", "html", "csv", "json"],
        default=None,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--graph-format",
        choices=["html", "cytoscape", "svg", "dot", "json"],
        default=None,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--graph-engine",
        choices=["cytoscape", "graphviz"],
        default="cytoscape",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--no-collapse-exits",
        action="store_false",
        dest="collapse_exits",
        default=True,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--cluster",
        action="store_true",
        dest="enable_clustering",
        default=False,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--no-cluster",
        action="store_false",
        dest="enable_clustering",
        default=False,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--splines",
        choices=["spline", "ortho", "polyline", "curved"],
        default="spline",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--detailed-nodes",
        action="store_true",
        dest="detailed_nodes",
        default=False,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--no-concentrate",
        action="store_false",
        dest="concentrate",
        default=True,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--enable-cloning",
        action="store_true",
        dest="enable_cloning",
        default=False,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--clone-mode",
        choices=["section", "caller"],
        default="section",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--clone-threshold",
        type=int,
        default=3,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--ranker",
        choices=["network-simplex", "tight-tree", "longest-path"],
        default=None,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--nodesep",
        type=float,
        default=None,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--ranksep",
        type=float,
        default=None,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--no-dynamic-heuristics",
        action="store_false",
        dest="dynamic_heuristics",
        default=True,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--asset-mode",
        choices=["auto", "inline", "external"],
        default="auto",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--cfg-format",
        choices=["json", "cytoscape"],
        default="json",
        dest="cfg_format",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--save-transitions",
        dest="save_transitions",
        metavar="FILE",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--jar",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--runner-cp",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--java-exe",
        default="java",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--java-arg",
        action="append",
        dest="java_args",
        metavar="ARG",
        help=argparse.SUPPRESS,
    )

    return parser


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parses command line arguments."""
    return build_arg_parser().parse_args(argv)


def _write_output(content: str, output_path: Optional[str]) -> None:
    """Helper to write content to a file or standard output."""
    if output_path:
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(content, encoding="utf-8")
    else:
        try:
            sys.stdout.write(content if content.endswith("\n") else content + "\n")
            sys.stdout.flush()
        except BrokenPipeError:
            pass


def _run_batch_directory(
    input_path: Path,
    args: argparse.Namespace,
    rules: Any,
    log_info: Any,
    log_verbose: Any,
    overall_start: float,
) -> int:
    """Execute CobolScope in batch mode on a directory of COBOL programs using a single JVM run."""
    from cobolscope.batch.runner import run_batch_directory

    return run_batch_directory(
        input_path=input_path,
        args=args,
        rules=rules,
        log_info=log_info,
        log_verbose=log_verbose,
        overall_start=overall_start,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Main CLI entry point."""
    args = parse_args(argv)
    verbose = args.verbose
    overall_start = time.perf_counter()

    def log_verbose(msg: str) -> None:
        if verbose:
            sys.stderr.write(f"[DEBUG] {msg}\n")
            sys.stderr.flush()

    def log_info(msg: str) -> None:
        sys.stderr.write(f"[COBOLSCOPE] {msg}\n")
        sys.stderr.flush()

    # 0. Handle --init-rules
    if args.init_rules:
        from cobolscope.rules_generator import generate_rules_file
        from cobolscope.models import ProgramModel

        out_path = Path(args.output) if args.output else Path("cobolscope-rules.yaml")
        scan_models = []
        if args.input_file:
            target = Path(args.input_file)
            if target.exists():
                try:
                    log_verbose(f"Scanning target for rules: {target}")
                    raw_dict = parse(
                        input_file=target,
                        format=args.format,
                        copybook_dirs=args.copybook_dirs,
                        copybook_exts=args.copybook_exts,
                        ignore_syntax_errors=args.ignore_syntax_errors,
                        jar_path=args.jar,
                        runner_cp=args.runner_cp,
                        java_exe=args.java_exe,
                        extra_java_args=args.java_args,
                    )
                    scan_models.append(ProgramModel.from_dict(raw_dict))
                except Exception as e:
                    print(f"WARNING: Could not parse target for rules scanning ({e}). Outputting default template.", file=sys.stderr)

        generate_rules_file(out_path, models=scan_models if scan_models else None)
        print(f"Generated rules configuration: {out_path.resolve()}")
        return 0

    # 0b. Handle --portal
    if args.portal_target is not None:
        from cobolscope.portal import generate_portal
        target_str = args.portal_target or args.input_file
        if not target_str:
            print("ERROR: Directory or manifest.json path required for --portal.", file=sys.stderr)
            return 2
        target_path = Path(target_str)
        if not target_path.exists():
            print(f"ERROR: Target path not found for --portal: {target_path}", file=sys.stderr)
            return 2
        try:
            out_target = Path(args.output) if args.output else None
            generate_portal(target_path, output_path=out_target)
            out_file = out_target or (target_path / "index.html" if target_path.is_dir() else target_path.parent / "index.html")
            log_info(f"Documentation portal generated: {out_file.resolve()}")
            return 0
        except Exception as e:
            print(f"ERROR: Failed to generate documentation portal: {e}", file=sys.stderr)
            return 1

    if not args.input_file:
        print("ERROR: input_file is required unless using --init-rules or --portal.", file=sys.stderr)
        return 2

    input_path = Path(args.input_file)
    if not input_path.exists():
        print(f"ERROR: Input file not found: {input_path}", file=sys.stderr)
        return 2

    from cobolscope.rules import load_rules
    rules = load_rules(path=args.rules_file)
    # Normalize options & apply smart format inference
    if getattr(args, "disentangle", None):
        args.enable_cloning = True
        args.clone_mode = args.disentangle

    if not getattr(args, "enable_clustering", True) or getattr(args, "cluster_mode", "auto") == "none":
        args.enable_clustering = False
        args.cluster_mode = "none"
    else:
        args.enable_clustering = True

    if not getattr(args, "dict_format", None):
        if args.output:
            suf = Path(args.output).suffix.lower()
            if suf in (".md", ".markdown"):
                args.dict_format = "markdown"
            elif suf in (".html", ".htm"):
                args.dict_format = "html"
            elif suf in (".csv",):
                args.dict_format = "csv"
            elif suf in (".json",):
                args.dict_format = "json"
        if not getattr(args, "dict_format", None):
            args.dict_format = "markdown"

    if not getattr(args, "graph_format", None):
        if args.output:
            suf = Path(args.output).suffix.lower()
            if suf in (".html", ".htm"):
                args.graph_format = "html"
            elif suf in (".svg",):
                args.graph_format = "svg"
            elif suf in (".dot", ".gv"):
                args.graph_format = "dot"
            elif suf in (".json",):
                args.graph_format = "json"
            elif suf in (".cytoscape",):
                args.graph_format = "cytoscape"
        if not getattr(args, "graph_format", None):
            args.graph_format = "html"

    if input_path.is_dir():
        has_explicit_mode = (
            args.generate_graph
            or args.generate_dictionary
            or args.generate_reachability
            or bool(getattr(args, "save_transitions", None))
            or bool(args.cfg_target)
        )
        if not has_explicit_mode:
            args.generate_graph = True
            args.generate_dictionary = True
        return _run_batch_directory(input_path, args, rules, log_info, log_verbose, overall_start)

    log_info(f"Target: {input_path.name} (format: {args.format})")

    from cobolscope.cache import CacheManager
    cache_dir = getattr(args, "cache_dir", None)
    if not cache_dir:
        out_p = Path(args.output).resolve() if args.output else Path(".cache")
        cache_dir = (out_p.parent / ".cache") if out_p.is_file() else (out_p / ".cache")
    cache_manager = CacheManager(cache_dir=cache_dir, enabled=not getattr(args, "no_cache", False))
    if getattr(args, "clear_cache", False):
        cache_manager.clear_cache()
        log_verbose(f"Purged cache directory: {cache_dir}")

    log_info("Parsing AST via Java ProLeap bridge...")

    # 1. Parse COBOL source via Java parser bridge
    parse_start = time.perf_counter()
    try:
        raw_dict = parse(
            input_file=input_path,
            format=args.format,
            copybook_dirs=args.copybook_dirs,
            copybook_exts=args.copybook_exts,
            ignore_syntax_errors=args.ignore_syntax_errors,
            jar_path=args.jar,
            runner_cp=args.runner_cp,
            java_exe=args.java_exe,
            extra_java_args=args.java_args,
            cache_manager=cache_manager,
        )
    except (FileNotFoundError, EnvironmentError) as e:
        print(f"ERROR: Environment setup error: {e}", file=sys.stderr)
        return 5
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 4
    except Exception as e:
        print(f"ERROR: Parsing failed: {e}", file=sys.stderr)
        return 1

    parse_dur = (time.perf_counter() - parse_start) * 1000
    para_count = len(raw_dict.get("paragraphs", []))
    log_info(f"AST parsed ({para_count} paragraphs) in {parse_dur:.2f} ms")

    # 2. Dispatch to requested mode
    try:
        # A. Data Dictionary Generation
        if args.generate_dictionary:
            dict_start = time.perf_counter()
            log_verbose("Hydrating canonical ProgramModel for Data Dictionary...")
            from cobolscope.models import ProgramModel
            from cobolscope.data_dictionary import generate_data_dictionary

            model = ProgramModel.from_dict(raw_dict)
            model_dur = (time.perf_counter() - dict_start) * 1000
            log_verbose(f"ProgramModel hydrated in {model_dur:.2f} ms")

            log_info(f"Generating Data Dictionary (format={args.dict_format}, hide_fillers={args.hide_fillers})...")
            gen_start = time.perf_counter()
            content = generate_data_dictionary(
                model,
                format=args.dict_format,
                hide_fillers=args.hide_fillers,
            )
            gen_dur = (time.perf_counter() - gen_start) * 1000
            log_verbose(f"Data Dictionary generated in {gen_dur:.2f} ms")

            write_start = time.perf_counter()
            _write_output(content, args.output)
            write_dur = (time.perf_counter() - write_start) * 1000
            log_verbose(f"Output written in {write_dur:.2f} ms")

            total_dur = (time.perf_counter() - overall_start) * 1000
            out_desc = args.output if args.output else "stdout"
            log_info(f"Data Dictionary completed in {total_dur:.2f} ms -> {out_desc}")
            return 0

        # B. Call Graph Generation
        if args.generate_graph:
            graph_start = time.perf_counter()
            log_verbose("Hydrating canonical ProgramModel for Call Graph...")
            from cobolscope.models import ProgramModel
            from cobolscope.graph import generate_call_graph

            model = ProgramModel.from_dict(raw_dict)
            source_text = None
            if args.input_file:
                try:
                    src_p = Path(args.input_file)
                    if src_p.is_file() and src_p.suffix.lower() not in (".json",):
                        source_text = src_p.read_text(encoding="utf-8", errors="replace")
                        model.source_code = source_text
                except Exception:
                    pass
            if not source_text and hasattr(model, "get_source_text"):
                source_text = model.get_source_text()

            model_dur = (time.perf_counter() - graph_start) * 1000
            log_verbose(f"ProgramModel hydrated in {model_dur:.2f} ms")

            log_info(f"Rendering Call Graph (format={args.graph_format})...")
            gen_start = time.perf_counter()

            from cobolscope.assets import resolve_asset_mode, copy_static_assets, AssetMode
            effective_asset_mode = resolve_asset_mode(args.asset_mode, is_batch=False, output_path=args.output)
            assets_rel_path = "assets"
            if effective_asset_mode == AssetMode.EXTERNAL and args.output:
                out_p = Path(args.output).resolve()
                assets_dir = out_p.parent / "assets"
                copy_static_assets(assets_dir)
                log_verbose(f"Copied static assets to {assets_dir}")

            content = generate_call_graph(
                model,
                format=args.graph_format,
                hide_fallthrough=not args.show_fallthrough,
                collapse_exits=args.collapse_exits,
                enable_clustering=args.enable_clustering,
                cluster_mode=args.cluster_mode,
                compact_nodes=not args.detailed_nodes,
                concentrate=args.concentrate,
                splines=args.splines,
                initial_engine=args.graph_engine,
                rules=rules,
                hide_error_traps=not args.show_error_traps,
                source_code=source_text,
                enable_cloning=args.enable_cloning,
                clone_mode=args.clone_mode,
                clone_threshold=args.clone_threshold,
                ranker=args.ranker,
                nodesep=args.nodesep,
                ranksep=args.ranksep,
                dynamic_heuristics=args.dynamic_heuristics,
                asset_mode=effective_asset_mode.value,
                assets_rel_path=assets_rel_path,
            )


            gen_dur = (time.perf_counter() - gen_start) * 1000
            log_verbose(f"Call Graph rendered in {gen_dur:.2f} ms")

            write_start = time.perf_counter()
            _write_output(content, args.output)
            write_dur = (time.perf_counter() - write_start) * 1000
            log_verbose(f"Output written in {write_dur:.2f} ms")

            total_dur = (time.perf_counter() - overall_start) * 1000
            out_desc = args.output if args.output else "stdout"
            log_info(f"Call Graph completed in {total_dur:.2f} ms -> {out_desc}")
            return 0

        # C. Pushdown Reachability Analysis
        if args.generate_reachability or args.save_transitions:
            reach_start = time.perf_counter()
            log_verbose("Hydrating canonical ProgramModel for Pushdown Reachability...")
            from cobolscope.models import ProgramModel
            from cobolscope.reachability import PushdownReachabilityAnalyzer

            model = ProgramModel.from_dict(raw_dict)
            model_dur = (time.perf_counter() - reach_start) * 1000
            log_verbose(f"ProgramModel hydrated in {model_dur:.2f} ms")

            log_info("Running Pushdown Reachability Analysis...")
            an_start = time.perf_counter()
            analyzer = PushdownReachabilityAnalyzer(model, rules=rules)
            reachability_model = analyzer.analyze()
            an_dur = (time.perf_counter() - an_start) * 1000
            log_verbose(f"Pushdown Reachability Analysis completed in {an_dur:.2f} ms")

            if args.save_transitions:
                save_start = time.perf_counter()
                log_verbose(f"Saving serialized transitions to: {args.save_transitions}")
                reachability_model.to_json_file(args.save_transitions)
                save_dur = (time.perf_counter() - save_start) * 1000
                log_verbose(f"Transitions saved in {save_dur:.2f} ms")
                log_info(f"Transitions saved -> {args.save_transitions}")

            if args.generate_reachability:
                content = reachability_model.model_dump_json(indent=2)
                _write_output(content, args.output)

            total_dur = (time.perf_counter() - overall_start) * 1000
            out_desc = args.output if args.output else "stdout"
            log_info(f"Reachability analysis completed in {total_dur:.2f} ms -> {out_desc}")
            return 0

        # D. Level 3 Intra-Procedural CFG Generation
        if args.cfg_target:
            cfg_start = time.perf_counter()
            log_verbose("Hydrating canonical ProgramModel for Level 3 CFG...")
            from cobolscope.models import ProgramModel, ParagraphNode
            from cobolscope.graph import build_procedure_cfg

            model = ProgramModel.from_dict(raw_dict)
            model_dur = (time.perf_counter() - cfg_start) * 1000
            log_verbose(f"ProgramModel hydrated in {model_dur:.2f} ms")

            target_name = args.cfg_target.strip()
            log_info(f"Generating Level 3 CFG (target='{target_name}', format={args.cfg_format})...")
            if target_name.lower() == "all":
                all_cfgs = {}
                for p in model.paragraphs:
                    p_cfg = build_procedure_cfg(model.program_id, p, rules=rules)
                    if args.cfg_format == "cytoscape":
                        all_cfgs[p.name] = p_cfg.to_cytoscape_elements()
                    else:
                        all_cfgs[p.name] = p_cfg.model_dump()
                content = json.dumps(all_cfgs, indent=2)
            else:
                para = model.get_paragraph(target_name)
                if not para:
                    for s in model.sections:
                        if s.name.upper().strip() == target_name.upper():
                            para = ParagraphNode(name=s.name, location=s.location, statements=s.statements)
                            break
                if not para:
                    print(f"ERROR: Procedure '{target_name}' not found in program '{model.program_id}'.", file=sys.stderr)
                    return 2

                p_cfg = build_procedure_cfg(model.program_id, para, rules=rules)
                if args.cfg_format == "cytoscape":
                    content = p_cfg.to_cytoscape_json()
                else:
                    content = p_cfg.model_dump_json(indent=2)

            write_start = time.perf_counter()
            _write_output(content, args.output)
            write_dur = (time.perf_counter() - write_start) * 1000
            log_verbose(f"Output written in {write_dur:.2f} ms")
            total_dur = (time.perf_counter() - overall_start) * 1000
            out_desc = args.output if args.output else "stdout"
            log_info(f"CFG generation completed in {total_dur:.2f} ms -> {out_desc}")
            return 0

        # E. Default Mode: Output Canonical IR JSON
        log_info("Serializing Canonical IR to JSON...")
        json_start = time.perf_counter()
        content = json.dumps(raw_dict, indent=2)
        json_dur = (time.perf_counter() - json_start) * 1000
        log_verbose(f"JSON serialization completed in {json_dur:.2f} ms")

        write_start = time.perf_counter()
        _write_output(content, args.output)
        write_dur = (time.perf_counter() - write_start) * 1000
        log_verbose(f"Output written in {write_dur:.2f} ms")

        total_dur = (time.perf_counter() - overall_start) * 1000
        out_desc = args.output if args.output else "stdout"
        log_info(f"Canonical IR JSON generated in {total_dur:.2f} ms -> {out_desc}")
        return 0

    except Exception as e:
        print(f"ERROR: Pipeline generation failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())