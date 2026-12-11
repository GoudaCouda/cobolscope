"""
cobolscope.cache.manager
~~~~~~~~~~~~~~~~~~~~~~~~

High-performance content-addressed cache engine for ProLeap IR extraction
and downstream compilation artifacts.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from .models import CacheIndex, CopybookRef, FileCacheRecord

logger = logging.getLogger(__name__)

# Increment whenever Canonical IR fields change so stale CAS entries re-parse automatically.
IR_SCHEMA_VERSION = 3

# Regex for extracting COBOL COPY and SQL INCLUDE directives
_RE_COPY = re.compile(
    r"""(?:^|[\s.;])(?:COPY|EXEC\s+SQL\s+INCLUDE)\s+['"]?([A-Za-z0-9_\-#@$.]+)['"]?""",
    re.IGNORECASE | re.MULTILINE,
)


def compute_file_sha256(path: Union[str, Path], chunk_size: int = 65536) -> str:
    """Computes SHA-256 hexadecimal digest of a file in chunks."""
    p = Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"File not found for hashing: {p}")
    hasher = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_string_sha256(content: str) -> str:
    """Computes SHA-256 hexadecimal digest of a UTF-8 string."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def scan_copybook_references(source_text: str) -> List[str]:
    """
    Performs a fast regex pre-scan to identify all referenced copybook names.
    Handles COPY <book> and EXEC SQL INCLUDE <book>.
    """
    seen: Set[str] = set()
    results: List[str] = []
    for match in _RE_COPY.finditer(source_text):
        raw_name = match.group(1).strip()
        # Clean potential trailing delimiters or quotes
        name = raw_name.rstrip(".").strip("'\"").upper()
        if name and name not in seen:
            seen.add(name)
            results.append(name)
    return results


def resolve_copybook(
    name: str,
    search_dirs: Sequence[Union[str, Path]],
    extensions: Optional[Sequence[str]] = None,
) -> Optional[Path]:
    """
    Resolves a logical copybook name against search directories and extensions.
    """
    exts = list(extensions) if extensions else ["cpy", "cbl", "cob", "copy", "inc", "txt", ""]
    clean_exts = [e.lstrip(".").lower() for e in exts]

    for d in search_dirs:
        dir_path = Path(d).resolve()
        if not dir_path.is_dir():
            continue

        # Try exact name first
        candidate = dir_path / name
        if candidate.is_file():
            return candidate

        # Try case variants and extensions
        stem = Path(name).stem
        name_variants = [name, name.lower(), name.upper(), stem, stem.lower(), stem.upper()]
        for n in name_variants:
            for ext in clean_exts:
                target_filename = f"{n}.{ext}" if ext else n
                candidate = dir_path / target_filename
                if candidate.is_file():
                    return candidate

    return None


def compute_config_hash(config_dict: Dict[str, Any]) -> str:
    """Computes a deterministic hash of parser configuration flags and Canonical IR schema version."""
    normalized: Dict[str, Any] = {
        "ir_schema_version": config_dict.get("ir_schema_version", IR_SCHEMA_VERSION),
    }
    for k, v in sorted(config_dict.items()):
        if k == "ir_schema_version":
            continue
        if isinstance(v, (list, tuple)):
            normalized[k] = [str(item) for item in v]
        elif isinstance(v, Path):
            normalized[k] = str(v.resolve())
        else:
            normalized[k] = v
    serialized = json.dumps(normalized, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class CacheManager:
    """
    Two-tier content-addressed caching system for COBOL AST parsing and artifacts.
    Tier 1: Fast metadata checks (mtime + size).
    Tier 2: SHA-256 content and dependency verification.
    """

    def __init__(
        self,
        cache_dir: Optional[Union[str, Path]] = None,
        enabled: bool = True,
    ):
        self.enabled = enabled
        self.cache_dir = Path(cache_dir).resolve() if cache_dir else Path(".cache").resolve()
        self.ir_cache_dir = self.cache_dir / "ir"
        self.index_file = self.cache_dir / "cache_index.json"
        self.index = CacheIndex()

        if self.enabled:
            self._init_storage()

    def _init_storage(self) -> None:
        """Initializes directory structure and loads manifest index."""
        try:
            self.ir_cache_dir.mkdir(parents=True, exist_ok=True)
            if self.index_file.exists():
                try:
                    data = json.loads(self.index_file.read_text(encoding="utf-8"))
                    self.index = CacheIndex.model_validate(data)
                except Exception as e:
                    logger.warning(f"Corrupt cache index at {self.index_file}, reinitializing: {e}")
                    self.index = CacheIndex()
        except Exception as e:
            logger.warning(f"Could not initialize cache directory {self.cache_dir}: {e}. Disabling cache.")
            self.enabled = False

    def save_index(self) -> None:
        """Persists the cache index manifest to disk."""
        if not self.enabled:
            return
        try:
            self.index_file.parent.mkdir(parents=True, exist_ok=True)
            temp_file = self.index_file.with_suffix(".tmp")
            temp_file.write_text(self.index.model_dump_json(indent=2), encoding="utf-8")
            temp_file.replace(self.index_file)
        except Exception as e:
            logger.warning(f"Failed to persist cache index: {e}")

    def clear_cache(self) -> None:
        """Purges all cached data and indexes."""
        if self.cache_dir.exists():
            try:
                shutil.rmtree(self.cache_dir, ignore_errors=True)
            except Exception as e:
                logger.warning(f"Error purging cache dir {self.cache_dir}: {e}")
        self.index = CacheIndex()
        if self.enabled:
            self._init_storage()

    def get_file_composite_key(
        self,
        source_path: Union[str, Path],
        config: Dict[str, Any],
    ) -> Tuple[str, str, List[CopybookRef]]:
        """
        Calculates content SHA, copybook references, and composite cache key for a file.
        Returns (content_sha256, composite_key, copybook_refs).
        """
        p = Path(source_path).resolve()
        content_sha = compute_file_sha256(p)
        config_hash = compute_config_hash(config)

        # Pre-scan for copybooks
        try:
            source_text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            source_text = ""

        copybook_names = scan_copybook_references(source_text)
        search_dirs = config.get("copybook_dirs") or []
        exts = config.get("copybook_exts")

        copybook_refs: List[CopybookRef] = []
        copybook_shas: List[str] = []

        for name in copybook_names:
            resolved = resolve_copybook(name, search_dirs, exts)
            ref = CopybookRef(name=name)
            if resolved and resolved.is_file():
                st = resolved.stat()
                c_sha = compute_file_sha256(resolved)
                ref.resolved_path = str(resolved)
                ref.sha256 = c_sha
                ref.mtime = st.st_mtime
                ref.size = st.st_size
                copybook_shas.append(f"{name}:{c_sha}")
            else:
                copybook_shas.append(f"{name}:missing")
            copybook_refs.append(ref)

        # Composite key covers source content + resolved copybooks + parser configuration
        composite_payload = f"{content_sha}|{';'.join(sorted(copybook_shas))}|{config_hash}"
        composite_key = compute_string_sha256(composite_payload)
        return content_sha, composite_key, copybook_refs

    def get_cached_ir(
        self,
        source_path: Union[str, Path],
        config: Dict[str, Any],
    ) -> Optional[Path]:
        """
        Checks if a valid cached IR exists for the given file and configuration.
        Returns Path to the cached JSON file if hit, or None if miss.
        """
        if not self.enabled:
            return None

        p = Path(source_path).resolve()
        if not p.is_file():
            return None

        p_str = str(p)
        record = self.index.records.get(p_str)
        config_hash = compute_config_hash(config)

        # Tier 1: Fast metadata check
        if record and record.config_hash == config_hash:
            try:
                curr_st = p.stat()
                if record.mtime == curr_st.st_mtime and record.size == curr_st.st_size:
                    # Verify copybook mtimes and sizes
                    copybooks_unchanged = True
                    for c_ref in record.copybooks:
                        if c_ref.resolved_path:
                            cp_path = Path(c_ref.resolved_path)
                            if not cp_path.is_file():
                                copybooks_unchanged = False
                                break
                            c_st = cp_path.stat()
                            if c_ref.mtime != c_st.st_mtime or c_ref.size != c_st.st_size:
                                copybooks_unchanged = False
                                break

                    if copybooks_unchanged:
                        cas_file = self.ir_cache_dir / f"{record.composite_key}.json"
                        if cas_file.is_file() and cas_file.stat().st_size > 0:
                            return cas_file
            except OSError:
                pass

        # Tier 2: Content Hash verification
        try:
            content_sha, composite_key, copybook_refs = self.get_file_composite_key(p, config)
            cas_file = self.ir_cache_dir / f"{composite_key}.json"
            if cas_file.is_file() and cas_file.stat().st_size > 0:
                # Update index record for fast Tier-1 subsequent checks
                curr_st = p.stat()
                self.index.records[p_str] = FileCacheRecord(
                    source_path=p_str,
                    content_sha256=content_sha,
                    mtime=curr_st.st_mtime,
                    size=curr_st.st_size,
                    config_hash=config_hash,
                    copybooks=copybook_refs,
                    composite_key=composite_key,
                    ir_rel_path=f"ir/{composite_key}.json",
                    created_at=time.time(),
                )
                self.save_index()
                return cas_file
        except Exception as e:
            logger.debug(f"Cache check error for {p}: {e}")

        return None

    def store_cached_ir(
        self,
        source_path: Union[str, Path],
        ir_json_path: Union[str, Path],
        config: Dict[str, Any],
    ) -> Optional[Path]:
        """
        Stores a generated IR JSON file into Content-Addressable Storage (CAS)
        and registers it in the cache index.
        """
        if not self.enabled:
            return None

        p = Path(source_path).resolve()
        json_p = Path(ir_json_path).resolve()

        if not p.is_file() or not json_p.is_file():
            return None

        try:
            content_sha, composite_key, copybook_refs = self.get_file_composite_key(p, config)
            config_hash = compute_config_hash(config)
            cas_file = self.ir_cache_dir / f"{composite_key}.json"

            # Copy or write IR JSON into CAS store
            shutil.copyfile(json_p, cas_file)

            curr_st = p.stat()
            self.index.records[str(p)] = FileCacheRecord(
                source_path=str(p),
                content_sha256=content_sha,
                mtime=curr_st.st_mtime,
                size=curr_st.st_size,
                config_hash=config_hash,
                copybooks=copybook_refs,
                composite_key=composite_key,
                ir_rel_path=f"ir/{composite_key}.json",
                created_at=time.time(),
            )
            self.save_index()
            return cas_file
        except Exception as e:
            logger.warning(f"Failed to store IR cache for {source_path}: {e}")
            return None

    def filter_dirty_files(
        self,
        cobol_files: Sequence[Union[str, Path]],
        out_ir_dir: Union[str, Path],
        config: Dict[str, Any],
    ) -> Tuple[List[Path], Dict[str, Path]]:
        """
        Splits a list of COBOL files into:
        1. dirty_files: Files that must be parsed by ProLeap.
        2. cached_results: Map of source_path_str -> destination IR Path satisfied from cache.
        """
        out_ir = Path(out_ir_dir).resolve()
        out_ir.mkdir(parents=True, exist_ok=True)

        dirty_files: List[Path] = []
        cached_results: Dict[str, Path] = {}

        for f in cobol_files:
            file_path = Path(f).resolve()
            src_key = str(file_path)

            if not self.enabled:
                dirty_files.append(file_path)
                continue

            cached_cas = self.get_cached_ir(file_path, config)
            dest_json = out_ir / f"{file_path.stem}.json"

            if cached_cas and cached_cas.is_file():
                try:
                    # If destination doesn't exist or is older, copy from CAS
                    if not dest_json.exists() or dest_json.stat().st_size != cached_cas.stat().st_size:
                        shutil.copyfile(cached_cas, dest_json)
                    cached_results[src_key] = dest_json
                except Exception as e:
                    logger.debug(f"Failed to link cached IR for {file_path}: {e}")
                    dirty_files.append(file_path)
            else:
                dirty_files.append(file_path)

        return dirty_files, cached_results
