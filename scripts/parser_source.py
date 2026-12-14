"""Resolve the parser revision used to build native and WASM artifacts."""

from __future__ import annotations

import os
import re
import shutil
import stat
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


def remove_checkout(path: Path) -> None:
    """Remove an owned checkout, including Git's read-only objects on Windows."""
    def remove_readonly(function, filename, error):
        if os.name != "nt" or not isinstance(error[1], PermissionError):
            raise error[1]
        os.chmod(filename, stat.S_IWRITE)
        function(filename)

    shutil.rmtree(path, onerror=remove_readonly)


def git_environment() -> dict[str, str]:
    """Keep transport settings while detaching Git commands from inherited repository state."""
    # Use this Git version's list of repository-local variables while retaining
    # transport and credential settings from the caller.
    local_vars = subprocess.check_output(
        ["git", "rev-parse", "--local-env-vars"], text=True
    ).split()
    env = os.environ.copy()
    for name in (*local_vars, "GIT_NAMESPACE", "GIT_QUARANTINE_PATH", "GIT_ATTR_SOURCE"):
        env.pop(name, None)
    return env


def _git(path: Path, *args: str, env: dict[str, str]) -> str:
    command = ["git", "-C", str(path), *args]
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    if result.returncode:
        raise RuntimeError(f"git {args[0]} failed in {path}: {result.stderr.strip()}")
    return result.stdout.strip()


def matches_pinned_file(source: Source, path: Path) -> bool:
    """Check that a regular checkout file has the exact bytes in the pinned tree."""
    if source.dirty or source.override or not path.is_file() or path.resolve() != path:
        return False
    relative = path.relative_to(source.path).as_posix()
    env = git_environment()
    entry = _git(source.path, "ls-tree", source.sha, "--", relative, env=env)
    match = re.fullmatch(r"100(?:644|755) blob ([0-9a-f]{40})\t" + re.escape(relative), entry)
    if match is None:
        return False
    return _git(source.path, "hash-object", "--no-filters", "--", relative, env=env) == match[1]


def _inspect(path: Path, *, override: bool, env: dict[str, str]) -> Source:
    sha = _git(path, "rev-parse", "HEAD", env=env)
    dirty = bool(_git(path, "status", "--porcelain", "--untracked-files=all", env=env))
    if not (path / "Cargo.lock").is_file():
        raise RuntimeError(f"Parser source is missing Cargo.lock: {path}")
    return Source(path=path, sha=sha, dirty=dirty, override=override)


def parse_pin(contents: bytes, path: Path | str) -> str:
    """Validate pin bytes from either a file or an archive member."""
    match = re.fullmatch(rb"([0-9a-f]{40})(?:\r?\n)?", contents)
    if match is None:
        raise ValueError(f"Parser pin must contain one lowercase 40-hex SHA: {path}")
    return match[1].decode("ascii")


def read_pin(path: Path) -> str:
    return parse_pin(path.read_bytes(), path)


def resolve(pin: Path, work: Path, source: Path | None, strict: bool) -> Source:
    """Check out the pin or inspect an explicitly selected development checkout.

    A bare repository at work/offline.git supplies Git objects for offline use.
    A fresh detached checkout is created and verified for each pinned build.
    """
    if source is not None and strict:
        raise ValueError("Parser source override is forbidden in strict mode")

    sha = read_pin(pin)
    env = git_environment()
    if source is not None:
        return _inspect(source.resolve(), override=True, env=env)

    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    mirror = work / "offline.git"
    remote = str(mirror) if mirror.exists() or mirror.is_symlink() else REPO_URL
    checkout = Path(tempfile.mkdtemp(prefix="cobol-rs-", dir=work))
    try:
        _git(checkout, "init", "--template=", env=env)
        _git(checkout, "config", "--local", "core.autocrlf", "false", env=env)
        _git(checkout, "fetch", "--depth=1", "--no-tags", "--", remote, sha, env=env)
        _git(checkout, "checkout", "--detach", sha, env=env)
        resolved = _inspect(checkout, override=False, env=env)
        if resolved.sha != sha or resolved.dirty:
            raise RuntimeError(f"Expected a clean parser checkout at {sha}: {checkout}")
    except Exception:
        remove_checkout(checkout)
        raise
    return resolved
