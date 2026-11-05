"""
cobolscope.graph.models
~~~~~~~~~~~~~~~~~~~~~~~~

Unified data models and schemas for Level-2 Procedure Call Graphs and Level-3 Intra-Procedural Control Flow Graphs (CFG).
"""

from __future__ import annotations
import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Any, Union
from pydantic import BaseModel, ConfigDict, Field


class GraphNodeType(str, Enum):
    MAIN_DRIVER = "MAIN_DRIVER"
    INITIALIZATION = "INITIALIZATION"
    FILE_IO = "FILE_IO"
    DATABASE_IO = "DATABASE_IO"
    BUSINESS_LOGIC = "BUSINESS_LOGIC"
    TABLE_LOOKUP = "TABLE_LOOKUP"
    ERROR_HANDLING = "ERROR_HANDLING"
    TERMINATION = "TERMINATION"
    ROUTINE_EXIT = "ROUTINE_EXIT"
    GENERIC = "GENERIC"


class GraphEdgeType(str, Enum):
    PERFORM = "PERFORM"
    PERFORM_THRU = "PERFORM_THRU"
    CALL = "CALL"
    GO_TO = "GO_TO"
    FALLTHROUGH = "FALLTHROUGH"
    ERROR_BRANCH = "ERROR_BRANCH"


class CallGraphCluster(BaseModel):
    """Represents a functional subgraph grouping related routines."""
    model_config = ConfigDict(populate_by_name=True)

    id: str
    name: str
    color: str = "#2B6CB0"
    fill_color: str = "#F0F9FF"
    text_color: str = "#1A365D"
    node_ids: List[str] = Field(default_factory=list)


class CallGraphNode(BaseModel):
    """Represents a paragraph routine as a node in the call graph."""
    model_config = ConfigDict(populate_by_name=True)

    id: str
    name: str
    section: Optional[str] = None
    node_type: GraphNodeType = GraphNodeType.GENERIC
    cluster_id: str = "cluster_generic"
    start_line: int = 0
    end_line: int = 0
    source_file: str = ""
    statement_count: int = 0
    cyclomatic_complexity: int = 1
    is_entry_point: bool = False
    is_terminal: bool = False
    is_exit_paragraph: bool = False
    is_unreachable: bool = False
    io_summary: Dict[str, int] = Field(default_factory=dict)
    source_field_ids: List[str] = Field(default_factory=list)
    target_field_ids: List[str] = Field(default_factory=list)
    called_by: List[str] = Field(default_factory=list)
    successors: List[str] = Field(default_factory=list)
    fallthrough_successor: Optional[str] = None
    collapsed_exit_nodes: List[str] = Field(default_factory=list)
    is_cfg_eligible: bool = True
    cfg_eligibility_reason: str = ""
    cfg_elements: List[Dict[str, Any]] = Field(default_factory=list)
    cfg_linear_statements: List[Dict[str, Any]] = Field(default_factory=list)
    is_clone: bool = False
    original_name: Optional[str] = None
    clone_index: int = 0
    clone_total: int = 0
    clone_caller: Optional[str] = None


class CallGraphEdge(BaseModel):
    """Represents a control transfer or procedure invocation edge."""
    model_config = ConfigDict(populate_by_name=True)

    source: str
    target: str
    edge_type: GraphEdgeType = GraphEdgeType.PERFORM
    label: Optional[str] = None
    line_number: Optional[int] = None


class CallGraph(BaseModel):
    """The complete in-memory Level-2 Procedure Call Graph."""
    model_config = ConfigDict(populate_by_name=True)

    program_id: str
    entry_point: Optional[str] = None
    nodes: Dict[str, CallGraphNode] = Field(default_factory=dict)
    edges: List[CallGraphEdge] = Field(default_factory=list)
    clusters: List[CallGraphCluster] = Field(default_factory=list)
    total_paragraphs: int = 0
    total_calls: int = 0
    max_depth: int = 0
    has_cycles: bool = False
    cycles: List[List[str]] = Field(default_factory=list)
    sccs: List[List[str]] = Field(default_factory=list)
    reachability_transitions_count: int = 0
    hidden_error_nodes: List[str] = Field(default_factory=list)
    cloned_node_count: int = 0
    source_file: str = ""
    source_code: Optional[str] = None


