"""Resolve the parser revision used to build native and WASM artifacts."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO_URL = "https://github.com/GoudaCouda/cobol-rs.git"


@dataclass(frozen=True)
class Source:
    path: Path
    sha: str
    dirty: bool
    override: bool


def _git(path: Path, *args: str) -> str:
    command = ["git", "-C", str(path), *args]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"git {args[0]} failed in {path}: {result.stderr.strip()}")
    return result.stdout.strip()


def _inspect(path: Path, *, override: bool) -> Source:
    sha = _git(path, "rev-parse", "HEAD")
    dirty = bool(_git(path, "status", "--porcelain", "--untracked-files=all"))
    if not (path / "Cargo.lock").is_file():
        raise RuntimeError(f"Parser source is missing Cargo.lock: {path}")
    return Source(path=path, sha=sha, dirty=dirty, override=override)


def resolve(pin: Path, work: Path, source: Path | None, strict: bool) -> Source:
    """Check out the pin or inspect an explicitly selected development checkout.

    A bare repository at work/offline.git supplies Git objects for offline use.
    A fresh detached checkout is created and verified for each pinned build.
    """
    if source is not None and strict:
        raise ValueError("Parser source override is forbidden in strict mode")

    match = re.fullmatch(rb"([0-9a-f]{40})(?:\r?\n)?", pin.read_bytes())
    if match is None:
        raise ValueError(f"Parser pin must contain one lowercase 40-hex SHA: {pin}")
    sha = match[1].decode("ascii")
    if source is not None:
        return _inspect(source.resolve(), override=True)

    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    mirror = work / "offline.git"
    remote = str(mirror) if mirror.exists() or mirror.is_symlink() else REPO_URL
    checkout = Path(tempfile.mkdtemp(prefix="cobol-rs-", dir=work))
    try:
        _git(checkout, "init", "--template=")
        _git(checkout, "fetch", "--depth=1", "--no-tags", "--", remote, sha)
        _git(checkout, "checkout", "--detach", sha)
        resolved = _inspect(checkout, override=False)
        if resolved.sha != sha or resolved.dirty:
            raise RuntimeError(f"Expected a clean parser checkout at {sha}: {checkout}")
    except Exception:
        shutil.rmtree(checkout, ignore_errors=True)
        raise
    return resolved
