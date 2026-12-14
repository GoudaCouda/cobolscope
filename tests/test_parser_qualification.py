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
    "override", [
        "COBOLSCOPE_SKIP_NATIVE_BUILD", "COBOLSCOPE_RUST_TARGET", "PYTEST_ADDOPTS", "PYTEST_PLUGINS",
        "CARGO_PROFILE_RELEASE_CODEGEN_UNITS", "RUSTFLAGS", "CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_LINKER",
    ]
)
def test_reject_test_or_target_override(monkeypatch, override):
    monkeypatch.setenv(override, "yes")
    with pytest.raises(ValueError, match=override):
        check_environment()

def test_qualification_rejects_cargo_home_config(tmp_path, monkeypatch):
    monkeypatch.setenv("CARGO_HOME", str(tmp_path))
    (tmp_path / "config").write_text("[build]\nrustflags = ['-Copt-level=0']\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Cargo configuration"):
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
    monkeypatch.setattr(qualify_parser, "RECEIPT", tmp_path / "native.json")
    monkeypatch.setenv("COBOLSCOPE_NATIVE_PARSER", "override")
    previous = tmp_path / "qualified.json"
    previous.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="COBOLSCOPE_NATIVE_PARSER"):
        qualify_parser.qualify()
    assert not previous.exists()

@pytest.fixture
def clean_checkout(tmp_path, monkeypatch):
    import subprocess

    from scripts import qualify_parser

    root = tmp_path / "checkout"
    root.mkdir()
    for args in [
        ["init", "--template="],
        ["config", "user.name", "test"],
        ["config", "user.email", "test@example.test"],
        ["commit", "--allow-empty", "-m", "fixture"],
    ]:
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    monkeypatch.setattr(qualify_parser, "ROOT", root)
    return root


def test_clean_revision_ignores_inherited_git_selection(clean_checkout, monkeypatch):
    from scripts.qualify_parser import clean_revision

    expected = clean_revision()
    monkeypatch.setenv("GIT_DIR", str(clean_checkout / "other.git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(clean_checkout.parent))
    monkeypatch.setenv("GIT_INDEX_FILE", str(clean_checkout / "other-index"))
    assert clean_revision() == expected


def test_clean_revision_requires_checkout_root(clean_checkout, monkeypatch):
    from scripts import qualify_parser

    nested = clean_checkout / "nested"
    nested.mkdir()
    monkeypatch.setattr(qualify_parser, "ROOT", nested)
    with pytest.raises(ValueError, match="checkout root"):
        qualify_parser.clean_revision()


@pytest.mark.parametrize("filename", ["conftest.py", "pytest.ini", "pytest.toml", "sitecustomize.py"])
def test_clean_revision_rejects_ignored_root_inputs(clean_checkout, filename):
    from scripts.qualify_parser import clean_revision

    info = clean_checkout / ".git" / "info"
    info.mkdir()
    (info / "exclude").write_text(f"/{filename}\n", encoding="utf-8")
    (clean_checkout / filename).touch()
    with pytest.raises(ValueError, match=filename):
        clean_revision()

def test_qualification_holds_both_artifact_locks(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from threading import Event

    from scripts import qualify_parser
    from scripts.parser_build import publish_artifacts

    native = tmp_path / "native.json"
    wasm = tmp_path / "wasm.json"
    for receipt in (native, wasm):
        receipt.write_bytes(b"original")
    monkeypatch.setattr(qualify_parser, "PROVENANCE", tmp_path)
    monkeypatch.setattr(qualify_parser, "RECEIPT", native)
    monkeypatch.setattr(qualify_parser, "clean_revision", lambda: "revision")

    roster = tmp_path / "cases.txt"
    roster.write_text("suite.case\n", encoding="utf-8")
    monkeypatch.setattr(qualify_parser, "ROSTER", roster)
    monkeypatch.setattr(qualify_parser, "_staged_evidence", lambda: {})

    def publish(receipt, started):
        started.set()
        with publish_artifacts(receipt):
            receipt.write_bytes(b"replacement")

    with ThreadPoolExecutor(max_workers=2) as executor:
        publications = []

        def run_suite(*args, **kwargs):
            for receipt in (native, wasm):
                started = Event()
                publications.append(executor.submit(publish, receipt, started))
                assert started.wait(timeout=5)
            for future in publications:
                with pytest.raises(TimeoutError):
                    future.result(timeout=0.1)
            assert native.read_bytes() == wasm.read_bytes() == b"original"
            raise ValueError("stop after simulated pytest run")

        monkeypatch.setattr(qualify_parser.subprocess, "run", run_suite)
        with pytest.raises(ValueError, match="stop after simulated pytest run"):
            qualify_parser.qualify()
        for future in publications:
            future.result(timeout=5)
    assert native.read_bytes() == wasm.read_bytes() == b"replacement"

def test_clean_revision_allows_ignored_build_and_package_outputs(clean_checkout):
    from scripts.qualify_parser import clean_revision

    expected = clean_revision()
    info = clean_checkout / ".git" / "info"
    info.mkdir()
    (info / "exclude").write_text("/build/\n/*.egg-info/\n", encoding="utf-8")
    build = clean_checkout / "build"
    build.mkdir()
    (build / "setup.py").touch()
    metadata = clean_checkout / "cobolscope.egg-info"
    metadata.mkdir()
    (metadata / "PKG-INFO").touch()
    assert clean_revision() == expected