CLUSTER_THEMES: Dict[GraphNodeType, Dict[str, str]] = {
    GraphNodeType.MAIN_DRIVER: {
        "id": "cluster_main_driver",
        "name": "Main Control & Driver",
        "color": "#1A365D",
        "fill_color": "#EBF4FF",
        "text_color": "#1A365D",
    },
    GraphNodeType.INITIALIZATION: {
        "id": "cluster_init",
        "name": "Initialization & Housekeeping",
        "color": "#2C5282",
        "fill_color": "#EBF8FF",
        "text_color": "#2C5282",
    },
    GraphNodeType.BUSINESS_LOGIC: {
        "id": "cluster_logic",
        "name": "Business & Transaction Logic",
        "color": "#0078D4",
        "fill_color": "#F0F8FF",
        "text_color": "#004B87",
    },
    GraphNodeType.FILE_IO: {
        "id": "cluster_file_io",
        "name": "File I/O Operations",
        "color": "#107C41",
        "fill_color": "#F2F9F4",
        "text_color": "#0B5A2F",
    },
    GraphNodeType.DATABASE_IO: {
        "id": "cluster_database_io",
        "name": "Database & Subsystem Access",
        "color": "#008272",
        "fill_color": "#F0FDFB",
        "text_color": "#005A4E",
    },
    GraphNodeType.TABLE_LOOKUP: {
        "id": "cluster_table",
        "name": "Table & Memory Lookups",
        "color": "#5C2D91",
        "fill_color": "#FAF5FF",
        "text_color": "#441D6A",
    },
    GraphNodeType.ERROR_HANDLING: {
        "id": "cluster_error",
        "name": "Error Handling & Traps",
        "color": "#DC2626",
        "fill_color": "#FEF2F2",
        "text_color": "#991B1B",
    },
    GraphNodeType.TERMINATION: {
        "id": "cluster_termination",
        "name": "Program Termination & Wrap-Up",
        "color": "#475569",
        "fill_color": "#F8FAFC",
        "text_color": "#1E293B",
    },
    GraphNodeType.ROUTINE_EXIT: {
        "id": "cluster_exit",
        "name": "Routine Return Points",
        "color": "#605E5C",
        "fill_color": "#F8F8F8",
        "text_color": "#323130",
    },
    GraphNodeType.GENERIC: {
        "id": "cluster_generic",
        "name": "General Procedures",
        "color": "#4A5568",
        "fill_color": "#F7FAFC",
        "text_color": "#2D3748",
    },
}


@dataclass
class GraphMetrics:
    """Mathematical graph topology metrics calculated from a CallGraph."""
    total_nodes: int
    total_edges: int
    density: float
    avg_degree: float
    max_in_degree: int
    max_out_degree: int
    max_rank_width: int
    hierarchy_depth: int
    aspect_ratio: float
    scale_category: str  # "small", "medium", "large", "massive"
    high_indegree_nodes: List[str]

    def to_dict(self) -> Dict[str, Any]:
        from dataclasses import asdict
        return asdict(self)


@dataclass
class LayoutHeuristics:
    """Dynamically computed layout parameters for Graphviz, Dagre, and ELK."""
    ranker: str             # "network-simplex" | "tight-tree" | "longest-path"
    nodesep_in: float       # Graphviz nodesep (inches)
    ranksep_in: float       # Graphviz ranksep (inches)
    cyto_nodesep: int       # Cytoscape Dagre/ELK node separation (px)
    cyto_ranksep: int       # Cytoscape Dagre/ELK rank separation (px)
    splines: str            # "ortho" | "spline" | "polyline"
    recommend_elk: bool     # True if ELK should be recommended/defaulted
    recommend_cloning: bool # True if node cloning would significantly disentangle the graph
    summary_label: str      # Human-readable summary for UI telemetry/badges

    def to_dict(self) -> Dict[str, Any]:
        from dataclasses import asdict
        return asdict(self)




