"""Python vs. Rust call-graph parity checks across Bank of Z and edge-case fixtures."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from cobolscope.graph import CallGraphGenerator
from cobolscope.models import ProgramModel
from cobolscope.parser import parse

ROOT = Path(__file__).resolve().parent.parent
BANK_COBOL_DIR = ROOT / "tests" / "fixtures" / "bank_of_z" / "cobol"
BANK_COPY_DIR = ROOT / "tests" / "fixtures" / "bank_of_z" / "copy"
RUST_BIN = ROOT / "target" / "debug" / ("cobolscope.exe" if os.name == "nt" else "cobolscope")

BANK_PROGRAMS = sorted(BANK_COBOL_DIR.glob("*.cbl"))
EXTRA_FIXTURES = [
    ROOT / "tests" / "fixtures" / "TEST-GRAPH-EDGE-CASES.cbl",
    ROOT / "tests" / "grammar_probe" / "fixtures" / "SECTION-DISPATCH.cbl",
]


def _ensure_rust_bin() -> Path:
    if not RUST_BIN.is_file():
        subprocess.run(["cargo", "build"], cwd=ROOT, check=True)
    return RUST_BIN


def _rust_graph(source: Path, out_json: Path, copy_dir: Path | None) -> dict:
    cmd = [str(_ensure_rust_bin()), str(source), "--graph", "--graph-format", "json", "-o", str(out_json)]
    if copy_dir is not None:
        cmd.extend(["-I", str(copy_dir)])
    subprocess.run(cmd, cwd=ROOT, check=True)
    return json.loads(out_json.read_text(encoding="utf-8"))


def _py_graph(source: Path, copy_dir: Path | None) -> dict:
    dirs = [str(copy_dir)] if copy_dir is not None else []
    model = ProgramModel.from_dict(parse(source, copybook_dirs=dirs))
    return json.loads(CallGraphGenerator(model).to_json())


def _iter_nodes(graph: dict) -> list[dict]:
    nodes = graph["nodes"]
    return list(nodes.values()) if isinstance(nodes, dict) else nodes


def _rust_edge_set(graph: dict) -> set[tuple[str, str, str]]:
    id_to_node = {n["id"]: n for n in _iter_nodes(graph)}
    edges = set()
    for e in graph["edges"]:
        etype = e["edge_type"]
        if etype == "FALLTHROUGH":
            continue
        src = id_to_node[e["source"]]
        tgt = id_to_node[e["target"]]
        src_name = (src.get("label") or src.get("name") or src["id"]).upper()
        tgt_name = (tgt.get("label") or tgt.get("name") or tgt["id"]).upper()
        edges.add((src_name, etype, tgt_name))
    return edges


def _assert_structural_parity(py_g: dict, rs_g: dict) -> None:
    rs_nodes = _iter_nodes(rs_g)
    rs_by_id = {n["id"]: n for n in rs_nodes}
    rs_labels = {(n.get("label") or n.get("name") or "").upper() for n in rs_nodes}
    rs_names = {(n.get("name") or "").upper() for n in rs_nodes}
    rs_sections = {(n.get("section") or "").upper() for n in rs_nodes if n.get("section")}

    # 1. Entry node exists in Rust.
    assert any(n.get("is_entry") for n in rs_nodes), "Rust graph must mark an entry node"

    # 2. Statement-less SECTION + first paragraph inherits SECTION name (never PTD010).
    if "POPULATE-TIME-DATE" in rs_sections:
        assert "POPULATE-TIME-DATE" in rs_labels
        assert "PTD010" not in rs_labels

    # 3. Every Python node matches a Rust label or section.
    py_nodes = _iter_nodes(py_g)
    for n in py_nodes:
        py_name = (n.get("label") or n.get("name") or n["id"]).upper()
        assert (
            py_name in rs_labels or py_name in rs_sections or py_name in rs_names
        ), f"Missing Python node {py_name} in Rust graph"

    # 4. Every non-fallthrough Python edge maps to a Rust edge (allowing section->first-para aliasing).
    rs_edges = _rust_edge_set(rs_g)
    rs_alias_map: dict[str, set[str]] = {}
    for n in rs_nodes:
        lbl = (n.get("label") or n.get("name") or "").upper()
        sec = (n.get("section") or "").upper()
        rs_alias_map.setdefault(lbl, set()).add(lbl)
        if sec:
            rs_alias_map.setdefault(sec, set()).add(lbl)

    py_id_to_name = {n["id"]: (n.get("label") or n.get("name") or n["id"]).upper() for n in py_nodes}
    for e in py_g["edges"]:
        etype = e["edge_type"]
        if etype == "FALLTHROUGH":
            continue
        src = py_id_to_name.get(e["source"], e["source"]).upper()
        tgt = py_id_to_name.get(e["target"], e["target"]).upper()
        src_candidates = rs_alias_map.get(src, {src})
        tgt_candidates = rs_alias_map.get(tgt, {tgt})
        assert any(
            (s, etype, t) in rs_edges for s in src_candidates for t in tgt_candidates
        ), f"Python edge ({src}, {etype}, {tgt}) missing in Rust edges"

    # 5. No FALLTHROUGH edges out of PERFORM-only EXIT paragraphs (e.g. GMOOH999, PTD999).
    for e in rs_g["edges"]:
        if e["edge_type"] != "FALLTHROUGH":
            continue
        src = rs_by_id[e["source"]]
        tgt = rs_by_id[e["target"]]
        src_name = (src.get("name") or "").upper()
        if src_name in {"GMOOH999", "GMOFH999", "PTD999"} and src.get("section") != tgt.get("section"):
            pytest.fail(
                f"PERFORM-only EXIT paragraph {src_name} fell through to {tgt.get('label')}"
            )


@pytest.mark.parametrize("source", BANK_PROGRAMS, ids=[p.stem for p in BANK_PROGRAMS])
def test_bank_of_z_graph_parity(source: Path, tmp_path: Path) -> None:
    py_g = _py_graph(source, BANK_COPY_DIR)
    rs_g = _rust_graph(source, tmp_path / f"{source.stem}.json", BANK_COPY_DIR)
    _assert_structural_parity(py_g, rs_g)


@pytest.mark.parametrize("source", EXTRA_FIXTURES, ids=[p.stem for p in EXTRA_FIXTURES])
def test_edge_case_graph_parity(source: Path, tmp_path: Path) -> None:
    py_g = _py_graph(source, None)
    rs_g = _rust_graph(source, tmp_path / f"{source.stem}.json", None)
    _assert_structural_parity(py_g, rs_g)
