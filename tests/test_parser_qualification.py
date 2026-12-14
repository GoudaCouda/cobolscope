from pathlib import Path

import pytest

from scripts.qualify_parser import check_environment, require_passes


@pytest.fixture
def skipped_report(tmp_path: Path) -> Path:
    report = tmp_path / "parser.xml"
    report.write_text(
        '<testsuite><testcase classname="suite" name="test_browser"><skipped/></testcase></testsuite>',
        encoding="utf-8",
    )
    return report


def test_skipped_case(skipped_report):
    with pytest.raises(ValueError, match="skipped"):
        require_passes(skipped_report, {"suite.test_browser"})


def test_override(monkeypatch):
    monkeypatch.setenv("COBOLSCOPE_NATIVE_PARSER", "other")
    with pytest.raises(ValueError, match="COBOLSCOPE_NATIVE_PARSER"):
        check_environment()

@pytest.mark.parametrize(
    ("xml", "message"),
    [
        ("<testsuite/>", "empty"),
        ('<testsuite><testcase classname="suite" name="other"/></testsuite>', "missing"),
        (
            '<testsuite><testcase classname="suite" name="test_browser"/>'
            '<testcase classname="suite" name="test_browser"/></testsuite>',
            "duplicate",
        ),
        ('<testsuite><testcase classname="suite" name="test_browser"><failure/></testcase></testsuite>', "failure"),
        ('<testsuite><testcase classname="suite" name="test_browser"><error/></testcase></testsuite>', "error"),
        (
            '<testsuites><testsuite><testcase classname="suite" name="test_browser"/>'
            '<testcase classname="suite" name="extra"/></testsuite></testsuites>',
            "unexpected",
        ),
        ('<testsuite><testcase name="test_browser"/></testsuite>', "classname"),
    ],
)
def test_reject_invalid_junit_cases(tmp_path, xml, message):
    report = tmp_path / "parser.xml"
    report.write_text(xml, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        require_passes(report, {"suite.test_browser"})


def test_require_passes_accepts_exact_roster(tmp_path):
    report = tmp_path / "parser.xml"
    report.write_text(
        '<testsuites><testsuite><testcase classname="suite" name="test_browser"/>'
        '<testcase classname="suite" name="test_native"/></testsuite></testsuites>',
        encoding="utf-8",
    )
    require_passes(report, {"suite.test_native", "suite.test_browser"})


@pytest.mark.parametrize(
    "override", ["COBOLSCOPE_SKIP_NATIVE_BUILD", "COBOLSCOPE_RUST_TARGET", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"]
)
def test_reject_test_or_target_override(monkeypatch, override):
    monkeypatch.setenv(override, "yes")
    with pytest.raises(ValueError, match=override):
        check_environment()

def test_product_fingerprint_uses_committed_product_blobs_only(tmp_path, monkeypatch):
    import hashlib
    import subprocess

    from scripts import qualify_parser

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    monkeypatch.setattr(qualify_parser, "ROOT", tmp_path)
    git("init", "--template=")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.test")
    git("config", "core.autocrlf", "false")
    (tmp_path / "setup.py").write_bytes(b"pass\n")
    (tmp_path / "README.md").write_bytes(b"docs\n")
    git("add", ".")
    git("commit", "-m", "fixture")
    revision = qualify_parser.clean_revision()
    setup_hash = hashlib.sha256(b"pass\n").hexdigest().encode("ascii")
    expected = hashlib.sha256(b"setup.py\0" + setup_hash + b"\n").hexdigest()
    assert qualify_parser.product_fingerprint(revision) == expected

    (tmp_path / "README.md").write_bytes(b"changed docs\n")
    git("add", "README.md")
    git("commit", "-m", "change docs")
    assert qualify_parser.product_fingerprint(qualify_parser.clean_revision()) == expected

    (tmp_path / "setup.py").write_bytes(b"changed\n")
    with pytest.raises(ValueError, match="clean checkout"):
        qualify_parser.clean_revision()
    (tmp_path / "setup.py").write_bytes(b"pass\n")
    (tmp_path / "extra.py").touch()
    with pytest.raises(ValueError, match="extra.py"):
        qualify_parser.clean_revision()

    (tmp_path / "extra.py").unlink()
    (tmp_path / ".git" / "info").mkdir(exist_ok=True)
    (tmp_path / ".git" / "info" / "exclude").write_text("/cobolscope/*.py\n", encoding="utf-8")
    package = tmp_path / "cobolscope"
    package.mkdir()
    (package / "hidden.py").touch()
    with pytest.raises(ValueError, match="hidden.py"):
        qualify_parser.clean_revision()

def test_qualification_removes_stale_success_before_override_check(tmp_path, monkeypatch):
    from scripts import qualify_parser

    monkeypatch.setattr(qualify_parser, "PROVENANCE", tmp_path)
    monkeypatch.setenv("COBOLSCOPE_NATIVE_PARSER", "override")
    previous = tmp_path / "qualified.json"
    previous.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="COBOLSCOPE_NATIVE_PARSER"):
        qualify_parser.qualify()
    assert not previous.exists()
