"""
Portal generator module for creating standalone HTML documentation portals.
"""

import json
from pathlib import Path
from typing import Any, Dict, Optional, Union
import jinja2


def get_portal_jinja_env() -> jinja2.Environment:
    """Returns a configured Jinja2 environment for portal rendering."""
    template_dir = Path(__file__).resolve().parent / "templates"
    try:
        loader = jinja2.PackageLoader("cobolscope", "templates")
    except Exception:
        loader = jinja2.FileSystemLoader(str(template_dir))

    return jinja2.Environment(
        loader=loader,
        autoescape=jinja2.select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def generate_portal(
    manifest_or_path: Union[Dict[str, Any], str, Path],
    output_path: Optional[Union[str, Path]] = None,
    title: Optional[str] = None,
) -> str:
    """
    Generate an interactive, standalone HTML documentation portal (index.html).

    Args:
        manifest_or_path: Manifest dictionary, or path to manifest.json or directory containing manifest.json.
        output_path: Optional destination file path to write index.html.
        title: Optional custom portal title.

    Returns:
        Rendered HTML portal string.
    """
    if isinstance(manifest_or_path, dict):
        manifest = manifest_or_path
    else:
        p = Path(manifest_or_path).resolve()
        if p.is_dir():
            mf = p / "manifest.json"
            if not mf.exists():
                raise FileNotFoundError(f"Manifest not found in directory: {p}")
            manifest = json.loads(mf.read_text(encoding="utf-8"))
            if not output_path:
                output_path = p / "index.html"
        else:
            if not p.exists():
                raise FileNotFoundError(f"Manifest file not found: {p}")
            manifest = json.loads(p.read_text(encoding="utf-8"))
            if not output_path:
                output_path = p.parent / "index.html"

    if not title:
        src_dir = manifest.get("batch_summary", {}).get("source_directory")
        title = Path(src_dir).name if src_dir else "COBOL Documentation Portal"

    portal_manifest = manifest
    batch_summary = manifest.get("batch_summary") or {}
    if batch_summary.get("portfolio_graph_js") and isinstance(manifest.get("portfolio"), dict):
        # portfolio_graph.js already embeds full lineage, call_bindings, utility_bridges, and datastore_lineage
        portal_manifest = dict(manifest)
        portal_manifest["portfolio"] = {
            "summary": manifest["portfolio"].get("summary", {}),
        }

    from cobolscope.assets import get_portal_css, get_portal_js

    has_external_assets = False
    if output_path:
        out_dir = Path(output_path).resolve().parent
        has_external_assets = (out_dir / "assets" / "portal.bundle.js").is_file()

    env = get_portal_jinja_env()
    template = env.get_template("portal.html.j2")
    content = template.render(
        manifest=portal_manifest,
        title=title,
        inline_portal_assets=not has_external_assets,
        portal_css="" if has_external_assets else get_portal_css(),
        portal_js="" if has_external_assets else get_portal_js().replace("</", "<\\/"),
    )

    if output_path:
        out = Path(output_path).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")

    return content
