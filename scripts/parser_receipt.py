"""Record and verify the provenance of staged cobol-rs artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

if __package__:
    from .parser_source import Source, remove_checkout, resolve
else:
    from parser_source import Source, remove_checkout, resolve

WASM_TARGET = "wasm32-unknown-unknown"
SCHEMA_VERSION = 1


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


def cargo_environment() -> tuple[str, dict[str, str]]:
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
    resolved = resolve(pin, work, source, strict)
    try:
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="target-", dir=work) as target_dir:
            yield resolved, Path(target_dir)
    finally:
        if source is None:
            remove_checkout(resolved.path)


@contextmanager
def publish_artifacts(receipt: Path) -> Iterator[None]:
    """Serialize publication for each receipt when builds finish concurrently."""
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
        receipt.unlink(missing_ok=True)
        yield


def _file_hashes(files: list[Path]) -> dict[str, str]:
    hashes = {}
    for file in files:
        if file.name in hashes:
            raise ValueError(f"Duplicate artifact filename: {file.name}")
        if not file.is_file():
            raise ValueError(f"Missing artifact: {file}")
        hashes[file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    if not hashes:
        raise ValueError("No artifact files supplied")
    return hashes


def write_receipt(
    path: Path,
    source: Source,
    target: str,
    features: list[str],
    files: list[Path],
    *,
    rustc: str = "rustc",
    cargo: str = "cargo",
    optimizer_version: str | None = None,
) -> None:
    """Atomically publish a receipt for the bytes in the final artifact paths."""
    lock = (source.path / "Cargo.lock").read_bytes()
    receipt = {
        "schema_version": SCHEMA_VERSION,
        "source": {
            "path": str(source.path),
            "sha": source.sha,
            "dirty": source.dirty,
            "override": source.override,
        },
        "lock_sha256": hashlib.sha256(lock).hexdigest(),
        "rustc": tool_version([rustc, "-vV"], source.path),
        "cargo": tool_version([cargo, "--version"], source.path),
        "profile": "release",
        "target": target,
        "features": features,
        "wasm_bindgen": extract_wasm_bindgen_version(lock.decode("utf-8")) if target == WASM_TARGET else None,
        "wasm_opt": optimizer_version,
        "files": _file_hashes(files),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        temporary_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def verify(path: Path, pin: Path, target: str, files: list[Path]) -> None:
    """Verify a strict receipt against the pin, target and complete artifact set."""
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read parser receipt: {path}") from exc
    if not isinstance(receipt, dict) or type(receipt.get("schema_version")) is not int:
        raise ValueError("Missing parser receipt schema version")
    if receipt["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported parser receipt schema version")
    if receipt.get("target") != target:
        raise ValueError(f"Parser receipt target does not match {target}")
    source = receipt.get("source")
    if not isinstance(source, dict) or source.get("dirty") is not False or source.get("override") is not False:
        raise ValueError("Parser receipt must record a clean source without a development override")
    if not isinstance(source.get("path"), str) or not source["path"]:
        raise ValueError("Missing parser source path")
    revision = re.fullmatch(rb"([0-9a-f]{40})(?:\r?\n)?", pin.read_bytes())
    if revision is None or source.get("sha") != revision[1].decode("ascii"):
        raise ValueError("Parser receipt revision does not match the pin")
    for key in ("lock_sha256", "rustc", "cargo", "profile", "features", "wasm_bindgen", "wasm_opt", "files"):
        if key not in receipt:
            raise ValueError(f"Missing parser receipt metadata: {key}")
    if not isinstance(receipt["lock_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", receipt["lock_sha256"]):
        raise ValueError("Invalid parser lock hash")
    for tool in ("rustc", "cargo"):
        if not isinstance(receipt[tool], str) or not receipt[tool].strip():
            raise ValueError(f"Missing parser receipt tool version: {tool}")
    is_wasm = target == WASM_TARGET
    if receipt["profile"] != "release" or receipt["features"] != (["wasm"] if is_wasm else []):
        raise ValueError("Unexpected parser build profile or features")
    bindgen, optimizer = receipt["wasm_bindgen"], receipt["wasm_opt"]
    if is_wasm:
        if not isinstance(bindgen, str) or not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+]\S+)?", bindgen):
            raise ValueError("Invalid parser receipt wasm-bindgen version")
        if optimizer is not None and (not isinstance(optimizer, str) or not optimizer.strip()):
            raise ValueError("Invalid parser receipt optimizer version")
    elif bindgen is not None or optimizer is not None:
        raise ValueError("Unexpected WASM tools in native parser receipt")
    actual = _file_hashes(files)
    expected = receipt["files"]
    if not isinstance(expected, dict) or expected.keys() != actual.keys():
        raise ValueError("Parser receipt file set does not match the expected artifacts")
    for filename, digest in actual.items():
        if expected[filename] != digest:
            raise ValueError(f"Parser artifact hash differs: {filename}")
