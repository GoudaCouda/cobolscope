"""Qualify the pinned parser from a clean Git checkout using real native and WASM runtimes."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from importlib.metadata import version
from pathlib import Path

if __package__:
    from .build_native import BIN_DIR, PIN, RECEIPT, ROOT, exe_name
    from .build_wasm import WASM_ARTIFACTS, WASM_OUT_DIR
    from .parser_build import check_cargo_environment, host_target, publication_lock, publish_artifacts, tool_version
    from .parser_receipt import SCHEMA_VERSION, WASM_TARGET, verify
    from .parser_source import git_environment, read_pin
else:
    from build_native import BIN_DIR, PIN, RECEIPT, ROOT, exe_name
    from build_wasm import WASM_ARTIFACTS, WASM_OUT_DIR
    from parser_build import check_cargo_environment, host_target, publication_lock, publish_artifacts, tool_version
    from parser_receipt import SCHEMA_VERSION, WASM_TARGET, verify
    from parser_source import git_environment, read_pin

PROVENANCE = ROOT / "build" / "provenance"
ROSTER = ROOT / "scripts" / "parser-qualification-cases.txt"
SUITES = (
    "tests/test_native_parser.py",
    "tests/test_gnucobol_parity.py",
    "tests/test_wasm_portal_e2e.py",
)
PRODUCT_INPUTS = (
    "cobolscope",
    "frontend",
    "rust",
    "Cargo.toml",
    "Cargo.lock",
    "scripts",
    "setup.py",
    "pyproject.toml",
    "poetry.lock",
)
ROOT_PYTEST_CONFIG = {
    "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "pyproject.toml", "setup.cfg", "tox.ini",
}
GENERATED_DIRS = (
    "cobolscope/bin/", "cobolscope/templates/assets/wasm/",
    "frontend/node_modules/", "tests/.cache/",
)
OVERRIDES = (
    "COBOLSCOPE_NATIVE_PARSER", "COBOLSCOPE_SKIP_NATIVE_BUILD", "COBOLSCOPE_RUST_TARGET",
    "COBOLSCOPE_WHEEL_PLAT", "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_DISABLE_PLUGIN_AUTOLOAD",
    "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD",
)


def check_environment() -> None:
    overrides = [name for name in OVERRIDES if os.environ.get(name)]
    if overrides:
        raise ValueError(f"Qualification forbids environment overrides: {', '.join(overrides)}")
    check_cargo_environment(Path.cwd())
    check_cargo_environment(ROOT / "build" / "parser")


def require_passes(report: Path, required: set[str]) -> None:
    """Require an exact set of passing pytest JUnit case identities."""
    root = ET.parse(report).getroot()
    if root.tag not in {"testsuites", "testsuite"}:
        raise ValueError("Expected a pytest JUnit testsuite")
    seen = set()
    for case in root.iter("testcase"):
        classname, name = case.get("classname"), case.get("name")
        if not classname or not name:
            raise ValueError("JUnit testcase missing classname or name")
        identity = f"{classname}.{name}"
        if identity in seen:
            raise ValueError(f"JUnit duplicate case: {identity}")
        seen.add(identity)
        for status in ("skipped", "failure", "error"):
            if case.find(status) is not None:
                raise ValueError(f"JUnit {status}: {identity}")
    if not seen:
        raise ValueError("JUnit report was empty")
    missing, unexpected = required - seen, seen - required
    if missing or unexpected:
        raise ValueError(f"JUnit roster mismatch, missing={sorted(missing)}, unexpected={sorted(unexpected)}")


def _git(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.check_output(
        ["git", "--no-replace-objects", *args], cwd=ROOT, input=data, env=git_environment(),
    )


def _untracked_root_inputs() -> list[str]:
    # Enumerate only direct children. A glob combined with Git's --directory
    # can report entire ignored trees even when their names do not match.
    candidates = {
        path.name for path in ROOT.iterdir()
        if path.suffix.lower() == ".py" or path.name.lower() in ROOT_PYTEST_CONFIG
    }
    if not candidates:
        return []
    tracked = _git(
        "ls-files", "--cached", "-z", "--", *(f":(top,literal){name}" for name in sorted(candidates)),
    )
    return sorted(candidates - set(os.fsdecode(tracked).split("\0")))


def _ignored_inputs() -> list[str]:
    ignored = _git(
        "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z",
        "--", "cobolscope/", "frontend/", "rust/", "scripts/", "tests/",
    ).split(b"\0")
    paths = [os.fsdecode(entry) for entry in ignored if entry]
    return [
        path for path in paths if not path.startswith(GENERATED_DIRS)
        and "/__pycache__/" not in path
        and not path.endswith(".pyc")
    ]


def clean_revision() -> str:
    """Require the checkout root and reject dirty or untracked qualification inputs."""
    top_level = Path(os.fsdecode(_git("rev-parse", "--show-toplevel").rstrip(b"\r\n")))
    if top_level.resolve() != ROOT.resolve():
        raise ValueError(f"Expected the qualification checkout root at {ROOT}, found {top_level}")
    status = _git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=none")
    if status:
        raise ValueError(f"Qualification requires a clean checkout: {os.fsdecode(status).replace(chr(0), ', ')}")
    ignored = _ignored_inputs() + _untracked_root_inputs()
    if ignored:
        raise ValueError(f"Qualification forbids ignored inputs: {', '.join(ignored)}")
    index = _git("ls-files", "-v", "-z").split(b"\0")
    if any(entry[:1].islower() or entry.startswith(b"S ") for entry in index):
        raise ValueError("Qualification forbids assume-unchanged and skip-worktree index entries")
    return _git("rev-parse", "HEAD").decode("ascii").strip()


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def product_fingerprint(revision: str) -> str:
    """Hash sorted path and SHA-256 pairs using committed blob bytes."""
    entries = {}
    for entry in _git("ls-tree", "-r", "-z", revision, "--", *PRODUCT_INPUTS).split(b"\0"):
        if entry:
            metadata, path = entry.split(b"\t", 1)
            mode, object_type, oid = metadata.split()
            if object_type != b"blob" or not mode.startswith(b"100"):
                raise ValueError(f"Unexpected product input type: {os.fsdecode(path)}")
            entries[path] = oid
    paths = sorted(entries)
    blobs = io.BytesIO(_git("cat-file", "--batch", data=b"\n".join(entries[path] for path in paths) + b"\n"))
    fingerprint = hashlib.sha256()
    for path in paths:
        oid, object_type, length = blobs.readline().split()
        if oid != entries[path] or object_type != b"blob":
            raise ValueError(f"Expected a Git blob: {os.fsdecode(path)}")
        contents = blobs.read(int(length))
        if len(contents) != int(length) or blobs.read(1) != b"\n":
            raise ValueError(f"Truncated Git blob: {os.fsdecode(path)}")
        fingerprint.update(path + b"\0" + _digest(contents).encode("ascii") + b"\n")
    return fingerprint.hexdigest()


def pin_digest(revision: str) -> str:
    return _digest(_git("show", f"{revision}:scripts/cobol-rs.rev"))


def _receipt(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _staged_evidence() -> dict:
    from cobolscope.assets import get_assets_dir
    from cobolscope.parser import find_native_parser

    native = find_native_parser()
    target = host_target()
    if native != BIN_DIR / exe_name(target):
        raise ValueError(f"Runtime selected an executable outside the expected staged path: {native}")
    if (get_assets_dir() / "wasm").resolve() != WASM_OUT_DIR:
        raise ValueError("Runtime selected a WASM directory outside the qualification checkout")
    wasm_receipt = PROVENANCE / "wasm.json"
    verify(RECEIPT, PIN, target, [native])
    wasm_files = [WASM_OUT_DIR / name for name in WASM_ARTIFACTS]
    if any(path.is_symlink() for path in wasm_files):
        raise ValueError("Staged WASM assets must be regular files")
    verify(wasm_receipt, PIN, WASM_TARGET, wasm_files)
    metadata = {"native": _receipt(RECEIPT), "wasm": _receipt(wasm_receipt)}
    if metadata["native"]["lock_sha256"] != metadata["wasm"]["lock_sha256"]:
        raise ValueError("Native and WASM Cargo.lock hashes differ")
    return {
        "parser_revision": read_pin(PIN),
        "lock_sha256": metadata["native"]["lock_sha256"],
        "receipt_sha256": {
            "native": _digest(RECEIPT.read_bytes()),
            "wasm": _digest(wasm_receipt.read_bytes()),
        },
        "artifact_sha256": {kind: record["files"] for kind, record in metadata.items()},
        "build_tools": {
            kind: {key: record[key] for key in ("target", "rustc", "cargo", "wasm_bindgen", "wasm_opt")}
            for kind, record in metadata.items()
        },
    }


def qualify() -> None:
    qualified = PROVENANCE / "qualified.json"
    report = PROVENANCE / "parser.xml"
    # Acquire native before WASM so readers and publishers share one lock order.
    with publish_artifacts(qualified), publication_lock(RECEIPT), publication_lock(PROVENANCE / "wasm.json"):
        report.unlink(missing_ok=True)
        check_environment()
        revision = clean_revision()
        staged = _staged_evidence()
        case_ids = ROSTER.read_text(encoding="utf-8").splitlines()
        required = set(case_ids)
        if not required or len(required) != len(case_ids):
            raise ValueError("Expected a nonempty roster with unique case identities")
        with tempfile.TemporaryDirectory(prefix="pytest-", dir=PROVENANCE) as directory:
            subprocess.run(
                [
                    sys.executable, "-m", "pytest", "-n", "0", "-rs", "-p", "no:cacheprovider",
                    "-c", str(ROOT / "pyproject.toml"), f"--confcutdir={ROOT}",
                    "-o", "junit_family=xunit1", f"--basetemp={Path(directory) / 'cases'}",
                    f"--junitxml={report}", *SUITES,
                ],
                cwd=ROOT, check=True,
            )
        require_passes(report, required)
        chromium = {
            prop.get("value") for prop in ET.parse(report).iter("property")
            if prop.get("name") == "chromium"
        }
        if len(chromium) != 1 or not all(chromium):
            raise ValueError("Expected a single Chromium version in the browser qualification report")
        if clean_revision() != revision or _staged_evidence() != staged:
            raise ValueError("Qualification inputs changed during the test run")
        evidence = {
            "schema_version": 1,
            "checkout_revision": revision,
            "product_sha256": product_fingerprint(revision),
            "pin_sha256": pin_digest(revision),
            "tools": {
                "python": platform.python_version(),
                "pytest": version("pytest"),
                "pytest-xdist": version("pytest-xdist"),
                "playwright": version("playwright"),
                "chromium": chromium.pop(),
                "node": tool_version(["node", "--version"]),
                "platform": platform.platform(),
            },
            **staged,
            "cases": sorted(required),
            "report_sha256": _digest(report.read_bytes()),
        }
        pending = qualified.with_suffix(".tmp")
        try:
            pending.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            pending.replace(qualified)
        finally:
            pending.unlink(missing_ok=True)
    print(f"Qualified {staged['parser_revision']} with {len(required)} cases: {qualified}")


def check_release(qualified_path: Path, receipts: list[Path]) -> None:
    """Check that the release builds and runtime qualification used the same pin and lock."""
    qualified = _receipt(qualified_path)
    pin = read_pin(PIN)
    revision = clean_revision()
    digest = pin_digest(revision)
    if (
        qualified.get("schema_version") != 1
        or qualified["checkout_revision"] != revision
        or qualified["parser_revision"] != pin
        or qualified["pin_sha256"] != digest
    ):
        raise ValueError("Qualification was generated from a different release checkout or pin")

    targets = set()
    for path in receipts:
        receipt = _receipt(path)
        if receipt.get("schema_version") != SCHEMA_VERSION or receipt.get("strict_build") is not True:
            raise ValueError(f"Release receipt must record a current strict build: {path}")
        if receipt["target"] != WASM_TARGET and path.with_name("pin.sha256").read_text().strip() != digest:
            raise ValueError(f"Release checkout uses a different pin digest: {path}")
        if receipt["source"]["sha"] != pin or receipt["lock_sha256"] != qualified["lock_sha256"]:
            raise ValueError(f"Release receipt uses a different pin or Cargo.lock: {path}")
        if receipt["target"] in targets:
            raise ValueError(f"Duplicate release target: {receipt['target']}")
        targets.add(receipt["target"])
        if receipt["target"] == WASM_TARGET and _digest(path.read_bytes()) != qualified["receipt_sha256"]["wasm"]:
            raise ValueError("Release WASM receipt differs from the browser-qualified receipt")
    expected = {WASM_TARGET, "x86_64-unknown-linux-musl", "x86_64-pc-windows-msvc", "aarch64-apple-darwin"}
    if targets != expected:
        raise ValueError(f"Unexpected release target set: {sorted(targets)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-release", type=Path, metavar="QUALIFIED_JSON")
    mode.add_argument("--pin-digest", action="store_true", help="Print the pin digest from a clean checkout.")
    parser.add_argument("receipts", type=Path, nargs="*")
    args = parser.parse_args()
    try:
        if args.check_release is not None:
            check_release(args.check_release, args.receipts)
        elif args.receipts:
            parser.error("receipts require --check-release")
        elif args.pin_digest:
            print(pin_digest(clean_revision()))
        else:
            qualify()
    except (OSError, ValueError, KeyError, ET.ParseError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    # Direct script execution otherwise puts scripts/ ahead of this checkout.
    sys.path.insert(0, str(ROOT))
    main()
