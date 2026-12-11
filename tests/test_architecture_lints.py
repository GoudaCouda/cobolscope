"""
Executable architectural and boundary lints replacing prose rules.

Enforces:
- Production runtime (`cobolscope/`) remains free of test harnesses, test
  imports, GnuCOBOL (`cobc`) oracle invocations, and COBOL test fixtures.
- Verification oracles (`asg_auditor.py`, `call_graph_validator.py`,
  `gnucobol_runner.py`, `invariants.py`) reside strictly under `tests/harness/`.
- Synthetic test fixtures (`TEST-*.cbl`, `*.listing.txt`) reside under `tests/fixtures/`.
- `cobolscope/models` is a package (no stale `cobolscope/models.py`) and Java
  ProLeap extractors + ASG auditor remain present.
"""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PROD_DIR = REPO_ROOT / "cobolscope"
TESTS_DIR = REPO_ROOT / "tests"
HARNESS_DIR = TESTS_DIR / "harness"
FIXTURES_DIR = TESTS_DIR / "fixtures"
EXAMPLES_DIR = REPO_ROOT / "examples"

FORBIDDEN_PROD_IMPORTS = {"tests", "pytest", "unittest"}
FORBIDDEN_PROD_FILENAMES = {
    "asg_auditor.py",
    "call_graph_validator.py",
    "gnucobol_runner.py",
    "invariants.py",
}
REQUIRED_HARNESS_FILES = {
    "asg_auditor.py",
    "call_graph_validator.py",
    "gnucobol_runner.py",
    "invariants.py",
    "test_cache.py",
}


def _iter_python_files(root: Path) -> list[Path]:
    return [
        p
        for p in root.rglob("*.py")
        if "__pycache__" not in p.parts and not p.name.startswith(".")
    ]


def test_production_runtime_has_no_test_pollution() -> None:
    violations: list[str] = []

    for py_file in _iter_python_files(PROD_DIR):
        rel = py_file.relative_to(REPO_ROOT).as_posix()
        if py_file.name.startswith("test_") or py_file.name in FORBIDDEN_PROD_FILENAMES:
            violations.append(f"Forbidden test/harness file in production: {rel}")

        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_PROD_IMPORTS:
                        violations.append(f"{rel}:{node.lineno} imports '{alias.name}'")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in FORBIDDEN_PROD_IMPORTS:
                    violations.append(f"{rel}:{node.lineno} imports from '{node.module}'")

        if "cobc" in source and (
            '"cobc"' in source or "'cobc'" in source or "cobc -" in source
        ):
            violations.append(f"{rel} references GnuCOBOL 'cobc' binary")

    assert not violations, "Production runtime boundary violations:\n" + "\n".join(violations)


def test_harness_modules_reside_in_tests_harness() -> None:
    missing = [
        name for name in sorted(REQUIRED_HARNESS_FILES) if not (HARNESS_DIR / name).is_file()
    ]
    assert not missing, f"Missing required harness modules in tests/harness/: {missing}"

    stray = [
        name
        for name in sorted(FORBIDDEN_PROD_FILENAMES)
        if (TESTS_DIR / name).exists() or (PROD_DIR / name).exists()
    ]
    assert not stray, f"Harness modules found outside tests/harness/: {stray}"


def test_fixtures_reside_in_tests_fixtures() -> None:
    prod_fixtures = [
        p.relative_to(REPO_ROOT).as_posix()
        for p in PROD_DIR.rglob("*")
        if p.is_file() and p.suffix.lower() in {".cbl", ".cob", ".cpy"}
    ]
    assert not prod_fixtures, f"COBOL fixture files found in cobolscope/: {prod_fixtures}"

    assert (FIXTURES_DIR / "TEST-DATA-DICT.cbl").is_file()
    assert (FIXTURES_DIR / "TEST-GRAPH-EDGE-CASES.cbl").is_file()

    if EXAMPLES_DIR.exists():
        bad_examples = [
            p.relative_to(REPO_ROOT).as_posix()
            for p in EXAMPLES_DIR.rglob("TEST-*.cbl")
        ]
        assert not bad_examples, f"Synthetic TEST-* fixtures found in examples/: {bad_examples}"


def test_models_package_and_proleap_extractors_present() -> None:
    assert (PROD_DIR / "models").is_dir(), "cobolscope/models/ package must exist"
    assert not (PROD_DIR / "models.py").exists(), "Stale cobolscope/models.py must not exist"

    required_java = [
        REPO_ROOT / "java" / "IrModel.java",
        REPO_ROOT / "java" / "DataDivisionExtractor.java",
        REPO_ROOT / "java" / "ProcedureDivisionExtractor.java",
        REPO_ROOT / "java" / "StatementMapper.java",
        REPO_ROOT / "java" / "AsgSemanticAuditor.java",
    ]
    missing_java = [p.relative_to(REPO_ROOT).as_posix() for p in required_java if not p.is_file()]
    assert not missing_java, f"Missing Java ProLeap extractor files: {missing_java}"


def test_ruff_f821_undefined_names_clean() -> None:
    ruff_bin = shutil.which("ruff")
    if ruff_bin is None:
        return
    proc = subprocess.run(
        [ruff_bin, "check", "cobolscope", "tests", "--select", "F821"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"ruff F821 failed:\n{proc.stdout}\n{proc.stderr}"


def test_no_duplicate_data_division_traversal_in_program_model() -> None:
    """Enforces reuse of ProgramModel.iter_fields() instead of duplicating 4-section traversal."""
    prog_file = PROD_DIR / "models" / "program.py"
    tree = ast.parse(prog_file.read_text(encoding="utf-8"), filename=str(prog_file))
    section_attrs = {
        "file_section",
        "working_storage_section",
        "local_storage_section",
        "linkage_section",
    }
    allowed_methods = {"_rebuild_indices", "_build_memory_alias_index", "iter_fields"}
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "ProgramModel":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name not in allowed_methods:
                    used = {
                        sub.attr
                        for sub in ast.walk(item)
                        if isinstance(sub, ast.Attribute) and sub.attr in section_attrs
                    }
                    if len(used) >= 3:
                        violations.append(
                            f"ProgramModel.{item.name} accesses {sorted(used)} directly; reuse self.iter_fields()"
                        )

    assert not violations, "\n".join(violations)
