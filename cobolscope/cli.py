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
from typing import List, Optional, Sequence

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
        help="Output destination path (portal directory, HTML, Markdown, CSV, or JSON).",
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
    controls_group.add_argument(
        "--dict-format",
        choices=["markdown", "md", "html", "csv", "record_csv", "copybook", "xlsx", "json"],
        default=None,
        help="Data dictionary format: markdown, html, csv, record_csv, copybook, xlsx, json (default: inferred from -o or markdown).",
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
        "--java-opt",
        action="append",
        dest="java_opts",
        default=[],
        metavar="OPT",
        help="Custom JVM argument passed to Java subprocess (e.g. -Xmx4g). Repeatable.",
    )
    parser.add_argument(
        "--profile-jfr",
        dest="profile_jfr",
        metavar="PATH",
        help="Record Java Flight Recorder (JFR) profile during ProLeap parsing to specified file.",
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
    """Parses command line arguments, normalizing JVM option flags with dashed values."""
    if argv is None:
        raw_args = list(sys.argv[1:])
    else:
        raw_args = list(argv)

    normalized: List[str] = []
    i = 0
    while i < len(raw_args):
        arg = raw_args[i]
        if arg in ("--java-opt", "--java-arg") and i + 1 < len(raw_args) and not raw_args[i + 1].startswith("--"):
            normalized.append(f"{arg}={raw_args[i + 1]}")
            i += 2
        else:
            normalized.append(arg)
            i += 1

    return build_arg_parser().parse_args(normalized)


def _write_output(content: str | bytes, output_path: Optional[str]) -> None:
    """Helper to write content to a file or standard output."""
    if output_path:
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            out_file.write_bytes(content)
        else:
            out_file.write_text(content, encoding="utf-8")
    elif isinstance(content, bytes):
        sys.stdout.buffer.write(content)
        sys.stdout.buffer.flush()
    else:
        try:
            sys.stdout.write(content if content.endswith("\n") else content + "\n")
            sys.stdout.flush()
        except BrokenPipeError:
            pass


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
        from cobolscope.pipeline.engine import resolve_output_path
        from cobolscope.rules_generator import generate_rules_file
        from cobolscope.models import ProgramModel

        if args.output:
            out_path, out_note = resolve_output_path(args.output)
            if out_note:
                print(f"WARNING: {out_note}", file=sys.stderr)
        else:
            out_path = Path("cobolscope-rules.yaml")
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
            from cobolscope.pipeline.engine import resolve_output_path

            out_target: Optional[Path] = None
            if args.output:
                out_target, out_note = resolve_output_path(args.output)
                if out_note:
                    print(f"WARNING: {out_note}", file=sys.stderr)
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
            elif suf in (".xlsx",):
                args.dict_format = "xlsx"
            elif suf in (".cpy",):
                args.dict_format = "copybook"
            elif suf in (".json",):
                args.dict_format = "json"
            elif not suf and not args.generate_dictionary:
                args.dict_format = "html"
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

    from cobolscope.pipeline import AnalysisPipeline, PipelineConfig, ProgressEvent, resolve_output_path

    config = PipelineConfig.from_args(args, rules=rules)
    has_explicit_mode = (
        config.generate_graph
        or config.generate_dictionary
        or config.generate_reachability
        or bool(config.save_transitions)
        or bool(config.cfg_target)
    )

    if input_path.is_dir():
        if not has_explicit_mode:
            config.generate_graph = True
            config.generate_dictionary = True

    def on_progress(evt: ProgressEvent) -> None:
        if evt.level == "VERBOSE":
            log_verbose(evt.message)
        elif evt.level == "WARNING":
            sys.stderr.write(f"[WARNING] {evt.message}\n")
            sys.stderr.flush()
        else:
            log_info(evt.message)

    try:
        result = AnalysisPipeline.run(
            target=input_path,
            config=config,
            output_dir=args.output,
            on_progress=on_progress,
        )

        # For single files without --output, print the requested artifact to stdout
        if not input_path.is_dir() and not args.output:
            prog_res = list(result.programs.values())[0] if result.programs else None
            job_res = list(result.jobs.values())[0] if result.jobs else None
            if prog_res and prog_res.model:
                if config.generate_dictionary:
                    from cobolscope.dictionary import generate_data_dictionary
                    content = generate_data_dictionary(prog_res.model, format=config.dict_format, hide_fillers=config.hide_fillers)
                    _write_output(content, None)
                elif config.generate_graph:
                    from cobolscope.graph import generate_call_graph
                    content = generate_call_graph(prog_res.model, format=config.graph_format)
                    _write_output(content, None)
                elif config.generate_reachability:
                    from cobolscope.reachability import PushdownReachabilityAnalyzer
                    content = PushdownReachabilityAnalyzer(prog_res.model, rules=rules).analyze().model_dump_json(indent=2)
                    _write_output(content, None)
                elif config.cfg_target:
                    from cobolscope.graph import build_procedure_cfg
                    target_name = config.cfg_target.strip()
                    para = prog_res.model.get_paragraph(target_name)
                    if not para:
                        for s in prog_res.model.sections:
                            if s.name.upper().strip() == target_name.upper():
                                from cobolscope.models import ParagraphNode
                                para = ParagraphNode(name=s.name, location=s.location, statements=s.statements)
                                break
                    if para:
                        p_cfg = build_procedure_cfg(prog_res.model.program_id, para, rules=rules)
                        content = p_cfg.to_cytoscape_json() if getattr(args, "cfg_format", "cytoscape") == "cytoscape" else p_cfg.model_dump_json(indent=2)
                        _write_output(content, None)
                    else:
                        print(f"ERROR: Procedure '{target_name}' not found in program '{prog_res.model.program_id}'.", file=sys.stderr)
                        return 2
                else:
                    _write_output(prog_res.model.to_json(indent=2), None)
            elif job_res and job_res.model:
                _write_output(json.dumps(job_res.model.to_dict(), indent=2), None)

        total_dur = (time.perf_counter() - overall_start) * 1000
        if result.portal_index_path:
            out_desc = str(result.portal_index_path)
        elif input_path.is_dir() and result.output_directory:
            out_desc = str(result.output_directory)
        elif args.output:
            out_desc = str(resolve_output_path(args.output)[0])
        else:
            out_desc = "stdout"
        log_info(f"Execution completed in {total_dur:.2f} ms -> {out_desc}")
        return result.exit_code

    except (FileNotFoundError, EnvironmentError) as e:
        print(f"ERROR: Environment setup error: {e}", file=sys.stderr)
        return 5
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 4
    except Exception as e:
        print(f"ERROR: Execution failed: {e}", file=sys.stderr)
        return 1



if __name__ == "__main__":
    sys.exit(main())