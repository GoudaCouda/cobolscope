"""
cobolscope.pipeline.models
~~~~~~~~~~~~~~~~~~~~~~~~~~

Domain models, configuration options, progress events, and execution results
for the Analysis Pipeline seam.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from cobolscope.assets import AssetMode
from cobolscope.models.program import ProgramModel
from cobolscope.models.jcl import JclJobModel
from cobolscope.portfolio.models import PortfolioModel
from cobolscope.rules import GlobalRules, EffectiveProgramRules


class ProgressEventType(Enum):
    """Lifecycle event types emitted by the Analysis Pipeline."""
    TARGET_DISCOVERED = auto()
    CACHE_EVALUATED = auto()
    PARSE_STARTED = auto()
    PROGRAM_PARSED = auto()
    JOB_PARSED = auto()
    PORTFOLIO_LINKED = auto()
    ARTIFACT_GENERATED = auto()
    PORTAL_ASSEMBLED = auto()
    LOG_MESSAGE = auto()


@dataclass(frozen=True)
class ProgressEvent:
    """Structured progress and telemetry record emitted during pipeline execution."""
    event_type: ProgressEventType
    message: str
    target: Optional[str] = None
    level: str = "INFO"  # "INFO", "VERBOSE", "WARNING", "ERROR"
    payload: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PipelineConfig:
    """Configuration options governing pipeline parsing, caching, and artifact generation."""
    # Parsing & Syntax
    format: str = "FIXED"
    copybook_dirs: List[Union[str, Path]] = field(default_factory=list)
    copybook_exts: List[str] = field(default_factory=list)
    ignore_syntax_errors: bool = False

    # Incremental Caching
    cache_dir: Optional[Union[str, Path]] = None
    no_cache: bool = False
    clear_cache: bool = False

    # Artifact Generation Modes
    generate_graph: bool = False
    graph_format: str = "html"
    generate_dictionary: bool = False
    dict_format: str = "markdown"
    hide_fillers: bool = False
    generate_reachability: bool = False
    save_transitions: bool = False
    cfg_target: Optional[str] = None
    generate_portal: Optional[bool] = None  # None = auto (True for batch dirs, False for single files)

    # Visualization & Layout
    asset_mode: Union[str, AssetMode] = "auto"
    graph_engine: str = "dagre"
    enable_clustering: bool = True
    cluster_mode: str = "auto"
    collapse_exits: bool = True
    show_fallthrough: bool = False
    show_error_traps: bool = False
    detailed_nodes: bool = False
    concentrate: bool = True
    splines: str = "spline"
    disentangle: Optional[str] = None
    enable_cloning: bool = False
    clone_mode: str = "section"
    clone_threshold: int = 3
    ranker: Optional[str] = None
    nodesep: Optional[float] = None
    ranksep: Optional[float] = None
    dynamic_heuristics: bool = True

    # Rules Engine
    rules_file: Optional[Union[str, Path]] = None
    rules: Optional[Union[GlobalRules, EffectiveProgramRules]] = None

    # Native Parser Runtime
    native_parser: Optional[Union[str, Path]] = None

    # Opt-in Browser WASM Preview & Demo Mode
    enable_wasm: bool = False
    demo_mode: bool = False
    wasm_dir: Optional[Union[str, Path]] = None
    yes: bool = False

    def __post_init__(self) -> None:
        if self.demo_mode:
            self.enable_wasm = True

    @classmethod
    def from_args(cls, args: Any, rules: Optional[Any] = None) -> PipelineConfig:
        """Constructs PipelineConfig from an argparse Namespace or configuration object."""
        if args is None:
            return cls(rules=rules)
        return cls(
            format=getattr(args, "format", "FIXED"),
            copybook_dirs=list(getattr(args, "copybook_dirs", []) or []),
            copybook_exts=list(getattr(args, "copybook_exts", []) or []),
            ignore_syntax_errors=getattr(args, "ignore_syntax_errors", False),
            cache_dir=getattr(args, "cache_dir", None),
            no_cache=getattr(args, "no_cache", False),
            clear_cache=getattr(args, "clear_cache", False),
            generate_graph=getattr(args, "generate_graph", False),
            graph_format=getattr(args, "graph_format", "html"),
            generate_dictionary=getattr(args, "generate_dictionary", False),
            dict_format=getattr(args, "dict_format", "markdown"),
            hide_fillers=getattr(args, "hide_fillers", False),
            generate_reachability=getattr(args, "generate_reachability", False),
            save_transitions=bool(getattr(args, "save_transitions", False)),
            cfg_target=getattr(args, "cfg_target", None),
            generate_portal=getattr(args, "generate_portal", None),
            asset_mode=getattr(args, "asset_mode", "auto"),
            graph_engine=getattr(args, "graph_engine", "dagre"),
            enable_clustering=getattr(args, "enable_clustering", True),
            cluster_mode=getattr(args, "cluster_mode", "auto"),
            collapse_exits=getattr(args, "collapse_exits", True),
            show_fallthrough=getattr(args, "show_fallthrough", False),
            show_error_traps=getattr(args, "show_error_traps", False),
            detailed_nodes=getattr(args, "detailed_nodes", False),
            concentrate=getattr(args, "concentrate", True),
            splines=getattr(args, "splines", "spline"),
            disentangle=getattr(args, "disentangle", None),
            enable_cloning=getattr(args, "enable_cloning", False),
            clone_mode=getattr(args, "clone_mode", "section"),
            clone_threshold=getattr(args, "clone_threshold", 3),
            ranker=getattr(args, "ranker", None),
            nodesep=getattr(args, "nodesep", None),
            ranksep=getattr(args, "ranksep", None),
            dynamic_heuristics=getattr(args, "dynamic_heuristics", True),
            rules_file=getattr(args, "rules_file", None),
            rules=rules or getattr(args, "rules", None),
            native_parser=getattr(args, "native_parser", None),
            enable_wasm=bool(getattr(args, "enable_wasm", False) or getattr(args, "demo_mode", False)),
            demo_mode=bool(getattr(args, "demo_mode", False)),
            wasm_dir=getattr(args, "wasm_dir", None),
            yes=bool(getattr(args, "yes", False)),
        )


@dataclass
class ProgramResult:
    """Analysis result and associated artifacts for a single COBOL Program."""
    program_id: str
    source_path: Path
    status: str = "SUCCESS"  # "SUCCESS", "CACHED", "FAILED"
    model: Optional[ProgramModel] = None
    error: Optional[str] = None
    artifacts: Dict[str, str] = field(default_factory=dict)  # artifact key -> relative path or filename


@dataclass
class JobResult:
    """Analysis result and associated artifacts for a single JCL Job."""
    job_name: str
    source_path: Path
    status: str = "SUCCESS"  # "SUCCESS", "CACHED", "FAILED"
    model: Optional[JclJobModel] = None
    error: Optional[str] = None
    artifacts: Dict[str, str] = field(default_factory=dict)


@dataclass
class PipelineResult:
    """
    Rich in-memory execution result returned across the Analysis Pipeline seam.
    """
    target_path: Path
    is_batch: bool
    programs: Dict[str, ProgramResult] = field(default_factory=dict)
    jobs: Dict[str, JobResult] = field(default_factory=dict)
    portfolio: Optional[PortfolioModel] = None
    output_directory: Optional[Path] = None
    portal_index_path: Optional[Path] = None
    manifest: Optional[Dict[str, Any]] = None
    metrics: Dict[str, float] = field(default_factory=dict)

    @property
    def total_programs(self) -> int:
        return len(self.programs)

    @property
    def total_jobs(self) -> int:
        return len(self.jobs)

    @property
    def failed_programs_count(self) -> int:
        return sum(1 for p in self.programs.values() if p.status == "FAILED")

    @property
    def failed_jobs_count(self) -> int:
        return sum(1 for j in self.jobs.values() if j.status == "FAILED")

    @property
    def success(self) -> bool:
        """Returns True if at least one target was processed and zero targets failed."""
        if not self.programs and not self.jobs:
            return False
        return (self.failed_programs_count == 0) and (self.failed_jobs_count == 0)

    @property
    def exit_code(self) -> int:
        """
        CLI exit code:
        - 0: All programs and jobs parsed and generated successfully.
        - 1: Partial failures occurred during parsing or generation.
        - 2: No valid COBOL or JCL sources found.
        """
        if not self.programs and not self.jobs:
            return 2
        return 0 if self.success else 1
