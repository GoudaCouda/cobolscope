"""Record and verify the provenance of staged cobol-rs artifacts."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path

if __package__:
    from .parser_source import Source, read_pin
else:
    from parser_source import Source, read_pin

WASM_TARGET = "wasm32-unknown-unknown"
SCHEMA_VERSION = 2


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
    rustc_version: str,
    cargo_version: str,
    bindgen_version: str | None = None,
    optimizer_version: str | None = None,
    strict_pin: Path | None = None,
) -> None:
    """Atomically publish a receipt for the bytes in the final artifact paths."""
    lock = (source.path / "Cargo.lock").read_bytes()
    receipt = {
        "schema_version": SCHEMA_VERSION,
        "strict_build": strict_pin is not None,
        "source": {
            "path": str(source.path),
            "sha": source.sha,
            "dirty": source.dirty,
            "override": source.override,
        },
        "lock_sha256": hashlib.sha256(lock).hexdigest(),
        "rustc": rustc_version,
        "cargo": cargo_version,
        "profile": "release",
        "target": target,
        "features": features,
        "wasm_bindgen": bindgen_version,
        "wasm_opt": optimizer_version,
        "files": _file_hashes(files),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        temporary_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if strict_pin is not None:
            verify(temporary_path, strict_pin, target, files)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def verify(path: Path, pin: Path, target: str, files: list[Path], *, allow_non_strict: bool = False) -> None:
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
    strict_build = receipt.get("strict_build")
    if type(strict_build) is not bool or (not strict_build and not allow_non_strict):
        raise ValueError("Parser receipt must record a strict build")
    if source.get("sha") != read_pin(pin):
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
