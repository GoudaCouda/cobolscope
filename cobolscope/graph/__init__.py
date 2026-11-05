"""
cobolscope.graph - Procedure Call Graph generation, clustering, and visual renderers.
"""

from .models import (
    GraphNodeType,
    GraphEdgeType,
    CallGraphCluster,
    CallGraphNode,
    CallGraphEdge,
    CallGraph,
    GraphConfig,
    CfgNodeType,
    CfgEdgeType,
    CfgStatementItem,
    CfgNode,
    CfgEdge,
    IntraprocedureCfg,
)
from .classifier import CLUSTER_THEMES, ParagraphClassifier
from .heuristics import (
    GraphMetrics,
    LayoutHeuristics,
    compute_graph_metrics,
    calculate_layout_heuristics,
)
from .cloning import (
    identify_clone_candidates,
    apply_node_cloning,
)
from .builder import (
    CallGraphBuilder,
    CallGraphGenerator,
    build_call_graph,
    generate_call_graph,
)
from .renderers import (
    render_dot,
    render_svg,
    render_html,
    render_call_graph,
    get_jinja_environment,
)
from .cfg_builder import IntraprocedureCfgBuilder, build_procedure_cfg
from .termination import TerminationClassifier
from .utils import (
    SccResult,
    DominatorResult,
    PostDominatorResult,
    tarjan_scc,
    compute_dominators,
    compute_post_dominators,
)
from .jcl_graph import (
    render_jcl_cytoscape_elements,
    render_jcl_graph_json,
    render_jcl_html,
)

__all__ = [
    "GraphNodeType",
    "GraphEdgeType",
    "CallGraphCluster",
    "CallGraphNode",
    "CallGraphEdge",
    "CallGraph",
    "GraphConfig",
    "GraphMetrics",
    "LayoutHeuristics",
    "CLUSTER_THEMES",
    "ParagraphClassifier",
    "render_dot",
    "render_svg",
    "render_html",
    "render_call_graph",
    "get_jinja_environment",
    "CallGraphBuilder",
    "CallGraphGenerator",
    "build_call_graph",
    "generate_call_graph",
    "compute_graph_metrics",
    "calculate_layout_heuristics",
    "identify_clone_candidates",
    "apply_node_cloning",
    "CfgNodeType",
    "CfgEdgeType",
    "CfgStatementItem",
    "CfgNode",
    "CfgEdge",
    "IntraprocedureCfg",
    "IntraprocedureCfgBuilder",
    "build_procedure_cfg",
    "TerminationClassifier",
    "SccResult",
    "DominatorResult",
    "PostDominatorResult",
    "tarjan_scc",
    "compute_dominators",
    "compute_post_dominators",
    "render_jcl_cytoscape_elements",
    "render_jcl_graph_json",
    "render_jcl_html",
]
