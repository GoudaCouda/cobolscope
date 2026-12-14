"""Check the parser inputs and executable bytes shipped in Python packages."""

from __future__ import annotations

import argparse
import json
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

if __package__:
    from .build_native import PIN, exe_name
    from .parser_receipt import WASM_TARGET, verify
else:
    from build_native import PIN, exe_name
    from parser_receipt import WASM_TARGET, verify

SDIST_INPUTS = ("build_native.py", "parser_source.py", "parser_receipt.py", "cobol-rs.rev")
NATIVE_NAMES = {"cobol-rs", "cobol-rs.exe"}


def _check_sdist(path: Path) -> None:
    with tarfile.open(path, "r:gz") as archive:
        members = [(PurePosixPath(member.name), member) for member in archive.getmembers()]
        roots = {name.parts[0] for name, _ in members if name.parts}
        if len(roots) != 1 or roots & {"/", ".."}:
            raise ValueError("Source distribution must contain one root directory")
        root = PurePosixPath(roots.pop())
        for filename in SDIST_INPUTS:
            expected = root / "scripts" / filename
            entries = [member for name, member in members if name == expected]
            if len(entries) != 1 or not entries[0].isfile():
                raise ValueError(f"Source distribution must contain exactly one regular scripts/{filename}")
        for name, member in members:
            if not member.isdir() and name.is_relative_to(root / "cobolscope" / "bin"):
                raise ValueError(f"Source distribution includes a staged binary: {name}")


def _check_wheel(path: Path, receipt: Path) -> None:
    with ZipFile(path) as archive:
        entries = [entry for entry in archive.infolist() if PurePosixPath(entry.filename).name in NATIVE_NAMES]
        if len(entries) != 1:
            raise ValueError("Wheel must contain exactly one native parser")
        try:
            metadata = json.loads(receipt.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Cannot read parser receipt: {receipt}") from exc
        target = metadata.get("target") if isinstance(metadata, dict) else None
        if not isinstance(target, str) or not target or target == WASM_TARGET:
            raise ValueError("Parser receipt must specify a native target")
        filename = exe_name(target)
        entry = entries[0]
        if entry.filename != f"cobolscope/bin/{filename}":
            raise ValueError(f"Wheel parser must be installed at cobolscope/bin/{filename}")
        with tempfile.TemporaryDirectory() as directory:
            staged = Path(directory) / filename
            with archive.open(entry) as source, staged.open("wb") as dest:
                shutil.copyfileobj(source, dest)
            verify(receipt, PIN, target, [staged])


def check_package(path: Path, receipt: Path | None) -> None:
    """Check required source inputs or verify the wheel executable's native receipt."""
    if path.name.endswith(".tar.gz"):
        _check_sdist(path)
    elif path.suffix == ".whl":
        if receipt is None:
            raise ValueError("A native receipt is required to check a wheel")
        _check_wheel(path, receipt)
    else:
        raise ValueError(f"Unsupported package type: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    try:
        check_package(args.package, args.receipt)
    except (OSError, ValueError, tarfile.TarError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
