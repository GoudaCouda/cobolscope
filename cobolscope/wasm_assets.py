"""
cobolscope.wasm_assets
~~~~~~~~~~~~~~~~~~~~

Opt-in resolution, prompted download, and staging of prebuilt ``cobol-rs``
WASM artifacts (``cobol_rs.js`` and ``cobol_rs_bg.wasm``) for ``--enable-wasm``
and ``--demo`` portal builds.
"""

from __future__ import annotations

import io
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, Optional, Tuple

from cobolscope.assets import get_assets_dir

DEFAULT_WASM_RELEASE_URL = (
    "https://github.com/GoudaCouda/cobolscope/releases/latest/download/cobol-rs-wasm.tar.gz"
)
WASM_JS_NAME = "cobol_rs.js"
WASM_BIN_NAME = "cobol_rs_bg.wasm"


def _default_cache_dir() -> Path:
    return Path.home() / ".cache" / "cobolscope" / "wasm"


def _pair_if_complete(directory: Path) -> Optional[Tuple[Path, Path]]:
    js_path = directory / WASM_JS_NAME
    wasm_path = directory / WASM_BIN_NAME
    if js_path.is_file() and wasm_path.is_file():
        return js_path, wasm_path
    return None


def _is_safe_tar_member(member_name: str) -> bool:
    if not member_name or member_name.startswith(("/", "\\")):
        return False
    posix_parts = PurePosixPath(member_name).parts
    if any(part in ("..", "") for part in posix_parts):
        return False
    win_parts = Path(member_name).parts
    if any(part == ".." for part in win_parts) or Path(member_name).is_absolute():
        return False
    return True


def _download_and_extract_wasm(url: str, dest_dir: Path) -> Tuple[Path, Path]:
    with urllib.request.urlopen(url) as resp:
        archive_bytes = resp.read()

    dest_dir.mkdir(parents=True, exist_ok=True)
    wanted = {WASM_JS_NAME, WASM_BIN_NAME}

    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            if not _is_safe_tar_member(member.name):
                raise RuntimeError(f"Unsafe tar entry in WASM bundle: {member.name!r}")
            basename = PurePosixPath(member.name).name
            if basename not in wanted:
                continue
            extracted = tf.extractfile(member)
            if extracted is None:
                continue
            with extracted:
                (dest_dir / basename).write_bytes(extracted.read())

    pair = _pair_if_complete(dest_dir)
    if pair is None:
        raise RuntimeError(
            f"Downloaded WASM archive from {url} did not contain {WASM_JS_NAME} and {WASM_BIN_NAME}."
        )
    return pair


def resolve_wasm_assets(
    wasm_dir: Optional[Path] = None,
    *,
    yes: bool = False,
    cache_dir: Optional[Path] = None,
    release_url: Optional[str] = None,
    confirm_fn: Optional[Callable[[str], bool]] = None,
) -> Tuple[Path, Path]:
    """
    Locate ``cobol_rs.js`` and ``cobol_rs_bg.wasm`` or download them on confirmation.

    Lookup order:
      1. Explicit ``wasm_dir`` (if provided)
      2. Packaged/local ``get_assets_dir() / "wasm"``
      3. User cache ``cache_dir`` (defaults to ``~/.cache/cobolscope/wasm/``)
    """
    resolved_cache_dir = Path(cache_dir) if cache_dir is not None else _default_cache_dir()
    candidates: list[Path] = []
    if wasm_dir is not None:
        candidates.append(Path(wasm_dir))
    candidates.append(get_assets_dir() / "wasm")
    candidates.append(resolved_cache_dir)

    for candidate in candidates:
        pair = _pair_if_complete(candidate)
        if pair is not None:
            return pair

    if not yes:
        prompt = "Download cobol-rs WASM bundle (~2 MB) from GitHub Releases? [y/N] "
        if confirm_fn is not None:
            if not confirm_fn(prompt):
                raise RuntimeError("WASM asset download aborted by user.")
        elif sys.stdin.isatty():
            answer = input(prompt).strip().lower()
            if answer not in ("y", "yes"):
                raise RuntimeError("WASM asset download declined by user.")
        else:
            raise RuntimeError("WASM assets missing; pass --yes to download or --wasm-dir <DIR>")

    url = release_url or DEFAULT_WASM_RELEASE_URL
    return _download_and_extract_wasm(url, resolved_cache_dir)


def stage_wasm_assets(dest_assets_dir: Path, **resolve_kwargs: object) -> Dict[str, Path]:
    """
    Resolve and copy ``cobol_rs.js`` and ``cobol_rs_bg.wasm`` into ``dest_assets_dir / "wasm"``.
    """
    js_src, wasm_src = resolve_wasm_assets(**resolve_kwargs)  # type: ignore[arg-type]
    wasm_dest_dir = Path(dest_assets_dir) / "wasm"
    wasm_dest_dir.mkdir(parents=True, exist_ok=True)

    js_dest = wasm_dest_dir / WASM_JS_NAME
    wasm_dest = wasm_dest_dir / WASM_BIN_NAME
    shutil.copy2(js_src, js_dest)
    shutil.copy2(wasm_src, wasm_dest)
    return {
        WASM_JS_NAME: js_dest,
        WASM_BIN_NAME: wasm_dest,
    }
