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
            eff_dir = getattr(dd, "effective_direction", dd.io_type)
            entry = {
                "step_name": step.name,
                "dd_name": dd.dd_name,
                "io_type": eff_dir.value if hasattr(eff_dir, "value") else str(eff_dir),
                "disp": dd.disp,
            }

            if eff_dir in (DatasetIOType.OUTPUT, DatasetIOType.INOUT):
                producers_by_dsn.setdefault(clean_dsn, []).append(entry)
            elif eff_dir == DatasetIOType.INPUT:
                consumers_by_dsn.setdefault(clean_dsn, []).append(entry)

    # Dataset classification:
    # 1. Inter-step handoffs: Produced by >=1 step and consumed by >=1 step, or temporary (&&) with consumer
    # 2. Terminal outputs: Produced by a step with 0 consumers in this job
    # 3. External inputs: Consumed by a step without being produced in this job
    is_handoff_dsn: set[str] = set()
    is_terminal_dsn: set[str] = set()
    is_external_dsn: set[str] = set()

    for dsn, prods in producers_by_dsn.items():
        cons = consumers_by_dsn.get(dsn, [])
        if cons:
            is_handoff_dsn.add(dsn)
        else:
            is_terminal_dsn.add(dsn)

    for dsn in consumers_by_dsn:
        if dsn not in producers_by_dsn:
            is_external_dsn.add(dsn)

    if only_handoff_datasets:
        active_dsns = is_handoff_dsn
    else:
        active_dsns = set(producers_by_dsn.keys()) | set(consumers_by_dsn.keys())

    # 2. Job Root Container (Preserved for metadata and backwards compatibility)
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

        # Build clean, high-clarity step card label
        # Step Name & Program are prioritized as the primary visual anchors
        label_lines = [step.name]
        if step.actual_program:
            label_lines.append(f"{step.step_type}: {step.target} \u2192 {step.actual_program}")
        else:
            label_lines.append(f"{step.step_type}: {step.target}")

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
                # Note: No compound 'parent' property to keep coordinate space flat
                # and prevent cross-boundary layout distortions in Dagre/ELK.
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
                    "cond": step.cond or "",
                    "type": "step_flow",
                    "is_step_flow": True,
                },
                "classes": "jcl-step-flow",
            })
        prev_step_id = step_id

        # 3. Create Dataset Nodes and Dataflow Edges for Pipeline Handoffs
        for dd in step.dd_statements:
            if not dd.dsn or dd.dsn.upper() == "NULLFILE" or dd.io_type == DatasetIOType.SCRATCH:
                continue

            clean_dsn = dd.dsn.upper().strip()
            if clean_dsn not in active_dsns:
                # Kept as inline metadata inside the step node
                continue

            dsn_node_id = f"dsn_{clean_dsn.replace('.', '_').replace('&', '_')}"

            # Create dataset node once
            if clean_dsn not in rendered_dsn_nodes:
                rendered_dsn_nodes.add(clean_dsn)
                dsn_classes = ["jcl-dataset-node"]
                is_temp_dsn = clean_dsn.startswith("&&") or getattr(dd, "is_temporary", False)
                if is_temp_dsn:
                    dsn_classes.append("jcl-dsn-temp")
                elif clean_dsn in is_handoff_dsn:
                    dsn_classes.append("jcl-dsn-handoff")
                elif clean_dsn in is_terminal_dsn:
                    dsn_classes.append("jcl-dsn-terminal")
                elif clean_dsn in is_external_dsn:
                    dsn_classes.append("jcl-dsn-external")

                # Format clean multi-line label if DSN is very long to prevent wide blowout
                dsn_label = clean_dsn
                if len(clean_dsn) > 28 and "." in clean_dsn:
                    parts = clean_dsn.split(".")
                    mid = len(parts) // 2
                    dsn_label = ".".join(parts[:mid]) + ".\n" + ".".join(parts[mid:])

                elements.append({
                    "data": {
                        "id": dsn_node_id,
                        "label": dsn_label,
                        "full_dsn": clean_dsn,
                        "dsn": clean_dsn,
                        "disp": ", ".join(dd.disp) if dd.disp else "",
                        "is_handoff": clean_dsn in is_handoff_dsn,
                        "is_terminal": clean_dsn in is_terminal_dsn,
                        "is_external": clean_dsn in is_external_dsn,
                        "is_temp": is_temp_dsn,
                        "producer_count": len(producers_by_dsn.get(clean_dsn, [])),
                        "consumer_count": len(consumers_by_dsn.get(clean_dsn, [])),
                        "type": "dataset",
                    },
                    "classes": " ".join(dsn_classes),
                })

            eff_dir = getattr(dd, "effective_direction", dd.io_type)
            is_temp_edge = clean_dsn.startswith("&&") or getattr(dd, "is_temporary", False)

            # Connect data flow edges
            if eff_dir in (DatasetIOType.OUTPUT, DatasetIOType.INOUT):
                edge_id = f"write_{step_id}_{dsn_node_id}_{dd.dd_name}"
                edge_classes = ["jcl-data-edge-write"]
                if is_temp_edge:
                    edge_classes.append("jcl-data-edge-temp")
                elements.append({
                    "data": {
                        "id": edge_id,
                        "source": step_id,
                        "target": dsn_node_id,
                        "label": "",  # Kept clean to avoid badge clutter; available via hover
                        "dd_name": dd.dd_name,
                        "type": "data_write",
                        "is_data_flow": True,
                        "is_temp": is_temp_edge,
                    },
                    "classes": " ".join(edge_classes),
                })
            elif eff_dir == DatasetIOType.INPUT:
                edge_id = f"read_{dsn_node_id}_{step_id}_{dd.dd_name}"
                edge_classes = ["jcl-data-edge-read"]
                if is_temp_edge:
                    edge_classes.append("jcl-data-edge-temp")
                elements.append({
                    "data": {
                        "id": edge_id,
                        "source": dsn_node_id,
                        "target": step_id,
                        "label": "",  # Kept clean to avoid badge clutter; available via hover
                        "dd_name": dd.dd_name,
                        "type": "data_read",
                        "is_data_flow": True,
                        "is_temp": is_temp_edge,
                    },
                    "classes": " ".join(edge_classes),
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

    from .renderers import get_jinja_environment
    env = get_jinja_environment()

    template = env.get_template("jcl_job.html.j2")
    return template.render(
        job=job,
        job_json=job_json,
        cytoscape_elements_json=elements_json,
        manifest_program_ids=manifest_program_ids or [],
        jcl_source_lines=source_lines,
        assets_rel_path=assets_rel_path,
    )

