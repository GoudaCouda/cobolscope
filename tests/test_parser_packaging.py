"""Verify source distributions, wheel bytes, and strict build behavior."""

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import verify_package
from scripts.parser_receipt import write_receipt
from scripts.parser_source import Source
from scripts.verify_package import check_package


ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "scripts" / "cobol-rs.rev"
NATIVE_MEMBER = "cobolscope/bin/cobol-rs"
SDIST_INPUTS = ("build_native.py", "parser_source.py", "parser_build.py", "parser_receipt.py", "cobol-rs.rev", "verify_package.py")


@pytest.fixture
def make_sdist(tmp_path):
    def make(missing=None, pin=None):
        path = tmp_path / "cobolscope-test.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            for filename in SDIST_INPUTS:
                if filename != missing:
                    contents = (pin if pin is not None else PIN.read_bytes()) if filename == PIN.name else b"# helper"
                    member = tarfile.TarInfo(f"cobolscope-test/scripts/{filename}")
                    member.size = len(contents)
                    archive.addfile(member, io.BytesIO(contents))
        return path

    return make


@pytest.fixture
def incomplete_sdist(make_sdist):
    return make_sdist("cobol-rs.rev")


@pytest.fixture
def native_receipt(tmp_path):
    (tmp_path / "Cargo.lock").write_bytes(b"# package test lock")
    parser = tmp_path / "cobol-rs"
    parser.write_bytes(b"verified parser")
    receipt = tmp_path / "native.json"
    source = Source(tmp_path, PIN.read_text().strip(), False, False)
    write_receipt(
        receipt, source, "x86_64-unknown-linux-gnu", [], [parser],
        rustc_version="rustc 1.2.3", cargo_version="cargo 1.2.3", strict_pin=PIN,
    )
    return receipt


@pytest.fixture
def make_wheel(tmp_path):
    def make(members, platform="manylinux_2_17_x86_64"):
        path = tmp_path / f"cobolscope-0.1.0-py3-none-{platform}.whl"
        with ZipFile(path, "w") as archive:
            for name, contents in members:
                archive.writestr(name, contents)
        return path

    return make


@pytest.fixture
def stale_wheel(make_wheel):
    return make_wheel([(NATIVE_MEMBER, b"stale parser")])


def test_sdist_missing_pin(incomplete_sdist):
    with pytest.raises(ValueError, match="cobol-rs.rev"):
        check_package(incomplete_sdist, None)


@pytest.mark.parametrize("helper", ["parser_build.py", "parser_receipt.py", "verify_package.py"])
def test_sdist_missing_helper(make_sdist, helper):
    with pytest.raises(ValueError, match=helper):
        check_package(make_sdist(helper), None)


def test_sdist_pin_must_match_checkout(make_sdist):
    unpinned = b"f" * 40 + b"\n"
    with pytest.raises(ValueError, match="cobol-rs.rev"):
        check_package(make_sdist(pin=unpinned), None)


def test_sdist_rejects_malformed_pin_even_if_it_matches_checkout(make_sdist, tmp_path, monkeypatch):
    malformed = b"A" * 40
    checkout_pin = tmp_path / PIN.name
    checkout_pin.write_bytes(malformed)
    monkeypatch.setattr(verify_package, "PIN", checkout_pin)
    with pytest.raises(ValueError, match="lowercase 40-hex SHA.*cobol-rs.rev"):
        check_package(make_sdist(pin=malformed), None)


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_sdist_accepts_checkout_pin(make_sdist, newline):
    check_package(make_sdist(pin=PIN.read_bytes().rstrip(b"\r\n") + newline), None)


def test_stale_wheel(stale_wheel, native_receipt):
    with pytest.raises(ValueError, match="hash"):
        check_package(stale_wheel, native_receipt)


@pytest.mark.parametrize("platform", ["musllinux_1_1_x86_64", "manylinux_2_17_aarch64", "win_amd64", "any"])
def test_wheel_rejects_tag_mismatched_to_native_target(make_wheel, native_receipt, platform):
    wheel = make_wheel([(NATIVE_MEMBER, b"verified parser")], platform)
    with pytest.raises(ValueError, match="platform tag"):
        check_package(wheel, native_receipt)


def test_wheel_accepts_release_musl_tags(make_wheel, native_receipt):
    receipt = json.loads(native_receipt.read_text())
    receipt["target"] = "x86_64-unknown-linux-musl"
    native_receipt.write_text(json.dumps(receipt))
    wheel = make_wheel(
        [(NATIVE_MEMBER, b"verified parser")],
        "manylinux_2_17_x86_64.manylinux2014_x86_64.musllinux_1_1_x86_64",
    )
    check_package(wheel, native_receipt)


