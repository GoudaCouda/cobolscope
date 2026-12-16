"""Tests for standalone native cobolscope release packaging and verification."""

from __future__ import annotations

import hashlib
import io
import tarfile
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "scripts" / "cobol-rs.rev"


def _seed_repo(tmp_path: Path, *, lock_pin: str | None = None) -> tuple[Path, str]:
    pin_sha = PIN.read_text(encoding="utf-8").strip()
    (tmp_path / "scripts").mkdir(parents=True)
    (tmp_path / "scripts" / "cobol-rs.rev").write_text(pin_sha + "\n", encoding="utf-8")
    lock_sha = lock_pin or pin_sha
    (tmp_path / "Cargo.lock").write_text(
        f'[[package]]\nname = "cobol-rs"\n'
        f'source = "git+https://github.com/GoudaCouda/cobol-rs.git?rev={lock_sha}#{lock_sha}"\n',
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "cobolscope"\nversion = "0.1.0"\n', encoding="utf-8")
    for doc in ("LICENSE", "NOTICE", "NOTICE.md", "README.md"):
        (tmp_path / doc).write_text(f"{doc} contents\n", encoding="utf-8")
    return tmp_path, pin_sha


def test_check_locked_pin_rejects_mismatched_cargo_lock(tmp_path):
    from scripts.package_native import check_locked_pin

    repo, _ = _seed_repo(tmp_path, lock_pin="0" * 40)
    with pytest.raises(ValueError, match="Cargo.lock"):
        check_locked_pin(repo / "Cargo.lock", repo / "scripts" / "cobol-rs.rev")


@pytest.mark.parametrize(
    ("target", "expected_ext", "expected_bin"),
    [
        ("x86_64-unknown-linux-musl", ".tar.gz", "cobolscope"),
        ("aarch64-apple-darwin", ".tar.gz", "cobolscope"),
        ("x86_64-pc-windows-msvc", ".zip", "cobolscope.exe"),
    ],
)
def test_package_and_verify_standalone_archives(tmp_path, target, expected_ext, expected_bin):
    from scripts.package_native import package_archive, verify_archive

    repo, _ = _seed_repo(tmp_path / "repo")
    binary = tmp_path / expected_bin
    binary.write_bytes(b"fake-native-binary")
    out_dir = tmp_path / "dist"
    receipt = tmp_path / "provenance" / f"native-{target}.json"

    archive = package_archive(
        binary,
        target,
        out_dir,
        root=repo,
        version="v0.1.0",
        receipt_path=receipt,
        strict=True,
        rustc_version="rustc 1.94.0",
        cargo_version="cargo 1.94.0",
    )
    assert archive.name == f"cobolscope-0.1.0-{target}{expected_ext}"
    sha_file = Path(f"{archive}.sha256")
    assert sha_file.is_file()
    expected_digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert sha_file.read_text(encoding="utf-8") == f"{expected_digest}  {archive.name}\n"

    verified = verify_archive(archive, root=repo, receipt_path=receipt, target=target)
    assert verified["target"] == target
    assert verified["binary_sha256"] == hashlib.sha256(b"fake-native-binary").hexdigest()

    # Tampering with either the archive or the .sha256 file fails verification.
    sha_file.write_text(f"{'0' * 64}  {archive.name}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        verify_archive(archive, root=repo, receipt_path=receipt, target=target)


def test_verify_archive_rejects_python_files_or_corrupt_binary(tmp_path):
    from scripts.package_native import package_archive, verify_archive

    repo, _ = _seed_repo(tmp_path / "repo")
    binary = tmp_path / "cobolscope"
    binary.write_bytes(b"good")
    out_dir = tmp_path / "dist"
    receipt = tmp_path / "native.json"
    archive = package_archive(
        binary,
        "x86_64-unknown-linux-musl",
        out_dir,
        root=repo,
        version="0.1.0",
        receipt_path=receipt,
        strict=True,
        rustc_version="rustc 1.94.0",
        cargo_version="cargo 1.94.0",
    )

    # Inject a forbidden .py file and recompute checksum: verifier must still reject Python artifacts.
    with tarfile.open(archive, "w:gz") as tf:
        info = tarfile.TarInfo("cobolscope-0.1.0-x86_64-unknown-linux-musl/cobolscope")
        info.size = 4
        tf.addfile(info, io.BytesIO(b"good"))
        py_info = tarfile.TarInfo("cobolscope-0.1.0-x86_64-unknown-linux-musl/leak.py")
        py_info.size = 4
        tf.addfile(py_info, io.BytesIO(b"pass"))
    Path(f"{archive}.sha256").write_text(
        f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Python"):
        verify_archive(archive, root=repo, receipt_path=None, target="x86_64-unknown-linux-musl")

    # Corrupted binary without updated receipt must fail hash verification.
    zip_bin = tmp_path / "cobolscope.exe"
    zip_bin.write_bytes(b"real-exe")
    zip_receipt = tmp_path / "win.json"
    win_arc = package_archive(
        zip_bin,
        "x86_64-pc-windows-msvc",
        out_dir,
        root=repo,
        version="0.1.0",
        receipt_path=zip_receipt,
        strict=True,
        rustc_version="rustc 1.94.0",
        cargo_version="cargo 1.94.0",
    )
    with ZipFile(win_arc, "w") as zf:
        zf.writestr("cobolscope-0.1.0-x86_64-pc-windows-msvc/cobolscope.exe", b"tampered")
    Path(f"{win_arc}.sha256").write_text(
        f"{hashlib.sha256(win_arc.read_bytes()).hexdigest()}  {win_arc.name}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="hash"):
        verify_archive(win_arc, root=repo, receipt_path=zip_receipt, target="x86_64-pc-windows-msvc")


def test_parse_version_from_pyproject(tmp_path):
    from scripts.package_native import project_version

    (tmp_path / "pyproject.toml").write_text('[project]\nname = "cobolscope"\nversion = "1.2.3"\n', encoding="utf-8")
    assert project_version(tmp_path) == "1.2.3"


def test_verify_archive_rejects_macos_deployment_flag_on_linux(tmp_path):
    from scripts.package_native import package_archive, verify_archive

    repo, _ = _seed_repo(tmp_path / "repo")
    binary = tmp_path / "cobolscope"
    binary.write_bytes(b"linux-bin")
    archive = package_archive(
        binary,
        "x86_64-unknown-linux-musl",
        tmp_path / "dist",
        root=repo,
        version="0.1.0",
    )
    with pytest.raises(ValueError, match="Apple Darwin"):
        verify_archive(
            archive,
            root=repo,
            target="x86_64-unknown-linux-musl",
            check_macos_deployment=True,
        )
