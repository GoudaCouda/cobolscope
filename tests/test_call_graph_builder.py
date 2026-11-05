"""
Unit tests for the deep CallGraphBuilder module and build_call_graph seam.
"""

import unittest
from cobolscope.models import (
    ProgramModel,
    ParagraphNode,
    PerformStatementNode,
    SourceLocation,
)
from cobolscope.graph import (
    CallGraphBuilder,
    build_call_graph,
    render_call_graph,
    CallGraph,
    GraphConfig,
)


class TestCallGraphBuilder(unittest.TestCase):
    def setUp(self):
        # Create a simple synthetic ProgramModel with 3 paragraphs
        # MAIN performs CALC and EXIT-PARA
        p_main = ParagraphNode(
            name="0000-MAIN",
            location=SourceLocation(start_line=1, end_line=10),
            statements=[
                PerformStatementNode(target="1000-CALC"),
                PerformStatementNode(target="9999-EXIT"),
            ],
            calls=["1000-CALC", "9999-EXIT"],
            successors=["1000-CALC"],
        )
        p_calc = ParagraphNode(
            name="1000-CALC",
            location=SourceLocation(start_line=11, end_line=20),
            statements=[],
            called_by=["0000-MAIN"],
            successors=["9999-EXIT"],
        )
        p_exit = ParagraphNode(
            name="9999-EXIT",
            location=SourceLocation(start_line=21, end_line=25),
            statements=[],
            called_by=["0000-MAIN"],
        )
        self.model = ProgramModel(
            program_id="TESTPROG",
            paragraphs=[p_main, p_calc, p_exit],
        )

    def test_call_graph_builder_produces_typed_call_graph(self):
        config = GraphConfig(hide_fallthrough=True, enable_clustering=False, collapse_exits=False)
        builder = CallGraphBuilder(config=config)
        graph = builder.build(self.model)

        self.assertIsInstance(graph, CallGraph)
        self.assertEqual(graph.program_id, "TESTPROG")
        self.assertIn("0000-MAIN", graph.nodes)
        self.assertIn("1000-CALC", graph.nodes)
        self.assertIn("9999-EXIT", graph.nodes)
        self.assertTrue(graph.nodes["0000-MAIN"].is_entry_point)

    def test_build_call_graph_convenience_function(self):
        graph = build_call_graph(self.model, collapse_exits=False)
        self.assertIsInstance(graph, CallGraph)
        self.assertEqual(len(graph.nodes), 3)

    def test_call_graph_builder_exit_collapsing(self):
        config = GraphConfig(collapse_exits=True)
        builder = CallGraphBuilder(config=config)
        graph = builder.build(self.model)

        self.assertIn("0000-MAIN", graph.nodes)
        self.assertIn("1000-CALC", graph.nodes)
        self.assertNotIn("9999-EXIT", graph.nodes)
        self.assertIn("9999-EXIT", graph.nodes["1000-CALC"].collapsed_exit_nodes)

    def test_lazy_cfg_construction(self):
        # Paragraph with branches (eligible for CFG)
        from cobolscope.models import IfStatementNode
        p_branch = ParagraphNode(
            name="2000-BRANCH",
            location=SourceLocation(start_line=30, end_line=40),
            statements=[
                IfStatementNode(condition="A = B", then_statements=[]),
            ],
        )
        model = ProgramModel(
            program_id="BRANCHPROG",
            paragraphs=[p_branch],
        )

        builder = CallGraphBuilder()
        graph = builder.build(model)

        # 1. Verify build() did not eagerly populate _cfg_cache
        self.assertEqual(len(builder._cfg_cache), 0)

        # 2. Node is identified as eligible based on complexity (cc=2)
        node = graph.nodes["2000-BRANCH"]
        self.assertTrue(node.is_cfg_eligible)
        self.assertEqual(node.cfg_elements, [])

        # 3. get_procedure_cfg builds on demand
        cfg = builder.get_procedure_cfg("2000-BRANCH")
        self.assertIsNotNone(cfg)
        self.assertTrue(cfg.is_eligible)
        self.assertIn("2000-BRANCH", builder._cfg_cache)

    def test_render_call_graph_seam(self):
        graph = build_call_graph(self.model, collapse_exits=False)

        dot = render_call_graph(graph, format="dot")
        self.assertIn("digraph", dot)
        self.assertIn("0000-MAIN", dot)

        cyto = render_call_graph(graph, format="cytoscape")
        self.assertIn("elements", cyto)
        self.assertIn("0000-MAIN", cyto)

        ir_json = render_call_graph(graph, format="json")
        self.assertIn('"program_id": "TESTPROG"', ir_json)

        html = render_call_graph(graph, format="html")
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("TESTPROG", html)


if __name__ == "__main__":
    unittest.main()