@pytest.mark.parametrize(
    ("target", "override", "expected", "strict"),
    [
        ("aarch64-apple-darwin", "", "macosx_11_0_arm64", True),
        ("x86_64-apple-darwin", "", "macosx_10_9_x86_64", True),
        ("x86_64-apple-darwin", "", "macosx_10_9_x86_64", False),
        ("aarch64-apple-darwin", "macosx_10_9_universal2", None, True),
    ],
)
def test_wheel_narrows_macos_universal2_default(tmp_path, native_receipt, target, override, expected, strict):
    for filename in ("setup.py", "pyproject.toml", "README.md"):
        shutil.copy2(ROOT / filename, tmp_path)
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    package = tmp_path / "cobolscope"
    bin_dir = package / "bin"
    bin_dir.mkdir(parents=True)
    (package / "__init__.py").touch()
    (bin_dir / "cobol-rs").write_bytes(b"verified parser")
    receipt = json.loads(native_receipt.read_text())
    receipt["target"] = target
    receipt["strict_build"] = strict
    provenance = tmp_path / "build" / "provenance"
    provenance.mkdir(parents=True)
    (provenance / "native.json").write_text(json.dumps(receipt))
    env = dict(
        os.environ,
        COBOLSCOPE_STRICT_BUILD="1" if strict else "",
        COBOLSCOPE_RUST_TARGET=target,
        COBOLSCOPE_SKIP_NATIVE_BUILD="",
        COBOLSCOPE_WHEEL_PLAT=override,
    )
    # Emulate the tag produced by a universal2 Python while exercising the real build command.
    launcher = """
import runpy
import sys
from setuptools.command.bdist_wheel import bdist_wheel
bdist_wheel.get_tag = lambda self: ("cp313", "cp313", "macosx_10_9_universal2")
sys.argv = ["setup.py", "bdist_wheel"]
runpy.run_path("setup.py", run_name="__main__")
"""
    result = subprocess.run([sys.executable, "-c", launcher], cwd=tmp_path, env=env, capture_output=True, text=True)
    if expected is None:
        assert result.returncode != 0
        assert "Wheel platform tags" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert [wheel.name for wheel in (tmp_path / "dist").glob("*.whl")] == [f"cobolscope-0.1.0-py3-none-{expected}.whl"]


@pytest.mark.parametrize("members", [[], [(NATIVE_MEMBER, b"x"), (NATIVE_MEMBER + ".exe", b"x")]])
def test_wheel_requires_exactly_one_parser(make_wheel, native_receipt, members):
    with pytest.raises(ValueError, match="exactly one"):
        check_package(make_wheel(members), native_receipt)


def test_wheel_rejects_duplicate_zip_path(make_wheel, native_receipt):
    with pytest.warns(UserWarning, match="Duplicate name"):
        wheel = make_wheel([(NATIVE_MEMBER, b"verified parser"), (NATIVE_MEMBER, b"verified parser")])
    with pytest.raises(ValueError, match="exactly one"):
        check_package(wheel, native_receipt)


def test_strict_setup_packages_only_the_active_target(tmp_path, native_receipt):
    for filename in ("setup.py", "pyproject.toml", "README.md"):
        shutil.copy2(ROOT / filename, tmp_path)
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    package = tmp_path / "cobolscope"
    bin_dir = package / "bin"
    bin_dir.mkdir(parents=True)
    (package / "__init__.py").touch()
    (bin_dir / "cobol-rs").write_bytes(b"verified parser")
    (bin_dir / "cobol-rs.exe").write_bytes(b"other target")
    receipts = tmp_path / "build" / "provenance"
    receipts.mkdir(parents=True)
    shutil.copy2(native_receipt, receipts)
    env = dict(
        os.environ,
        COBOLSCOPE_STRICT_BUILD="1",
        COBOLSCOPE_RUST_TARGET="x86_64-unknown-linux-gnu",
        COBOLSCOPE_SKIP_NATIVE_BUILD="",
    )
    output = tmp_path / "installed"
    result = subprocess.run(
        [sys.executable, "setup.py", "build_py", "--build-lib", str(output)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert [entry.name for entry in (output / "cobolscope" / "bin").iterdir()] == ["cobol-rs"]
    assert (output / NATIVE_MEMBER).read_bytes() == b"verified parser"


@pytest.mark.parametrize(
    ("skip", "message"),
    [(True, "COBOLSCOPE_SKIP_NATIVE_BUILD"), (False, "Cannot read parser receipt")],
)
def test_strict_setup_rejects_unverified_build(tmp_path, skip, message):
    shutil.copy2(ROOT / "setup.py", tmp_path)
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    bin_dir = tmp_path / "cobolscope" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "cobol-rs").write_bytes(b"unverified parser")
    env = dict(os.environ, COBOLSCOPE_STRICT_BUILD="1", COBOLSCOPE_RUST_TARGET="x86_64-unknown-linux-gnu")
    env["COBOLSCOPE_SKIP_NATIVE_BUILD"] = "1" if skip else ""
    result = subprocess.run(
        [sys.executable, "setup.py", "build_py"], cwd=tmp_path, env=env, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert message in result.stderr

@pytest.mark.parametrize(
    ("load_command", "expected_error"),
    [
        ("cmd LC_BUILD_VERSION\n platform MACOS\n minos 11.0\n sdk 26.0", None),
        ("cmd LC_VERSION_MIN_MACOSX\n version 12.1\n sdk 26.0", "12.1.*macosx_11_0_arm64"),
        ("cmd LC_BUILD_VERSION\n platform MACOS\n minos 11.0.1\n sdk 26.0", "11.0.1.*macosx_11_0_arm64"),
        ("cmd LC_BUILD_VERSION\n platform IOS\n minos 11.0\n sdk 26.0", "macOS deployment target"),
    ],
)
def test_wheel_macos_deployment_target(make_wheel, native_receipt, monkeypatch, load_command, expected_error):
    receipt = json.loads(native_receipt.read_text())
    receipt["target"] = "aarch64-apple-darwin"
    native_receipt.write_text(json.dumps(receipt))
    wheel = make_wheel([(NATIVE_MEMBER, b"verified parser")], "macosx_11_0_arm64")

    def otool(command, **kwargs):
        assert command[:2] == ["otool", "-l"]
        assert Path(command[2]).read_bytes() == b"verified parser"
        return f"Load command 0\n {load_command}\n"

    monkeypatch.setattr(subprocess, "check_output", otool)
    if expected_error:
        with pytest.raises(ValueError, match=expected_error):
            check_package(wheel, native_receipt, check_macos_deployment=True)
    else:
        check_package(wheel, native_receipt, check_macos_deployment=True)
