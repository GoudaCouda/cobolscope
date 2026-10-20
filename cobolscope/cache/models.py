"""
cobolscope.cache.models
~~~~~~~~~~~~~~~~~~~~~~~

Data models and schemas for content-addressed cache manifests and file records.
"""

from __future__ import annotations
from typing import Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class CopybookRef(BaseModel):
    """Tracks a copybook dependency referenced by a COBOL program."""
    model_config = ConfigDict(populate_by_name=True)

    name: str
    resolved_path: Optional[str] = None
    sha256: Optional[str] = None
    mtime: Optional[float] = None
    size: Optional[int] = None


class FileCacheRecord(BaseModel):
    """Metadata and cache fingerprint for a single parsed COBOL program."""
    model_config = ConfigDict(populate_by_name=True)

    source_path: str
    content_sha256: str
    mtime: float
    size: int
    config_hash: str
    copybooks: List[CopybookRef] = Field(default_factory=list)
    composite_key: str
    ir_rel_path: str
    created_at: float


class CacheIndex(BaseModel):
    """Manifest index tracking cached files and their composite keys."""
    model_config = ConfigDict(populate_by_name=True)

    version: int = 1
    records: Dict[str, FileCacheRecord] = Field(default_factory=dict)
