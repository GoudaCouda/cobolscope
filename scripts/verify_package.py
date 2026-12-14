"""Check the parser inputs and executable bytes shipped in Python packages."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

if __package__:
    from .build_native import PIN, exe_name
    from .parser_receipt import WASM_TARGET, verify
    from .parser_source import parse_pin, read_pin
else:
    from build_native import PIN, exe_name
    from parser_receipt import WASM_TARGET, verify
    from parser_source import parse_pin, read_pin

SDIST_INPUTS = ("build_native.py", "parser_source.py", "parser_build.py", "parser_receipt.py", "cobol-rs.rev", "verify_package.py")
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
            if filename == PIN.name:
                with archive.extractfile(entries[0]) as pin:
                    if parse_pin(pin.read(), str(expected)) != read_pin(PIN):
                        raise ValueError("Source distribution cobol-rs.rev differs from the checkout pin")
        for name, member in members:
            if not member.isdir() and name.is_relative_to(root / "cobolscope" / "bin"):
                raise ValueError(f"Source distribution includes a staged binary: {name}")


def _check_wheel_platform(path: Path, target: str) -> None:
    arch, _, system = target.partition("-")
    if system in ("unknown-linux-gnu", "unknown-linux-musl") and arch in ("x86_64", "aarch64"):
        linux = r"linux|manylinux(?:1|2010|2014|_\d+_\d+)"
        if system.endswith("-musl"):
            # The release's static musl executable also runs on glibc systems.
            linux += r"|musllinux_\d+_\d+"
        pattern = rf"(?:{linux})_{arch}"
    elif system == "apple-darwin" and arch in ("x86_64", "aarch64"):
        pattern = rf"macosx_\d+_\d+_{'arm64' if arch == 'aarch64' else arch}"
    elif system in ("pc-windows-msvc", "pc-windows-gnu") and arch in ("x86_64", "i686", "aarch64"):
        pattern = {"x86_64": "win_amd64", "i686": "win32", "aarch64": "win_arm64"}[arch]
    else:
        raise ValueError(f"Unsupported native target for a wheel platform tag: {target}")
    tags = path.stem.rsplit("-", 1)[-1].split(".")
    if any(not re.fullmatch(pattern, tag) for tag in tags):
        raise ValueError(f"Wheel platform tags for {path.name} do not match native target {target}")


def _check_deployment(wheel: Path, executable: Path) -> None:
    commands = subprocess.check_output(["otool", "-l", str(executable)], text=True)
    versions = set()
    for command in re.split(r"^Load command \d+\s*$", commands, flags=re.MULTILINE):
        fields = dict(line.split(None, 1) for line in command.splitlines() if len(line.split(None, 1)) == 2)
        if fields.get("cmd") == "LC_VERSION_MIN_MACOSX":
            versions.add(fields.get("version", ""))
        if fields.get("cmd") == "LC_BUILD_VERSION" and fields.get("platform", "").lower() in {"1", "macos"}:
            versions.add(fields.get("minos", ""))
    if len(versions) != 1 or not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", next(iter(versions))):
        raise ValueError("Expected one valid macOS deployment target in the packaged executable")
    minimum = versions.pop()
    required = tuple(map(int, (minimum + ".0").split(".")[:3]))
    tags = wheel.stem.rsplit("-", 1)[-1].split(".")
    for tag in tags:
        _, major, minor, _ = tag.split("_", 3)
        if required > (int(major), int(minor), 0):
            raise ValueError(f"macOS deployment target {minimum} exceeds wheel tag {tag}")


def _check_wheel(
    path: Path, receipt: Path, check_macos_deployment: bool, *, allow_non_strict: bool,
) -> None:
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
        _check_wheel_platform(path, target)
        filename = exe_name(target)
        entry = entries[0]
        if entry.filename != f"cobolscope/bin/{filename}":
            raise ValueError(f"Wheel parser must be installed at cobolscope/bin/{filename}")
        with tempfile.TemporaryDirectory() as directory:
            staged = Path(directory) / filename
            with archive.open(entry) as source, staged.open("wb") as dest:
                shutil.copyfileobj(source, dest)
            verify(receipt, PIN, target, [staged], allow_non_strict=allow_non_strict)
            if check_macos_deployment:
                if not target.endswith("-apple-darwin"):
                    raise ValueError("The macOS deployment check requires a macOS wheel")
                _check_deployment(path, staged)


def check_package(
    path: Path, receipt: Path | None, *, check_macos_deployment: bool = False, allow_non_strict: bool = False,
) -> None:
    """Check required source inputs or verify the wheel executable's native receipt."""
    if path.name.endswith(".tar.gz"):
        _check_sdist(path)
    elif path.suffix == ".whl":
        if receipt is None:
            raise ValueError("A native receipt is required to check a wheel")
        _check_wheel(path, receipt, check_macos_deployment, allow_non_strict=allow_non_strict)
    else:
        raise ValueError(f"Unsupported package type: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--check-macos-deployment", action="store_true")
    parser.add_argument("--allow-non-strict-receipt", action="store_true", help="Verify a local development wheel.")
    args = parser.parse_args()
    try:
        check_package(
            args.package, args.receipt, check_macos_deployment=args.check_macos_deployment,
            allow_non_strict=args.allow_non_strict_receipt,
        )
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
