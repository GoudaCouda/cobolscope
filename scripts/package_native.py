"""Build, package, and verify standalone native CobolScope CLI archives."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if __package__:
    from .parser_build import cargo_environment, check_cargo_environment, host_target, tool_version
    from .parser_source import read_pin
    from .verify_package import _check_deployment
else:
    from parser_build import cargo_environment, check_cargo_environment, host_target, tool_version
    from parser_source import read_pin
    from verify_package import _check_deployment

ROOT = Path(__file__).resolve().parent.parent
PIN = ROOT / "scripts" / "cobol-rs.rev"
BUNDLE_DOCS = ("LICENSE", "NOTICE", "NOTICE.md", "README.md")
SCHEMA_VERSION = 1


def exe_name(target: str) -> str:
    return "cobolscope.exe" if "windows" in target.split("-") else "cobolscope"


def archive_ext(target: str) -> str:
    return ".zip" if "windows" in target.split("-") else ".tar.gz"


def project_version(root: Path = ROOT) -> str:
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^\s*version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise ValueError(f"Could not find [project] version in {root / 'pyproject.toml'}")
    return match.group(1)


def check_locked_pin(cargo_lock: Path, pin: Path = PIN) -> tuple[str, str]:
    """Verify Cargo.lock pins the exact cobol-rs Git revision recorded in scripts/cobol-rs.rev."""
    sha = read_pin(pin)
    lock_bytes = cargo_lock.read_bytes()
    lock_text = lock_bytes.decode("utf-8")
    expected_url = f"git+https://github.com/GoudaCouda/cobol-rs.git?rev={sha}#{sha}"
    if expected_url not in lock_text:
        raise ValueError(f"{cargo_lock} does not pin verified cobol-rs revision {sha}")
    return sha, hashlib.sha256(lock_bytes).hexdigest()


def archive_stem(version: str, target: str) -> str:
    clean = version.strip().lstrip("v")
    return f"cobolscope-{clean}-{target}"


def build_standalone(
    target: str | None = None,
    *,
    root: Path = ROOT,
    strict: bool = False,
) -> tuple[Path, str, str, str]:
    """Build the release cobolscope binary cleanly via Cargo."""
    check_locked_pin(root / "Cargo.lock", root / "scripts" / "cobol-rs.rev")
    if strict:
        check_cargo_environment(root)
    cargo, env = cargo_environment(strict=strict)
    rustc = env["RUSTC"]
    resolved_target = target or os.environ.get("COBOLSCOPE_RUST_TARGET", "").strip() or host_target(root, rustc=rustc)
    rustc_version = tool_version([rustc, "-vV"], root)
    cargo_version = tool_version([cargo, "--version"], root)

    with tempfile.TemporaryDirectory(prefix="native-cli-", dir=root / "build" if (root / "build").exists() else None) as tmp_target:
        # Keep release artifacts out of the ephemeral temp dir by copying the built binary cleanly below.
        target_dir = root / "target" if not strict else Path(tmp_target)
        subprocess.run(
            [cargo, "build", "--release", "--locked", "--target", resolved_target, "--target-dir", str(target_dir)],
            cwd=root,
            env=env,
            check=True,
        )
        built = target_dir / resolved_target / "release" / exe_name(resolved_target)
        if not built.is_file():
            raise ValueError(f"Expected standalone release binary at {built}")
        if not strict:
            return built, resolved_target, rustc_version, cargo_version
        staged_dir = root / "build" / "native-cli" / resolved_target
        staged_dir.mkdir(parents=True, exist_ok=True)
        staged = staged_dir / exe_name(resolved_target)
        shutil.copy2(built, staged)
        if staged.suffix != ".exe":
            staged.chmod(0o755)
        return staged, resolved_target, rustc_version, cargo_version


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_archive(stage_files: list[tuple[str, Path, bool]], archive_path: Path, stem: str, is_zip: bool) -> None:
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=archive_path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        if is_zip:
            with ZipFile(tmp_path, "w", compression=ZIP_DEFLATED) as zf:
                for arcname, src, executable in stage_files:
                    info = ZipInfo(f"{stem}/{arcname}", date_time=(1980, 1, 1, 0, 0, 0))
                    mode = 0o100755 if executable else 0o100644
                    info.external_attr = mode << 16
                    zf.writestr(info, src.read_bytes())
        else:
            with tarfile.open(tmp_path, "w:gz") as tf:
                for arcname, src, executable in stage_files:
                    info = tf.gettarinfo(str(src), arcname=f"{stem}/{arcname}")
                    info.mode = 0o755 if executable else 0o644
                    info.mtime = 0
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    with src.open("rb") as handle:
                        tf.addfile(info, handle)
        tmp_path.replace(archive_path)
    finally:
        tmp_path.unlink(missing_ok=True)


def package_archive(
    binary: Path,
    target: str,
    output_dir: Path,
    *,
    root: Path = ROOT,
    version: str | None = None,
    receipt_path: Path | None = None,
    strict: bool = False,
    rustc_version: str = "",
    cargo_version: str = "",
) -> Path:
    """Package the standalone executable + docs into a release archive, .sha256, and provenance JSON."""
    if not binary.is_file():
        raise ValueError(f"Standalone binary not found: {binary}")
    bin_name = exe_name(target)
    if binary.name != bin_name:
        raise ValueError(f"Expected binary named {bin_name} for {target}, got {binary.name}")
    pin_sha, lock_sha = check_locked_pin(root / "Cargo.lock", root / "scripts" / "cobol-rs.rev")
    ver = version or project_version(root)
    stem = archive_stem(ver, target)
    archive_path = output_dir / f"{stem}{archive_ext(target)}"

    files: list[tuple[str, Path, bool]] = [(bin_name, binary, True)]
    for doc in BUNDLE_DOCS:
        doc_path = root / doc
        if doc in ("LICENSE", "README.md") and not doc_path.is_file():
            raise ValueError(f"Missing required release document: {doc_path}")
        if doc_path.is_file():
            files.append((doc, doc_path, False))

    _write_archive(files, archive_path, stem, archive_path.suffix == ".zip")
    archive_sha = _sha256(archive_path)
    binary_sha = _sha256(binary)

    sha_file = Path(f"{archive_path}.sha256")
    sha_file.write_text(f"{archive_sha}  {archive_path.name}\n", encoding="utf-8")

    if receipt_path is not None:
        receipt = {
            "schema_version": SCHEMA_VERSION,
            "strict_build": strict,
            "parser_revision": pin_sha,
            "lock_sha256": lock_sha,
            "target": target,
            "rustc": rustc_version or "unknown",
            "cargo": cargo_version or "unknown",
            "archive": archive_path.name,
            "archive_sha256": archive_sha,
            "binary": bin_name,
            "binary_sha256": binary_sha,
        }
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return archive_path


def _extract_archive(archive: Path, dest: Path) -> list[PurePosixPath]:
    names: list[PurePosixPath] = []
    if archive.suffix == ".zip":
        with ZipFile(archive) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = PurePosixPath(info.filename)
                if rel.is_absolute() or ".." in rel.parts:
                    raise ValueError(f"Unsafe archive entry path: {info.filename}")
                names.append(rel)
                target = dest / Path(*rel.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(info))
    elif archive.name.endswith(".tar.gz"):
        with tarfile.open(archive, "r:gz") as tf:
            for member in tf.getmembers():
                if member.isdir():
                    continue
                if not member.isfile():
                    raise ValueError(f"Archive contains non-regular member: {member.name}")
                rel = PurePosixPath(member.name)
                if rel.is_absolute() or ".." in rel.parts:
                    raise ValueError(f"Unsafe archive entry path: {member.name}")
                names.append(rel)
                target = dest / Path(*rel.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with tf.extractfile(member) as src:
                    target.write_bytes(src.read())
                if member.mode & 0o111:
                    target.chmod(0o755)
    else:
        raise ValueError(f"Unsupported standalone archive format: {archive}")
    return names


def _smoke_run(executable: Path, work_dir: Path) -> None:
    empty_cwd = work_dir / "cwd"
    empty_cwd.mkdir(parents=True, exist_ok=True)
    ver = subprocess.run([str(executable), "--version"], cwd=empty_cwd, capture_output=True, text=True, check=True)
    if "cobolscope" not in ver.stdout.lower():
        raise ValueError(f"Unexpected --version output: {ver.stdout!r}")

    src = work_dir / "sample"
    src.mkdir()
    cbl = src / "SMOKE.cbl"
    cbl.write_text(
        "       IDENTIFICATION DIVISION.\n"
        "       PROGRAM-ID. SMOKEPGM.\n"
        "       ENVIRONMENT DIVISION.\n"
        "       INPUT-OUTPUT SECTION.\n"
        "       FILE-CONTROL.\n"
        "           SELECT INF ASSIGN TO INDD.\n"
        "       DATA DIVISION.\n"
        "       FILE SECTION.\n"
        "       FD  INF.\n"
        "       01  IN-REC PIC X(8).\n"
        "       PROCEDURE DIVISION.\n"
        "           OPEN INPUT INF\n"
        "           READ INF\n"
        "           CLOSE INF\n"
        "           GOBACK.\n",
        encoding="ascii",
    )
    jcl = src / "SMOKE.jcl"
    jcl.write_text(
        "//SMOKEJOB JOB (1),'SMOKE',CLASS=A,MSGCLASS=X\n"
        "//S1 EXEC PGM=SMOKEPGM\n"
        "//INDD DD DSN=TEST.SMOKE.INPUT,DISP=SHR\n",
        encoding="ascii",
    )

    out_json = work_dir / "dict.json"
    subprocess.run([str(executable), str(cbl), "--dict", "-o", str(out_json)], cwd=empty_cwd, check=True)
    parsed = json.loads(out_json.read_text(encoding="utf-8"))
    if parsed.get("program_id") != "SMOKEPGM":
        raise ValueError(f"Unexpected JSON dictionary output: {parsed}")

    out_xlsx = work_dir / "dict.xlsx"
    subprocess.run(
        [str(executable), str(cbl), "--dict", "--dict-format", "xlsx", "--jcl", str(jcl), "-o", str(out_xlsx)],
        cwd=empty_cwd,
        check=True,
    )
    with ZipFile(out_xlsx) as zf:
        if "xl/workbook.xml" not in zf.namelist():
            raise ValueError("Generated standalone XLSX missing xl/workbook.xml")

    out_portal = work_dir / "portal"
    subprocess.run([str(executable), str(src), "--portal", "--graph", "-o", str(out_portal)], cwd=empty_cwd, check=True)
    if not (out_portal / "index.html").is_file():
        raise ValueError("Standalone portal missing index.html")
    manifest = json.loads((out_portal / "manifest.json").read_text(encoding="utf-8"))
    if len(manifest.get("programs", [])) != 1 or len(manifest.get("jobs", [])) != 1:
        raise ValueError(f"Unexpected standalone portal manifest: {manifest}")


def verify_archive(
    archive: Path,
    *,
    root: Path = ROOT,
    receipt_path: Path | None = None,
    target: str | None = None,
    check_macos_deployment: bool = False,
    verify_run: bool = False,
) -> dict:
    """Verify standalone archive checksum, layout, provenance receipt, and optional runtime smoke check."""
    sha_file = Path(f"{archive}.sha256")
    archive_sha = _sha256(archive)
    if sha_file.is_file():
        recorded = sha_file.read_text(encoding="utf-8").strip().split()
        if not recorded or recorded[0] != archive_sha:
            raise ValueError(f"Archive SHA-256 mismatch against {sha_file}")

    receipt: dict = {}
    if receipt_path is not None:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        target = target or receipt.get("target")
        pin_sha, lock_sha = check_locked_pin(root / "Cargo.lock", root / "scripts" / "cobol-rs.rev")
        if receipt.get("parser_revision") != pin_sha:
            raise ValueError("Receipt parser_revision does not match scripts/cobol-rs.rev")
        if receipt.get("lock_sha256") != lock_sha:
            raise ValueError("Receipt lock_sha256 does not match Cargo.lock")
        if receipt.get("archive_sha256") != archive_sha:
            raise ValueError("Archive hash does not match receipt")

    if not target:
        raise ValueError("Target is required when verifying an archive without a receipt")
    bin_name = exe_name(target)

    with tempfile.TemporaryDirectory(prefix="verify-native-") as tmp_dir:
        tmp = Path(tmp_dir)
        extract_dir = tmp / "extract"
        members = _extract_archive(archive, extract_dir)
        if not members:
            raise ValueError("Standalone archive is empty")
        roots = {m.parts[0] for m in members}
        if len(roots) != 1:
            raise ValueError(f"Standalone archive must contain one root directory, found: {sorted(roots)}")
        top = roots.pop()

        for m in members:
            lower = m.as_posix().lower()
            if lower.endswith((".py", ".pyc", ".whl")) or "cobolscope/bin" in lower:
                raise ValueError(f"Standalone archive must not include Python packaging artifacts: {m}")

        exe_rel = PurePosixPath(top) / bin_name
        if exe_rel not in members:
            raise ValueError(f"Standalone archive missing executable {exe_rel}")
        extracted_exe = extract_dir / Path(*exe_rel.parts)
        binary_sha = _sha256(extracted_exe)

        if receipt:
            if receipt.get("target") != target or receipt.get("binary") != bin_name:
                raise ValueError("Receipt target or binary name mismatch")
            if receipt.get("binary_sha256") != binary_sha:
                raise ValueError("Extracted binary hash does not match receipt")

        if check_macos_deployment:
            if not target.endswith("-apple-darwin"):
                raise ValueError("--check-macos-deployment requires an Apple Darwin target")
            # Construct a pseudo-tag matching apple-darwin minimum 11.0 (arm64) or 10.15 (x86_64)
            arch_tag = "arm64" if target.startswith("aarch64-") else "x86_64"
            min_ver = "11_0" if arch_tag == "arm64" else "10_15"
            _check_deployment(Path(f"cobolscope-0-macosx_{min_ver}_{arch_tag}.whl"), extracted_exe)

        if verify_run:
            _smoke_run(extracted_exe, tmp / "smoke")

        return {
            "target": target,
            "archive": archive.name,
            "archive_sha256": archive_sha,
            "binary_sha256": binary_sha,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", help="Rust target triple (defaults to COBOLSCOPE_RUST_TARGET or host).")
    parser.add_argument("--version", help="Release version string (defaults to pyproject.toml version).")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--receipt", type=Path, help="Provenance receipt output/input path.")
    parser.add_argument("--strict", action="store_true", help="Enforce strict Cargo environment checks.")
    parser.add_argument("--verify", type=Path, help="Verify an existing standalone archive instead of building.")
    parser.add_argument("--verify-run", action="store_true", help="Execute the extracted binary outside the repo.")
    parser.add_argument("--check-macos-deployment", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.verify is not None:
            info = verify_archive(
                args.verify,
                receipt_path=args.receipt,
                target=args.target,
                check_macos_deployment=args.check_macos_deployment,
                verify_run=args.verify_run,
            )
            print(f"Verified standalone archive: {info['archive']} ({info['archive_sha256']})")
            return 0

        binary, target, rustc_version, cargo_version = build_standalone(args.target, strict=args.strict)
        receipt = args.receipt or (ROOT / "build" / "provenance" / f"cobolscope-native-{target}.json")
        archive = package_archive(
            binary,
            target,
            args.output_dir,
            version=args.version,
            receipt_path=receipt,
            strict=args.strict,
            rustc_version=rustc_version,
            cargo_version=cargo_version,
        )
        info = verify_archive(
            archive,
            receipt_path=receipt,
            target=target,
            check_macos_deployment=args.check_macos_deployment,
            verify_run=args.verify_run,
        )
        print(f"Packaged standalone archive: {archive} ({info['archive_sha256']})")
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    sys.exit(main())
