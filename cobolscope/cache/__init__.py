"""
cobolscope.cache
~~~~~~~~~~~~~~~~

Content-addressed file hashing and artifact caching system for CobolScope.
"""

from .manager import (
    IR_SCHEMA_VERSION,
    CacheManager,
    compute_config_hash,
    compute_file_sha256,
    compute_string_sha256,
    resolve_copybook,
    scan_copybook_references,
)
from .models import CacheIndex, CopybookRef, FileCacheRecord

__all__ = [
    "IR_SCHEMA_VERSION",
    "CacheIndex",
    "CacheManager",
    "CopybookRef",
    "FileCacheRecord",
    "compute_config_hash",
    "compute_file_sha256",
    "compute_string_sha256",
    "resolve_copybook",
    "scan_copybook_references",
]