class GraphConfig(BaseModel):
    """
    Configuration options for CallGraph generation, clustering, layout, and rendering.
    Consolidates layout heuristics, cloning flags, and visual tuning into a single cohesive seam.
    """
    model_config = ConfigDict(populate_by_name=True)

    hide_fallthrough: bool = True
    collapse_exits: bool = True
    enable_clustering: bool = False
    cluster_mode: str = "none"
    compact_nodes: bool = True
    concentrate: bool = True
    splines: str = "spline"
    hide_error_traps: bool = True
    enable_cloning: bool = False
    clone_mode: str = "section"
    clone_threshold: int = 3
    ranker: Optional[str] = None
    nodesep: Optional[float] = None
    ranksep: Optional[float] = None
    dynamic_heuristics: bool = True
    initial_engine: str = "cytoscape"
    asset_mode: Union[str, Any] = "inline"
    assets_rel_path: str = "assets"


class CfgNodeType(str, Enum):
    ENTRY = "ENTRY"               # Routine entry point
    BASIC_BLOCK = "BASIC_BLOCK"   # Linear statement sequence (MOVE, ADD, COMPUTE, etc.)
    DECISION = "DECISION"         # Branching decision (IF condition, EVALUATE subject)
    LOOP_HEADER = "LOOP_HEADER"   # Inline PERFORM loop test (UNTIL, TIMES, VARYING)
    CALL_SITE = "CALL_SITE"       # Subprogram CALL or procedure PERFORM invocation
    JUMP = "JUMP"                 # Unconditional GO TO transfer
    TERMINAL = "TERMINAL"         # GOBACK, STOP RUN, or fatal abend
    EXIT = "EXIT"                 # Normal routine return point / fallthrough
    MERGE = "MERGE"               # Convergence point where branches reunite
    UNREACHABLE = "UNREACHABLE"   # Unreachable / dead code statement sequence


class CfgEdgeType(str, Enum):
    FALLTHROUGH = "FALLTHROUGH"   # Unconditional sequential flow
    TRUE_BRANCH = "TRUE_BRANCH"   # Condition is met (IF-THEN, UNTIL-TRUE)
    FALSE_BRANCH = "FALSE_BRANCH" # Condition is not met (IF-ELSE, UNTIL-FALSE)
    WHEN_BRANCH = "WHEN_BRANCH"   # EVALUATE WHEN match
    WHEN_OTHER = "WHEN_OTHER"     # EVALUATE WHEN OTHER fallback
    LOOP_BODY = "LOOP_BODY"       # Flow entering loop iteration
    LOOP_EXIT = "LOOP_EXIT"       # Flow exiting loop
    EXCEPTION = "EXCEPTION"       # ON SIZE ERROR, INVALID KEY, AT END, ON EXCEPTION
    JUMP = "JUMP"                 # GO TO target
    FALLTHROUGH_DEFAULT = "FALLTHROUGH_DEFAULT"  # Default fallthrough (e.g. GO TO DEPENDING ON out-of-range)
    UNREACHABLE = "UNREACHABLE"   # Unreachable flow transition


class CfgStatementItem(BaseModel):
    """Traceable statement item embedded inside a Basic Block."""
    model_config = ConfigDict(populate_by_name=True)

    type: str                     # MOVE, ADD, COMPUTE, READ, WRITE, etc.
    start_line: int = 0
    end_line: int = 0
    text: str = ""                # Cleaned COBOL text (e.g., "MOVE A TO B")
    target_fields: List[str] = Field(default_factory=list)
    source_fields: List[str] = Field(default_factory=list)


class CfgNode(BaseModel):
    """Represents a node in the intra-procedural CFG."""
    model_config = ConfigDict(populate_by_name=True)

    id: str
    node_type: CfgNodeType
    label: str
    condition: Optional[str] = None
    statements: List[CfgStatementItem] = Field(default_factory=list)
    start_line: int = 0
    end_line: int = 0
    is_terminal: bool = False


