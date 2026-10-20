"""
cobolscope.parser.jcl_runner
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Runner and cache orchestrator for JCL parsing.
Integrates with CacheManager for content-addressed SHA-256 caching.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from cobolscope.cache import CacheManager, compute_file_sha256
from cobolscope.models.jcl import JclJobModel
from .jcl_parser import parse_jcl_file


def parse_jcl(
    input_file: Union[str, Path],
    cache_manager: Optional[CacheManager] = None,
) -> JclJobModel:
    """
    Parses a JCL source file, optionally utilizing CacheManager to bypass re-parsing.

    Args:
        input_file: Path to JCL file (.jcl, .job, .cntl).
        cache_manager: Optional CacheManager instance.

    Returns:
        Canonical JclJobModel instance.
    """
    p = Path(input_file).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"JCL file not found: {p}")

    if cache_manager and cache_manager.enabled:
        content_sha = compute_file_sha256(p)
        jcl_cache_dir = cache_manager.cache_dir / "jcl"
        cas_file = jcl_cache_dir / f"{content_sha}.json"

        if cas_file.is_file() and cas_file.stat().st_size > 0:
            try:
                data = json.loads(cas_file.read_text(encoding="utf-8"))
                return JclJobModel.from_dict(data)
            except Exception:
                pass

        # Parse freshly
        model = parse_jcl_file(p)
        try:
            jcl_cache_dir.mkdir(parents=True, exist_ok=True)
            cas_file.write_text(json.dumps(model.to_dict(), indent=2), encoding="utf-8")
        except Exception:
            pass
        return model

    return parse_jcl_file(p)


def parse_jcl_batch(
    jcl_files: List[Union[str, Path]],
    cache_manager: Optional[CacheManager] = None,
) -> Dict[str, JclJobModel]:
    """
    Parses multiple JCL files and returns a dictionary mapping absolute file path strings
    to JclJobModel instances.
    """
    results: Dict[str, JclJobModel] = {}
    for f in jcl_files:
        p = Path(f).resolve()
        results[str(p)] = parse_jcl(p, cache_manager=cache_manager)
    return results
