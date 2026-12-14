"""Build and stage the cobol-rs native parser executable into cobolscope/bin/."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

if __package__:
    from .parser_build import build_directory, cargo_environment, host_target, publish_artifacts, tool_version
    from .parser_receipt import verify, write_receipt
else:
    from parser_build import build_directory, cargo_environment, host_target, publish_artifacts, tool_version
    from parser_receipt import verify, write_receipt

ROOT = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT / "cobolscope" / "bin"
PIN = ROOT / "scripts" / "cobol-rs.rev"
RECEIPT = ROOT / "build" / "provenance" / "native.json"


def exe_name(target: str) -> str:
    return "cobol-rs.exe" if "windows" in target.split("-") else "cobol-rs"


def _native_target(target: str | None, cwd: Path | None = None, *, rustc: str = "rustc") -> str:
    return target or os.environ.get("COBOLSCOPE_RUST_TARGET", "").strip() or host_target(cwd, rustc=rustc)


def stage_from_checkout(
    source_dir: Path | None,
    force_build: bool = False,
    rust_target: str | None = None,
    *,
    strict: bool = False,
) -> Path:
    # The build flag is retained for callers. Cargo now always runs in a fresh directory.
    with build_directory(PIN, ROOT / "build" / "parser", source_dir, strict) as (
        source, target_dir
    ):
        cargo, env = cargo_environment(strict=strict)
        rustc = env["RUSTC"]
        target = _native_target(rust_target, source.path, rustc=rustc)
        print(f"Building cobol-rs release binary from {source.path} for {target}...")
        subprocess.run(
            [cargo, "build", "--release", "--locked", "--target", target, "--target-dir", str(target_dir)],
            cwd=source.path,
            env=env,
            check=True,
        )
        release_bin = target_dir / target / "release" / exe_name(target)
        if not release_bin.is_file():
            raise SystemExit(f"Expected built binary at {release_bin}")
        rustc_version = tool_version([rustc, "-vV"], source.path)
        cargo_version = tool_version([cargo, "--version"], source.path)
        BIN_DIR.mkdir(parents=True, exist_ok=True)
        dest = BIN_DIR / release_bin.name
        with publish_artifacts(RECEIPT):
            shutil.copy2(release_bin, dest)
            if dest.suffix != ".exe":
                dest.chmod(0o755)
            write_receipt(
                RECEIPT, source, target, [], [dest],
                rustc_version=rustc_version, cargo_version=cargo_version, strict_pin=PIN if strict else None,
            )
    print(f"Staged native parser: {dest} ({dest.stat().st_size:,} bytes)")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and stage cobol-rs into cobolscope/bin/")
    parser.add_argument("--source", type=Path, help="Explicit development checkout of cobol-rs.")
    parser.add_argument("--build", action="store_true", help="Build from source, as with every invocation.")
    parser.add_argument("--target", help="Rust target triple. Defaults to COBOLSCOPE_RUST_TARGET or the rustc host.")
    parser.add_argument("--strict", action="store_true", help="Require the pinned source and forbid overrides.")
    parser.add_argument("--verify-only", action="store_true", help="Verify the staged parser without building.")
    parser.add_argument("--allow-non-strict-receipt", action="store_true", help="Verify a local development build.")
    args = parser.parse_args(argv)
    if args.allow_non_strict_receipt and (not args.verify_only or args.strict):
        parser.error("--allow-non-strict-receipt requires --verify-only without --strict")

    if args.verify_only:
        if args.source is not None or args.build:
            parser.error("--verify-only cannot be combined with --source or --build")
        target = _native_target(args.target)
        executable = BIN_DIR / exe_name(target)
        if not executable.exists() and not executable.is_symlink():
            print(f"Missing staged parser: {executable}", file=sys.stderr)
            return 3
        try:
            verify(RECEIPT, PIN, target, [executable], allow_non_strict=args.allow_non_strict_receipt)
        except (OSError, ValueError) as exc:
            parser.exit(1, f"{exc}\n")
        print(executable)
        return 0

    stage_from_checkout(args.source, force_build=args.build, rust_target=args.target, strict=args.strict)
    return 0


if __name__ == "__main__":
    sys.exit(main())
