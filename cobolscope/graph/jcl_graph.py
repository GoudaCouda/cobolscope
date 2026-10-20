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


def render_jcl_cytoscape_elements(job: JclJobModel) -> List[Dict[str, Any]]:
    """
    Transforms a JclJobModel into Cytoscape.js compatible graph elements
    (nodes and edges) with step flow and dataset bindings.
    """
    elements: List[Dict[str, Any]] = []

    # 1. Job Root Parent Node (optional compound container)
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
    seen_datasets: set[str] = set()

    for idx, step in enumerate(job.steps, 1):
        step_id = f"step_{job.job_name}_{step.name}"
        if step.actual_program:
            step_label = f"{step.name}\n({step.step_type}={step.target} -> {step.actual_program})"
        else:
            step_label = f"{step.name}\n({step.step_type}={step.target})"
        if step.cond:
            step_label += f"\n[COND={step.cond}]"

        step_classes = ["jcl-step-node"]
        if step.step_type == "PGM":
            step_classes.append("jcl-step-pgm")
        else:
            step_classes.append("jcl-step-proc")

        elements.append({
            "data": {
                "id": step_id,
                "label": step_label,
                "parent": job_node_id,
                "step_name": step.name,
                "step_type": step.step_type,
                "target": step.target,
                "actual_program": step.actual_program or "",
                "db2_plan": step.db2_plan or "",
                "parm": step.parm or "",
                "cond": step.cond or "",
                "step_order": idx,
                "type": "step",
            },
            "classes": " ".join(step_classes),
        })

        # Sequential execution edge between steps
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

        # DD Dataset nodes and dataflow edges
        for dd in step.dd_statements:
            if not dd.dsn or dd.dsn.upper() == "NULLFILE" or dd.io_type == DatasetIOType.SCRATCH:
                continue

            dsn_clean = dd.dsn.upper().strip()
            dsn_node_id = f"dsn_{dsn_clean.replace('.', '_').replace('&', '_')}"

            # Create dataset node if not seen yet
            if dsn_clean not in seen_datasets:
                seen_datasets.add(dsn_clean)
                dsn_classes = ["jcl-dataset-node"]
                if dsn_clean.startswith("&&"):
                    dsn_classes.append("jcl-dsn-temp")
                elif dd.io_type == DatasetIOType.OUTPUT:
                    dsn_classes.append("jcl-dsn-output")
                elif dd.io_type == DatasetIOType.INPUT:
                    dsn_classes.append("jcl-dsn-input")

                elements.append({
                    "data": {
                        "id": dsn_node_id,
                        "label": dsn_clean,
                        "dsn": dsn_clean,
                        "type": "dataset",
                    },
                    "classes": " ".join(dsn_classes),
                })

            # Data flow edge
            if dd.io_type in (DatasetIOType.OUTPUT, DatasetIOType.INOUT):
                edge_id = f"write_{step_id}_{dsn_node_id}_{dd.dd_name}"
                elements.append({
                    "data": {
                        "id": edge_id,
                        "source": step_id,
                        "target": dsn_node_id,
                        "label": f"DD: {dd.dd_name}",
                        "type": "data_write",
                    },
                    "classes": "jcl-data-edge-write",
                })
            else:
                edge_id = f"read_{dsn_node_id}_{step_id}_{dd.dd_name}"
                elements.append({
                    "data": {
                        "id": edge_id,
                        "source": dsn_node_id,
                        "target": step_id,
                        "label": f"DD: {dd.dd_name}",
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

