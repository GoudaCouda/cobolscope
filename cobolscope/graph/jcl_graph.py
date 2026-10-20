"""
cobolscope.graph.jcl_graph
~~~~~~~~~~~~~~~~~~~~~~~~~~

Cytoscape graph generator and layout engine for JCL batch job pipelines.
Models job steps, conditional executions, and dataset I/O dependencies.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from cobolscope.models.jcl import DatasetIOType, JclJobModel


def render_jcl_cytoscape_elements(
    job: JclJobModel,
    only_handoff_datasets: bool = True,
) -> List[Dict[str, Any]]:
    """
    Transforms a JclJobModel into clean, uncluttered Cytoscape.js compatible graph
    elements with step control flow and pipeline dataset handoffs.

    By default (`only_handoff_datasets=True`), standalone dataset nodes are only
    created for *Inter-Step Pipeline Handoffs* (datasets produced by one step and
    consumed by another, or persistent step outputs). Static inputs and in-stream
    control cards are bundled inside the step node metadata and badge pills to prevent
    graph 'hairballs'.
    """
    elements: List[Dict[str, Any]] = []

    # 1. First Pass: Compute Dataset Producer and Consumer Map across the job
    producers_by_dsn: Dict[str, List[Dict[str, Any]]] = {}
    consumers_by_dsn: Dict[str, List[Dict[str, Any]]] = {}

    for step in job.steps:
        for dd in step.dd_statements:
            if not dd.dsn or dd.dsn.upper() == "NULLFILE" or dd.io_type == DatasetIOType.SCRATCH:
                continue

            clean_dsn = dd.dsn.upper().strip()
            entry = {
                "step_name": step.name,
                "dd_name": dd.dd_name,
                "io_type": dd.io_type.value if hasattr(dd.io_type, "value") else str(dd.io_type),
                "disp": dd.disp,
            }

            if dd.io_type in (DatasetIOType.OUTPUT, DatasetIOType.INOUT):
                producers_by_dsn.setdefault(clean_dsn, []).append(entry)
            elif dd.io_type == DatasetIOType.INPUT:
                consumers_by_dsn.setdefault(clean_dsn, []).append(entry)

    # A dataset is a "pipeline handoff" if:
    # 1. Produced by at least one step in this job, OR
    # 2. It is a temporary passed file (&&TEMP), OR
    # 3. `only_handoff_datasets` is False (all non-scratch datasets shown)
    is_handoff_dsn = set()
    for dsn, prods in producers_by_dsn.items():
        if prods or dsn.startswith("&&"):
            is_handoff_dsn.add(dsn)

    if not only_handoff_datasets:
        is_handoff_dsn.update(consumers_by_dsn.keys())

    # 2. Job Root Parent Node (Compound Container)
    job_node_id = f"job_{job.job_name}"
    elements.append({
        "data": {
            "id": job_node_id,
            "label": f"JOB: {job.job_name}",
            "type": "job_container",
        },
        "classes": "jcl-job-container",
    })

    prev_step_id: Optional[str] = None
    rendered_dsn_nodes: set[str] = set()

    for idx, step in enumerate(job.steps, 1):
        step_id = f"step_{job.job_name}_{step.name}"

        # Collect structured DD metadata for the step card
        reads: List[Dict[str, Any]] = []
        writes: List[Dict[str, Any]] = []
        instream_cards: List[Dict[str, Any]] = []
        deletes: List[Dict[str, Any]] = []

        for dd in step.dd_statements:
            if dd.sysin_data:
                instream_cards.append({
                    "dd_name": dd.dd_name,
                    "preview": dd.sysin_data.strip(),
                })
            if not dd.dsn or dd.dsn.upper() == "NULLFILE":
                continue

            clean_dsn = dd.dsn.upper().strip()
            dd_info = {
                "dd_name": dd.dd_name,
                "dsn": clean_dsn,
                "disp": dd.disp,
                "io_type": dd.io_type.value if hasattr(dd.io_type, "value") else str(dd.io_type),
            }

            if dd.io_type in (DatasetIOType.OUTPUT, DatasetIOType.INOUT):
                writes.append(dd_info)
            elif dd.io_type == DatasetIOType.DELETE:
                deletes.append(dd_info)
            elif dd.io_type == DatasetIOType.SCRATCH:
                pass
            else:
                reads.append(dd_info)

        # Build clean, high-density step card label
        label_lines = [step.name]
        if step.actual_program:
            label_lines.append(f"[{step.step_type}: {step.target} \u2192 {step.actual_program}]")
        else:
            label_lines.append(f"[{step.step_type}: {step.target}]")

        badges = []
        if reads:
            badges.append(f"\u21e5 {len(reads)} In")
        if writes:
            badges.append(f"\u21e8 {len(writes)} Out")
        if instream_cards:
            badges.append(f"\ud83d\udcc4 {len(instream_cards)} Sysin")
        if badges:
            label_lines.append(" | ".join(badges))

        if step.cond:
            label_lines.append(f"COND={step.cond}")

        step_classes = ["jcl-step-node"]
        if step.step_type == "PGM":
            step_classes.append("jcl-step-pgm")
        else:
            step_classes.append("jcl-step-proc")

        elements.append({
            "data": {
                "id": step_id,
                "label": "\n".join(label_lines),
                "parent": job_node_id,
                "step_name": step.name,
                "step_type": step.step_type,
                "target": step.target,
                "actual_program": step.actual_program or "",
                "db2_plan": step.db2_plan or "",
                "parm": step.parm or "",
                "cond": step.cond or "",
                "step_order": idx,
                "steplib": step.steplib,
                "comments": step.comments,
                "reads": reads,
                "writes": writes,
                "deletes": deletes,
                "instream_cards": instream_cards,
                "type": "step",
            },
            "classes": " ".join(step_classes),
        })

        # Sequential execution edge along the primary spine
        if prev_step_id:
            edge_id = f"flow_{prev_step_id}_to_{step_id}"
            edge_label = f"COND: {step.cond}" if step.cond else ""
            elements.append({
                "data": {
                    "id": edge_id,
                    "source": prev_step_id,
                    "target": step_id,
                    "label": edge_label,
                    "type": "step_flow",
                },
                "classes": "jcl-step-flow",
            })
        prev_step_id = step_id

        # 3. Create Dataset Nodes and Dataflow Edges for Pipeline Handoffs
        for dd in step.dd_statements:
            if not dd.dsn or dd.dsn.upper() == "NULLFILE" or dd.io_type == DatasetIOType.SCRATCH:
                continue

            clean_dsn = dd.dsn.upper().strip()
            if clean_dsn not in is_handoff_dsn:
                # Kept as inline metadata inside the step node
                continue

            dsn_node_id = f"dsn_{clean_dsn.replace('.', '_').replace('&', '_')}"

            # Create handoff dataset node once
            if clean_dsn not in rendered_dsn_nodes:
                rendered_dsn_nodes.add(clean_dsn)
                dsn_classes = ["jcl-dataset-node"]
                if clean_dsn.startswith("&&"):
                    dsn_classes.append("jcl-dsn-temp")
                elif dd.io_type == DatasetIOType.OUTPUT:
                    dsn_classes.append("jcl-dsn-output")
                elif dd.io_type == DatasetIOType.INPUT:
                    dsn_classes.append("jcl-dsn-input")

                elements.append({
                    "data": {
                        "id": dsn_node_id,
                        "label": clean_dsn,
                        "dsn": clean_dsn,
                        "disp": ", ".join(dd.disp) if dd.disp else "",
                        "type": "dataset",
                    },
                    "classes": " ".join(dsn_classes),
                })

            # Connect data flow edges
            if dd.io_type in (DatasetIOType.OUTPUT, DatasetIOType.INOUT):
                edge_id = f"write_{step_id}_{dsn_node_id}_{dd.dd_name}"
                elements.append({
                    "data": {
                        "id": edge_id,
                        "source": step_id,
                        "target": dsn_node_id,
                        "label": dd.dd_name,
                        "type": "data_write",
                    },
                    "classes": "jcl-data-edge-write",
                })
            elif dd.io_type == DatasetIOType.INPUT:
                edge_id = f"read_{dsn_node_id}_{step_id}_{dd.dd_name}"
                elements.append({
                    "data": {
                        "id": edge_id,
                        "source": dsn_node_id,
                        "target": step_id,
                        "label": dd.dd_name,
                        "type": "data_read",
                    },
                    "classes": "jcl-data-edge-read",
                })

    return elements


def render_jcl_graph_json(job: JclJobModel) -> str:
    """Returns serialized JSON Cytoscape elements for a JclJobModel."""
    elements = render_jcl_cytoscape_elements(job)
    return json.dumps(elements, indent=2)


def render_jcl_html(
    job: JclJobModel,
    manifest_program_ids: Optional[List[str]] = None,
    assets_rel_path: str = "assets",
) -> str:
    """
    Renders an interactive, standalone HTML documentation and visual graph for a JCL Job.
    """
    import jinja2
    from pathlib import Path

    elements = render_jcl_cytoscape_elements(job)
    elements_json = json.dumps(elements)
    job_json = json.dumps(job.to_dict())

    source_lines = (job.raw_source or "").splitlines()

    template_dir = Path(__file__).resolve().parent.parent / "templates"
    try:
        loader = jinja2.PackageLoader("cobolscope", "templates")
    except Exception:
        loader = jinja2.FileSystemLoader(str(template_dir))

    env = jinja2.Environment(
        loader=loader,
        autoescape=jinja2.select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )

    template = env.get_template("jcl_job.html.j2")
    return template.render(
        job=job,
        job_json=job_json,
        cytoscape_elements_json=elements_json,
        manifest_program_ids=manifest_program_ids or [],
        jcl_source_lines=source_lines,
        assets_rel_path=assets_rel_path,
    )

