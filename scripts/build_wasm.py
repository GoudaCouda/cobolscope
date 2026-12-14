"""Build the cobol-rs WebAssembly bundle into cobolscope/templates/assets/wasm/."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

if __package__:
    from .parser_build import (
        build_directory, cargo_environment, check_cargo_environment, extract_wasm_bindgen_version,
        publish_artifacts, tool_version,
    )
    from .parser_receipt import WASM_TARGET, verify, write_receipt
else:
    from parser_build import (
        build_directory, cargo_environment, check_cargo_environment, extract_wasm_bindgen_version,
        publish_artifacts, tool_version,
    )
    from parser_receipt import WASM_TARGET, verify, write_receipt

ROOT = Path(__file__).resolve().parent.parent
WASM_OUT_DIR = ROOT / "cobolscope" / "templates" / "assets" / "wasm"
WASM_ARTIFACTS = ("cobol_rs.js", "cobol_rs_bg.wasm")


def package_wasm_archive(out_dir: Path, archive_path: Path) -> Path:
    """Package cobol_rs.js and cobol_rs_bg.wasm at the root of a .tar.gz archive."""
    missing = [name for name in WASM_ARTIFACTS if not (out_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(
            f"Missing expected WASM output(s) in {out_dir}: {', '.join(missing)}"
        )

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "w:gz") as tf:
        for name in WASM_ARTIFACTS:
            tf.add(out_dir / name, arcname=name)
    check_wasm_archive(out_dir, archive_path)
    return archive_path


def check_wasm_archive(out_dir: Path, archive_path: Path) -> None:
    """Check that the archive contains only the two staged, regular WASM assets."""
    with tarfile.open(archive_path, "r:gz") as tf:
        if tf.getnames() != list(WASM_ARTIFACTS):
            raise ValueError(f"Unexpected WASM archive file set: {archive_path}")
        for name in WASM_ARTIFACTS:
            member = tf.getmember(name)
            if not member.isfile():
                raise ValueError(f"WASM archive asset must be a regular file: {name}")
            with tf.extractfile(member) as contents:
                if contents.read() != (out_dir / name).read_bytes():
                    raise ValueError(f"WASM archive bytes differ from staged asset: {name}")


def _find_wasm_bindgen_exe() -> str | None:
    exe_name = "wasm-bindgen.exe" if os.name == "nt" else "wasm-bindgen"
    found = shutil.which("wasm-bindgen")
    if found:
        return found
    cargo_bin = Path.home() / ".cargo" / "bin" / exe_name
    if cargo_bin.is_file():
        return str(cargo_bin)
    return None


def _installed_wasm_bindgen_version(exe_path: str) -> str | None:
    try:
        proc = subprocess.run(
            [exe_path, "--version"],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    match = re.fullmatch(r"wasm-bindgen (\S+)", proc.stdout.strip())
    return match.group(1) if match else None


def ensure_wasm_bindgen_cli(cargo: str, expected_version: str, install_root: Path, env: dict[str, str]) -> str:
    """Ensure wasm-bindgen CLI matches expected_version from Cargo.lock."""
    exe_name = "wasm-bindgen.exe" if os.name == "nt" else "wasm-bindgen"
    cached = install_root / "bin" / exe_name
    if cached.is_file() and _installed_wasm_bindgen_version(str(cached)) == expected_version:
        return str(cached)

    exe = _find_wasm_bindgen_exe()
    installed_version = _installed_wasm_bindgen_version(exe) if exe else None
    if installed_version == expected_version and exe:
        return exe

    print(
        f"Installing wasm-bindgen-cli {expected_version} "
        f"(found: {installed_version or 'none'})..."
    )
    cached.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="install-", dir=install_root) as directory:
        temporary_root = Path(directory)
        subprocess.run(
            [
                cargo, "install", "wasm-bindgen-cli", "--version", expected_version, "--locked",
                "--root", directory, "--target-dir", str(temporary_root / "target"),
            ],
            check=True,
            env=env,
        )
        installed = temporary_root / "bin" / exe_name
        if not installed.is_file() or _installed_wasm_bindgen_version(str(installed)) != expected_version:
            raise SystemExit(f"Could not find wasm-bindgen {expected_version} after installation.")
        try:
            installed.replace(cached)
        except PermissionError:
            # On Windows a concurrent build may already be running the published executable.
            if _installed_wasm_bindgen_version(str(cached)) != expected_version:
                raise
    return str(cached)


def build_wasm(
    source_dir: Path | None,
    out_dir: Path,
    archive_path: Path | None = None,
    *,
    strict: bool = False,
) -> Path:
    """Build, optimize and stage the pinned browser artifacts."""
    receipt = ROOT / "build" / "provenance" / "wasm.json"
    pin = ROOT / "scripts" / "cobol-rs.rev"
    if strict:
        check_cargo_environment(Path.cwd())
    with build_directory(pin, ROOT / "build" / "parser", source_dir, strict) as (
        source, target_dir
    ):
        cargo, env = cargo_environment(strict=strict)
        lock = source.path / "Cargo.lock"
        bindgen_version = extract_wasm_bindgen_version(lock.read_text(encoding="utf-8"))
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.+-]+)?", bindgen_version):
            raise ValueError(f"Invalid wasm-bindgen lock version: {bindgen_version}")
        cache_mode = "strict" if strict else "development"
        bindgen_cache = ROOT / "build" / "wasm-bindgen" / cache_mode / bindgen_version
        bindgen = ensure_wasm_bindgen_cli(cargo, bindgen_version, bindgen_cache, env)

        print(f"Building cobol-rs WASM library from {source.path}...")
        subprocess.run(
            [
                cargo, "build", "--release", "--locked", "--target", WASM_TARGET,
                "--target-dir", str(target_dir), "--features", "wasm", "--lib",
            ],
            cwd=source.path,
            env=env,
            check=True,
        )
        wasm_bin = target_dir / WASM_TARGET / "release" / "cobol_rs.wasm"
        if not wasm_bin.is_file():
            raise SystemExit(f"Expected built WASM binary at {wasm_bin}")

        output = target_dir / "bindgen"
        output.mkdir()
        print(f"Running wasm-bindgen ({bindgen_version})...")
        subprocess.run(
            [bindgen, "--target", "web", "--out-dir", str(output), str(wasm_bin)],
            check=True,
        )

        for name in WASM_ARTIFACTS:
            if not (output / name).is_file():
                raise SystemExit(f"Expected wasm-bindgen output at {output / name}")
        wasm_out_file = output / "cobol_rs_bg.wasm"
        wasm_opt = shutil.which("wasm-opt")
        optimizer_version = None
        if wasm_opt:
            optimizer_version = tool_version([wasm_opt, "--version"])
            print(f"Optimizing {wasm_out_file.name} with wasm-opt -Os...")
            subprocess.run(
                [wasm_opt, "-Os", str(wasm_out_file), "-o", str(wasm_out_file)],
                check=True,
            )

        rustc_version = tool_version([env["RUSTC"], "-vV"], source.path)
        cargo_version = tool_version([cargo, "--version"], source.path)
        out_dir.mkdir(parents=True, exist_ok=True)
        staged = [out_dir / name for name in WASM_ARTIFACTS]
        with publish_artifacts(receipt):
            for file in staged:
                shutil.copy2(output / file.name, file)
                print(f"Generated WASM asset: {file} ({file.stat().st_size:,} bytes)")

            if archive_path is not None:
                created = package_wasm_archive(out_dir, archive_path)
                print(f"Packaged WASM archive: {created} ({created.stat().st_size:,} bytes)")
            write_receipt(
                receipt, source, WASM_TARGET, ["wasm"], staged,
                rustc_version=rustc_version, cargo_version=cargo_version, bindgen_version=bindgen_version,
                optimizer_version=optimizer_version, strict_pin=pin if strict else None,
            )
    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build cobol-rs WebAssembly bundle into cobolscope/templates/assets/wasm/"
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="Explicit development checkout of cobol-rs.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=WASM_OUT_DIR,
        help="Output directory for wasm-bindgen assets (default: cobolscope/templates/assets/wasm/).",
    )
    parser.add_argument(
        "--archive",
        type=Path,
        default=None,
        help="Optional .tar.gz path to package cobol_rs.js and cobol_rs_bg.wasm.",
    )
    parser.add_argument("--strict", action="store_true", help="Require the pinned source and forbid overrides.")
    parser.add_argument("--verify-archive", type=Path, help="Verify an archive against the strict staged receipt.")
    args = parser.parse_args(argv)
    if args.verify_archive is not None:
        if args.archive is not None or args.source is not None:
            parser.error("--verify-archive cannot be combined with --archive or --source")
        try:
            verify(
                ROOT / "build" / "provenance" / "wasm.json",
                ROOT / "scripts" / "cobol-rs.rev",
                WASM_TARGET,
                [args.out_dir / name for name in WASM_ARTIFACTS],
            )
            check_wasm_archive(args.out_dir, args.verify_archive)
        except (OSError, ValueError, tarfile.TarError) as exc:
            parser.exit(1, f"{exc}\n")
        return 0

    build_wasm(
        args.source,
        args.out_dir.resolve(),
        args.archive.resolve() if args.archive else None,
        strict=args.strict,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
