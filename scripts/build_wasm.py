"""Build the cobol-rs WebAssembly bundle into cobolscope/templates/assets/wasm/."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WASM_OUT_DIR = ROOT / "cobolscope" / "templates" / "assets" / "wasm"
REPO_URL = "https://github.com/GoudaCouda/cobol-rs.git"
COBOL_RS_GIT_REV = "91bfd8725cbe77478aa8dafdd5b1468aac88cf5a"
WASM_TARGET = "wasm32-unknown-unknown"
WASM_ARTIFACTS = ("cobol_rs.js", "cobol_rs_bg.wasm")


def extract_wasm_bindgen_version(cargo_lock_text: str) -> str:
    """Return the exact wasm-bindgen version recorded in Cargo.lock."""
    for block in cargo_lock_text.split("[[package]]"):
        name_match = re.search(r'^\s*name\s*=\s*"([^"]+)"', block, re.MULTILINE)
        if name_match and name_match.group(1) == "wasm-bindgen":
            version_match = re.search(r'^\s*version\s*=\s*"([^"]+)"', block, re.MULTILINE)
            if version_match:
                return version_match.group(1)
    raise RuntimeError("Could not find 'wasm-bindgen' package version in Cargo.lock.")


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
    return archive_path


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
    proc = subprocess.run(
        [exe_path, "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    match = re.search(r"(\d+\.\d+\.\d+(?:[-+][^\s]+)?)", proc.stdout.strip())
    return match.group(1) if match else None


def ensure_wasm_bindgen_cli(cargo: str, expected_version: str) -> str:
    """Ensure wasm-bindgen CLI matches expected_version from Cargo.lock."""
    exe = _find_wasm_bindgen_exe()
    installed_version = _installed_wasm_bindgen_version(exe) if exe else None
    if installed_version == expected_version and exe:
        return exe

    print(
        f"Installing wasm-bindgen-cli {expected_version} "
        f"(found: {installed_version or 'none'})..."
    )
    cmd = [
        cargo,
        "install",
        "wasm-bindgen-cli",
        "--version",
        expected_version,
        "--locked",
    ]
    if installed_version is not None:
        cmd.append("--force")
    subprocess.run(cmd, check=True)

    exe = _find_wasm_bindgen_exe()
    if not exe:
        raise SystemExit("wasm-bindgen-cli installed, but 'wasm-bindgen' was not found on PATH.")
    return exe


def _resolve_source_dir(explicit_source: Path | None) -> Path:
    if explicit_source is not None:
        resolved = explicit_source.resolve()
        if not (resolved / "Cargo.toml").is_file():
            raise SystemExit(f"Cargo.toml not found in explicit source directory: {resolved}")
        return resolved

    sibling = ROOT.parent / "cobol-rs"
    if (sibling / "Cargo.toml").is_file():
        return sibling

    git = shutil.which("git")
    if git is None:
        raise SystemExit(
            f"No local cobol-rs checkout found at {sibling} and 'git' is not on PATH."
        )

    checkout_dir = ROOT / "build" / "cobol-rs-wasm-src"
    if not (checkout_dir / ".git").exists():
        checkout_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run([git, "init"], cwd=checkout_dir, check=True)
        subprocess.run([git, "remote", "add", "origin", REPO_URL], cwd=checkout_dir, check=True)

    print(f"Fetching pinned cobol-rs {COBOL_RS_GIT_REV} into {checkout_dir}...")
    subprocess.run(
        [git, "fetch", "--depth", "1", "origin", COBOL_RS_GIT_REV],
        cwd=checkout_dir,
        check=True,
    )
    subprocess.run([git, "checkout", "--force", "FETCH_HEAD"], cwd=checkout_dir, check=True)
    return checkout_dir


def build_wasm(
    source_dir: Path,
    out_dir: Path,
    archive_path: Path | None = None,
) -> Path:
    """Compile cobol-rs to wasm32, run wasm-bindgen, optimize if available, and optionally archive."""
    cargo = shutil.which("cargo")
    if cargo is None:
        raise SystemExit("Rust toolchain ('cargo') was not found on PATH.")

    cargo_lock = source_dir / "Cargo.lock"
    if not cargo_lock.is_file():
        raise SystemExit(f"Expected Cargo.lock at {cargo_lock}")
    wasm_bindgen_version = extract_wasm_bindgen_version(cargo_lock.read_text(encoding="utf-8"))
    wasm_bindgen_exe = ensure_wasm_bindgen_cli(cargo, wasm_bindgen_version)

    print(f"Building cobol-rs WASM library from {source_dir}...")
    subprocess.run(
        [
            cargo,
            "build",
            "--release",
            "--locked",
            "--target",
            WASM_TARGET,
            "--features",
            "wasm",
            "--lib",
        ],
        cwd=source_dir,
        check=True,
    )

    wasm_bin = source_dir / "target" / WASM_TARGET / "release" / "cobol_rs.wasm"
    if not wasm_bin.is_file():
        raise SystemExit(f"Expected built WASM binary at {wasm_bin}")

    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Running wasm-bindgen ({wasm_bindgen_version}) -> {out_dir}...")
    subprocess.run(
        [
            wasm_bindgen_exe,
            "--target",
            "web",
            "--out-dir",
            str(out_dir),
            str(wasm_bin),
        ],
        check=True,
    )

    wasm_out_file = out_dir / "cobol_rs_bg.wasm"
    wasm_opt = shutil.which("wasm-opt")
    if wasm_opt and wasm_out_file.is_file():
        print(f"Optimizing {wasm_out_file.name} with wasm-opt -Os...")
        subprocess.run(
            [wasm_opt, "-Os", str(wasm_out_file), "-o", str(wasm_out_file)],
            check=True,
        )

    for artifact in WASM_ARTIFACTS:
        artifact_path = out_dir / artifact
        if not artifact_path.is_file():
            raise SystemExit(f"Expected wasm-bindgen output at {artifact_path}")
        print(f"Generated WASM asset: {artifact_path} ({artifact_path.stat().st_size:,} bytes)")

    if archive_path is not None:
        created = package_wasm_archive(out_dir, archive_path)
        print(f"Packaged WASM archive: {created} ({created.stat().st_size:,} bytes)")

    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build cobol-rs WebAssembly bundle into cobolscope/templates/assets/wasm/"
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="Path to local cobol-rs checkout (defaults to ../cobol-rs if present, else pinned GitHub checkout).",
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
    args = parser.parse_args(argv)

    source_dir = _resolve_source_dir(args.source)
    build_wasm(source_dir=source_dir, out_dir=args.out_dir.resolve(), archive_path=args.archive.resolve() if args.archive else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
