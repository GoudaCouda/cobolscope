"""Build or stage the cobol-rs native parser executable into cobolscope/bin/."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT / "cobolscope" / "bin"
EXE_NAME = "cobol-rs.exe" if os.name == "nt" else "cobol-rs"
REPO_URL = "https://github.com/GoudaCouda/cobol-rs.git"


def stage_from_checkout(
    source_dir: Path,
    force_build: bool = False,
    rust_target: str | None = None,
) -> Path:
    if rust_target:
        release_bin = source_dir / "target" / rust_target / "release" / EXE_NAME
    else:
        release_bin = source_dir / "target" / "release" / EXE_NAME
    if force_build or not release_bin.is_file():
        cargo = shutil.which("cargo")
        if cargo is None:
            raise SystemExit("Rust toolchain ('cargo') was not found on PATH.")
        print(f"Building cobol-rs release binary from {source_dir}...")
        cmd = [cargo, "build", "--release", "--locked"]
        if rust_target:
            cmd.extend(["--target", rust_target])
        subprocess.run(
            cmd,
            cwd=source_dir,
            check=True,
        )
    if not release_bin.is_file():
        raise SystemExit(f"Expected built binary at {release_bin}")
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    dest = BIN_DIR / EXE_NAME
    shutil.copy2(release_bin, dest)
    if os.name != "nt":
        dest.chmod(0o755)
    print(f"Staged native parser: {dest} ({dest.stat().st_size:,} bytes)")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and stage cobol-rs into cobolscope/bin/")
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="Path to local cobol-rs checkout (defaults to ../cobol-rs if present, else cargo install from GitHub).",
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="Force cargo build --release even if target/release binary already exists.",
    )
    parser.add_argument(
        "--target",
        type=str,
        default=os.environ.get("COBOLSCOPE_RUST_TARGET", "").strip() or None,
        help="Optional Rust target triple (e.g. x86_64-unknown-linux-musl).",
    )
    args = parser.parse_args(argv)

    sibling = ROOT.parent / "cobol-rs"
    if args.source is not None:
        stage_from_checkout(args.source.resolve(), force_build=args.build, rust_target=args.target)
        return 0
    if (sibling / "Cargo.toml").is_file():
        stage_from_checkout(sibling, force_build=args.build, rust_target=args.target)
        return 0

    cargo = shutil.which("cargo")
    if cargo is None:
        raise SystemExit(
            f"No local cobol-rs checkout found at {sibling} and 'cargo' is not on PATH."
        )
    install_root = ROOT / "build" / "cobol-rs-install"
    install_root.mkdir(parents=True, exist_ok=True)
    print(f"Installing cobol-rs from {REPO_URL}...")
    install_cmd = [
        cargo,
        "install",
        "--git",
        REPO_URL,
        "--locked",
        "--force",
        "--root",
        str(install_root),
    ]
    if args.target:
        install_cmd.extend(["--target", args.target])
    install_cmd.append("cobol-rs")
    subprocess.run(install_cmd, check=True)
    built = install_root / "bin" / EXE_NAME
    if not built.is_file():
        raise SystemExit(f"Expected installed binary at {built}")
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    dest = BIN_DIR / EXE_NAME
    shutil.copy2(built, dest)
    if os.name != "nt":
        dest.chmod(0o755)
    print(f"Staged native parser: {dest} ({dest.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
