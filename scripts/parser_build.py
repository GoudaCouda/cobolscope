"""Prepare parser builds and serialize publication of their staged artifacts."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

if __package__:
    from .parser_source import Source, matches_pinned_file, remove_checkout, resolve
else:
    from parser_source import Source, matches_pinned_file, remove_checkout, resolve


def extract_wasm_bindgen_version(cargo_lock_text: str) -> str:
    """Return the exact wasm-bindgen version recorded in Cargo.lock."""
    for block in cargo_lock_text.split("[[package]]"):
        name = re.search(r'^\s*name\s*=\s*"([^"]+)"', block, re.MULTILINE)
        if name and name.group(1) == "wasm-bindgen":
            version = re.search(r'^\s*version\s*=\s*"([^"]+)"', block, re.MULTILINE)
            if version:
                return version.group(1)
    raise RuntimeError("Could not find 'wasm-bindgen' package version in Cargo.lock.")


def tool_version(command: list[str], cwd: Path | None = None) -> str:
    return subprocess.check_output(command, cwd=cwd, text=True).strip()


_CARGO_CODEGEN_OVERRIDES = {
    "CARGO_INCREMENTAL", "CARGO_BUILD_INCREMENTAL", "CARGO_BUILD_RUSTFLAGS", "CARGO_BUILD_TARGET",
    "CARGO_BUILD_BUILD_DIR", "CARGO_ENCODED_RUSTFLAGS", "RUSTFLAGS", "RUSTC_BOOTSTRAP",
}


def check_cargo_environment(directory: Path, *, pinned_source: Source | None = None) -> None:
    """Reject settings outside the pinned Cargo build inputs."""
    overrides = sorted(
        name for name, value in os.environ.items()
        if (
            name in _CARGO_CODEGEN_OVERRIDES
            or name.startswith("CARGO_PROFILE_")
            or (name.startswith("CARGO_TARGET_") and name != "CARGO_TARGET_DIR")
        )
        and (name, value) != ("CARGO_INCREMENTAL", "0")
    )
    if overrides:
        raise ValueError(f"Strict parser builds forbid Cargo overrides: {', '.join(overrides)}")

    directory = directory.resolve()
    cargo_home = os.environ.get("CARGO_HOME")
    home = directory / cargo_home if cargo_home is not None else Path.home() / ".cargo"
    config_dirs = (home, *(parent / ".cargo" for parent in (directory, *directory.parents)))
    for config_dir in config_dirs:
        for name in ("config", "config.toml"):
            config = config_dir / name
            if not (config.exists() or config.is_symlink()):
                continue
            if (
                pinned_source is not None
                and config_dir != home
                and config_dir == pinned_source.path / ".cargo"
                and matches_pinned_file(pinned_source, config)
            ):
                continue
            raise ValueError(f"Strict parser builds forbid inherited Cargo configuration: {config}")


def cargo_environment(*, strict: bool = False) -> tuple[str, dict[str, str]]:
    cargo = shutil.which("cargo")
    rustc = shutil.which("rustc")
    if cargo is None or rustc is None:
        raise SystemExit("The Rust toolchain ('cargo' and 'rustc') must be on PATH.")
    compiler = os.path.abspath(rustc)
    # Use the same compiler for Cargo and the receipt, regardless of inherited
    # Cargo settings. Empty wrapper settings explicitly disable Cargo wrappers.
    env = dict(
        os.environ,
        RUSTC=compiler,
        CARGO_BUILD_RUSTC=compiler,
        RUSTC_WRAPPER="",
        RUSTC_WORKSPACE_WRAPPER="",
    )
    if strict:
        # The CI Rust toolchain and cache actions export 0. Keep the pinned profile in control.
        env.pop("CARGO_INCREMENTAL", None)
    return os.path.abspath(cargo), env


def host_target(cwd: Path | None = None, *, rustc: str = "rustc") -> str:
    for line in tool_version([rustc, "-vV"], cwd).splitlines():
        if line.startswith("host: "):
            return line.removeprefix("host: ")
    raise ValueError("rustc -vV did not report a host target")


@contextmanager
def build_directory(
    pin: Path, work: Path, source: Path | None, strict: bool
) -> Iterator[tuple[Source, Path]]:
    """Use a fresh Cargo target directory and remove only owned build inputs."""
    work = work.resolve()
    if strict:
        check_cargo_environment(work)
    resolved = resolve(pin, work, source, strict)
    try:
        if strict:
            check_cargo_environment(resolved.path, pinned_source=resolved)
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="target-", dir=work) as target_dir:
            yield resolved, Path(target_dir)
    finally:
        if source is None:
            remove_checkout(resolved.path)


@contextmanager
def publication_lock(receipt: Path) -> Iterator[None]:
    """Hold the receipt's publication lock without changing its files."""
    receipt.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock file so waiting processes always lock the same inode.
    with receipt.with_suffix(".lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            from msvcrt import LK_LOCK, locking

            locking(lock.fileno(), LK_LOCK, 1)
        else:
            from fcntl import LOCK_EX, flock

            flock(lock.fileno(), LOCK_EX)
        yield


@contextmanager
def publish_artifacts(receipt: Path) -> Iterator[None]:
    """Invalidate under the publication lock immediately before staged writes."""
    with publication_lock(receipt):
        receipt.unlink(missing_ok=True)
        yield
