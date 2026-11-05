"""
tests/test_parser_runner_jvm.py
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Unit tests for JVM configuration, memory tuning defaults, and JFR profiling hooks.
"""

import os
from pathlib import Path
import unittest
from unittest.mock import patch, MagicMock

from cobolscope.parser.runner import (
    DEFAULT_JAVA_ARGS,
    resolve_java_args,
    build_jfr_args,
)
from cobolscope.pipeline.models import PipelineConfig
from cobolscope.cli import build_arg_parser, parse_args


class TestParserRunnerJvmConfiguration(unittest.TestCase):
    """Validates default JVM memory tuning and JFR recording hooks."""

    def test_default_java_args_contain_memory_tuning(self):
        """Default arguments must configure heap sizing and G1GC."""
        self.assertIn("-Xms2g", DEFAULT_JAVA_ARGS)
        self.assertIn("-Xmx4g", DEFAULT_JAVA_ARGS)
        self.assertIn("-XX:+UseG1GC", DEFAULT_JAVA_ARGS)

    def test_resolve_java_args_default(self):
        """When no extra args or env var are set, returns default tuned JVM args."""
        with patch.dict(os.environ, {}, clear=True):
            args = resolve_java_args(None)
            self.assertEqual(args, DEFAULT_JAVA_ARGS)

    def test_resolve_java_args_with_custom_list(self):
        """Custom extra_java_args should append to or override defaults."""
        custom = ["-Xms4g", "-Xmx8g", "-Dcustom.prop=true"]
        args = resolve_java_args(custom)
        for c in custom:
            self.assertIn(c, args)

    def test_resolve_java_args_with_env_var(self):
        """COBOLSCOPE_JAVA_ARGS env var should be parsed and respected."""
        with patch.dict(os.environ, {"COBOLSCOPE_JAVA_ARGS": "-Xmx6g -XX:+UseZGC"}):
            args = resolve_java_args(None)
            self.assertIn("-Xmx6g", args)
            self.assertIn("-XX:+UseZGC", args)

    def test_build_jfr_args(self):
        """Constructs valid Java Flight Recorder startup argument."""
        jfr_path = Path("output/profile.jfr")
        jfr_args = build_jfr_args(jfr_path)
        expected = f"-XX:StartFlightRecording=filename={jfr_path.resolve()},settings=profile"
        self.assertEqual(jfr_args, [expected])

    def test_build_jfr_args_none(self):
        """Returns empty list when profile_jfr is None."""
        self.assertEqual(build_jfr_args(None), [])

    def test_cli_parser_java_options_and_profile_jfr(self):
        """CLI parser must accept --java-opt and --profile-jfr arguments."""
        args = parse_args([
            "dummy.cbl",
            "--java-opt", "-Xmx8g",
            "--java-opt", "-XX:+UseParallelGC",
            "--profile-jfr", "my_profile.jfr",
        ])
        self.assertEqual(args.java_opts, ["-Xmx8g", "-XX:+UseParallelGC"])
        self.assertEqual(args.profile_jfr, "my_profile.jfr")

        # Test PipelineConfig conversion
        cfg = PipelineConfig.from_args(args)
        self.assertIn("-Xmx8g", cfg.java_args)
        self.assertIn("-XX:+UseParallelGC", cfg.java_args)
        self.assertEqual(cfg.profile_jfr, "my_profile.jfr")


if __name__ == "__main__":
    unittest.main()