class CfgEdge(BaseModel):
    """Represents a directed control flow edge in the intra-procedural CFG."""
    model_config = ConfigDict(populate_by_name=True)

    source: str
    target: str
    edge_type: CfgEdgeType = CfgEdgeType.FALLTHROUGH
    label: Optional[str] = None
    condition: Optional[str] = None


class IntraprocedureCfg(BaseModel):
    """Complete Level 3 Intra-Procedural Control Flow Graph for a single procedure."""
    model_config = ConfigDict(populate_by_name=True)

    program_id: str
    paragraph_name: str
    section_name: Optional[str] = None
    cyclomatic_complexity: int = 1
    statement_count: int = 0
    is_eligible: bool = True
    eligibility_reason: str = ""
    nodes: Dict[str, CfgNode] = Field(default_factory=dict)
    edges: List[CfgEdge] = Field(default_factory=list)
    entry_node_id: str = "entry"
    exit_node_ids: List[str] = Field(default_factory=list)
    dominators: Dict[str, Optional[str]] = Field(default_factory=dict)
    post_dominators: Dict[str, Optional[str]] = Field(default_factory=dict)
    dead_code_nodes: List[str] = Field(default_factory=list)
    terminal_node_ids: List[str] = Field(default_factory=list)

    def to_cytoscape_elements(self) -> List[Dict[str, Any]]:
        """
        Converts the CFG into Cytoscape.js elements (nodes and edges)
        styled specifically for Level 3 intra-procedural control flow.
        """
        elements: List[Dict[str, Any]] = []

        if not self.is_eligible:
            return elements

        for node_id, node in self.nodes.items():
            classes = ["cfg-node", f"cfg-{node.node_type.value.lower()}"]
            if node.is_terminal:
                classes.append("cfg-terminal")

            # Format multi-line display label
            display_lines: List[str] = []
            short_lines: List[str] = []
            full_lines: List[str] = []
            is_expandable = False

            if node.node_type == CfgNodeType.ENTRY:
                display_lines.append(f"[ENTRY] {self.paragraph_name}")
                if node.start_line > 0:
                    display_lines.append(f"L{node.start_line}")
            elif node.node_type in (CfgNodeType.EXIT, CfgNodeType.TERMINAL):
                display_lines.append(node.label)
                if node.start_line > 0:
                    display_lines.append(f"L{node.start_line}")
            elif node.node_type == CfgNodeType.DECISION:
                cond = (node.condition or "").strip()
                line_str = f"L{node.start_line}" if node.start_line > 0 else ""
                if len(cond) > 38:
                    is_expandable = True
                    classes.append("cfg-expandable")
                    short_lines = [node.label, f"[{cond[:35]}...]"]
                    if line_str:
                        short_lines.append(line_str)
                    short_lines.append("...")

                    full_lines = [node.label, f"[{cond}]"]
                    if line_str:
                        full_lines.append(line_str)
                    display_lines = list(short_lines)
                else:
                    display_lines.append(node.label)
                    if cond:
                        display_lines.append(f"[{cond}]")
                    if line_str:
                        display_lines.append(line_str)
            elif node.node_type == CfgNodeType.LOOP_HEADER:
                cond = (node.condition or "").strip()
                line_str = f"L{node.start_line}" if node.start_line > 0 else ""
                if len(cond) > 38:
                    is_expandable = True
                    classes.append("cfg-expandable")
                    short_lines = [node.label, f"UNTIL: {cond[:35]}..."]
                    if line_str:
                        short_lines.append(line_str)
                    short_lines.append("...")

                    full_lines = [node.label, f"UNTIL: {cond}"]
                    if line_str:
                        full_lines.append(line_str)
                    display_lines = list(short_lines)
                else:
                    display_lines.append(node.label)
                    if cond:
                        display_lines.append(f"UNTIL: {cond}")
                    if line_str:
                        display_lines.append(line_str)
            elif node.node_type == CfgNodeType.BASIC_BLOCK:
                # Present statements cleanly and directly without artificial sequence headers
                for s in node.statements:
                    s_text = (s.text or s.type).strip()
                    full_lines.append(s_text)

                has_many_stmts = len(node.statements) > 4
                any_clipped_lines = any(len((s.text or s.type).strip()) > 38 for s in node.statements)

                if has_many_stmts or any_clipped_lines:
                    is_expandable = True
                    classes.append("cfg-expandable")
                    limit = 4 if has_many_stmts else len(node.statements)
                    for s in node.statements[:limit]:
                        s_text = (s.text or s.type).strip()
                        if len(s_text) > 38:
                            s_text = s_text[:35] + "..."
                        short_lines.append(s_text)

                    if has_many_stmts:
                        remaining = len(node.statements) - 4
                        short_lines.append(f"+{remaining} more...")

                    display_lines = list(short_lines)
                else:
                    short_lines = list(full_lines)
                    display_lines = list(full_lines)
            elif node.node_type == CfgNodeType.UNREACHABLE:
                classes.append("cfg-unreachable")
                display_lines.append(f"[UNREACHABLE] {node.label}")
                for s in node.statements:
                    s_text = (s.text or s.type).strip()
                    full_lines.append(s_text)
                if node.statements:
                    short_lines = [f"[UNREACHABLE] {node.label}"] + [s.text or s.type for s in node.statements[:3]]
                    if len(node.statements) > 3:
                        short_lines.append(f"+{len(node.statements) - 3} more...")
                        is_expandable = True
                        classes.append("cfg-expandable")
                    display_lines = list(short_lines)
            elif node.node_type == CfgNodeType.CALL_SITE:
                display_lines.append(node.label)
                if node.start_line > 0:
                    display_lines.append(f"L{node.start_line}")
            elif node.node_type == CfgNodeType.MERGE:
                display_lines.append("[MERGE]")
            else:
                display_lines.append(node.label)
                if node.start_line > 0:
                    display_lines.append(f"L{node.start_line}")

            elements.append({
                "data": {
                    "id": node.id,
                    "label": "\n".join(display_lines),
                    "short_label": "\n".join(short_lines) if short_lines else "\n".join(display_lines),
                    "full_label": "\n".join(full_lines) if full_lines else "\n".join(display_lines),
                    "node_type": node.node_type.value,
                    "condition": node.condition or "",
                    "start_line": node.start_line,
                    "end_line": node.end_line,
                    "is_terminal": node.is_terminal,
                    "statement_count": len(node.statements),
                    "is_expandable": is_expandable,
                    "is_expanded": False,
                    "statements": [s.model_dump() for s in node.statements],
                },
                "classes": " ".join(classes),
            })

        for edge in self.edges:
            if edge.source not in self.nodes or edge.target not in self.nodes:
                continue

            classes = ["cfg-edge", f"cfg-edge-{edge.edge_type.value.lower().replace('_', '-')}"]
            label_text = edge.label or ""
            if edge.edge_type == CfgEdgeType.TRUE_BRANCH and not label_text:
                label_text = "YES"
            elif edge.edge_type == CfgEdgeType.FALSE_BRANCH and not label_text:
                label_text = "NO"
            elif edge.edge_type == CfgEdgeType.FALLTHROUGH_DEFAULT and not label_text:
                label_text = "DEFAULT"
            elif edge.edge_type == CfgEdgeType.EXCEPTION and not label_text:
                label_text = "EXCEPTION"

            elements.append({
                "data": {
                    "id": f"cfg_e_{edge.source}_{edge.target}_{edge.edge_type.value}",
                    "source": edge.source,
                    "target": edge.target,
                    "edge_type": edge.edge_type.value,
                    "label": label_text,
                },
                "classes": " ".join(classes),
            })

        return elements

    def to_cytoscape_json(self) -> str:
        """Returns JSON string of Cytoscape elements."""
        return json.dumps(self.to_cytoscape_elements(), indent=2)
