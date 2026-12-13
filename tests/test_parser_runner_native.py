"""
tests/test_parser_runner_native.py
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Unit tests for native cobol-rs binary discovery, environment overrides, and CLI options.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from cobolscope.cli import parse_args
from cobolscope.parser.runner import VALID_FORMATS, find_native_parser
from cobolscope.pipeline.models import PipelineConfig


def test_find_native_parser_resolves_bundled_or_staged_binary() -> None:
    exe = find_native_parser()
    assert exe.is_file()
    assert exe.stem in {"cobol-rs", "cobolscope-parser"}


def test_find_native_parser_prefers_explicit_and_env(tmp_path: Path, monkeypatch) -> None:
    explicit = tmp_path / "custom-cobol-rs.exe"
    explicit.write_text("", encoding="utf-8")
    env_bin = tmp_path / "env-cobol-rs.exe"
    env_bin.write_text("", encoding="utf-8")

    monkeypatch.setenv("COBOLSCOPE_NATIVE_PARSER", str(env_bin))
    assert find_native_parser(explicit) == explicit.resolve()
    assert find_native_parser() == env_bin.resolve()

    monkeypatch.setenv("COBOLSCOPE_NATIVE_PARSER", str(tmp_path / "missing.exe"))
    with pytest.raises(FileNotFoundError):
        find_native_parser()


def test_find_native_parser_raises_when_unavailable(monkeypatch) -> None:
    monkeypatch.delenv("COBOLSCOPE_NATIVE_PARSER", raising=False)
    with patch("cobolscope.parser.runner.shutil.which", return_value=None), patch(
        "pathlib.Path.is_file", return_value=False
    ):
        with pytest.raises(FileNotFoundError, match="cobol-rs"):
            find_native_parser()


def test_cli_native_parser_flag_wires_pipeline_config(tmp_path: Path) -> None:
    custom_bin = tmp_path / "cobol-rs"
    args = parse_args(["dummy.cbl", "--native-parser", str(custom_bin)])
    assert args.native_parser == str(custom_bin)
    cfg = PipelineConfig.from_args(args)
    assert cfg.native_parser == str(custom_bin)
    assert VALID_FORMATS == ("FIXED", "TANDEM", "VARIABLE")
