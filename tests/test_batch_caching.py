"""
Integration tests for batch processing caching and incremental ProLeap execution.
"""

import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from cobolscope.batch.runner import run_batch_directory

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"
BANK_COBOL = FIXTURES_DIR / "bank_of_z" / "cobol"
BANK_COPY = FIXTURES_DIR / "bank_of_z" / "copy"


class MockArgs:
    """Mock CLI arguments container for batch runner tests."""
    def __init__(self, **kwargs):
        self.output = kwargs.get("output", None)
        self.format = kwargs.get("format", "FIXED")
        self.copybook_dirs = kwargs.get("copybook_dirs", [BANK_COPY])
        self.copybook_exts = kwargs.get("copybook_exts", ["cpy", "cbl"])
        self.ignore_syntax_errors = kwargs.get("ignore_syntax_errors", True)
        self.cache_dir = kwargs.get("cache_dir", None)
        self.no_cache = kwargs.get("no_cache", False)
        self.clear_cache = kwargs.get("clear_cache", False)
        self.generate_graph = kwargs.get("generate_graph", False)
        self.generate_dictionary = kwargs.get("generate_dictionary", False)
        self.generate_reachability = kwargs.get("generate_reachability", False)
        self.save_transitions = kwargs.get("save_transitions", None)
        self.cfg_target = kwargs.get("cfg_target", None)
        self.asset_mode = kwargs.get("asset_mode", "inline")
        self.jar = kwargs.get("jar", None)
        self.runner_cp = kwargs.get("runner_cp", None)
        self.java_exe = kwargs.get("java_exe", "java")
        self.java_args = kwargs.get("java_args", None)


class TestBatchCaching(unittest.TestCase):

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="cobolscope_batch_caching_"))
        # Create a mini fixture folder with 2 COBOL programs
        self.src_dir = self.temp_dir / "src"
        self.src_dir.mkdir()
        shutil.copy(BANK_COBOL / "INQCUST.cbl", self.src_dir / "INQCUST.cbl")
        shutil.copy(BANK_COBOL / "UPDACC.cbl", self.src_dir / "UPDACC.cbl")

        self.out_dir = self.temp_dir / "output"
        self.cache_dir = self.temp_dir / ".cache"

    def tearDown(self):
        if self.temp_dir.exists():
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_cold_and_warm_batch_runs(self):
        """Verify cold run parses with Java and warm run hits 100% cache bypassing Java."""
        logs = []
        log_cb = lambda msg: logs.append(msg)

        args = MockArgs(
            output=str(self.out_dir),
            cache_dir=str(self.cache_dir),
            generate_dictionary=True,
        )

        # 1. Cold Run
        ret1 = run_batch_directory(
            input_path=self.src_dir,
            args=args,
            log_info=log_cb,
        )
        self.assertEqual(ret1, 0)
        self.assertTrue((self.out_dir / "ir" / "INQCUST.json").exists())
        self.assertTrue((self.out_dir / "ir" / "UPDACC.json").exists())
        self.assertTrue(any("Java batch parsing completed" in line for line in logs))

        # Check cache directory got populated
        self.assertTrue((self.cache_dir / "cache_index.json").exists())
        self.assertTrue((self.cache_dir / "ir").exists())

        # 2. Warm Run
        logs.clear()
        ret2 = run_batch_directory(
            input_path=self.src_dir,
            args=args,
            log_info=log_cb,
        )
        self.assertEqual(ret2, 0)
        # Verify warm run bypassed Java parse
        self.assertTrue(any("All 2 COBOL sources up-to-date in cache" in line for line in logs))
        self.assertFalse(any("Java batch parsing completed" in line for line in logs))

    def test_incremental_dirty_file_parsing(self):
        """Verify modifying only 1 file results in parsing only that 1 file."""
        logs = []
        log_cb = lambda msg: logs.append(msg)

        args = MockArgs(
            output=str(self.out_dir),
            cache_dir=str(self.cache_dir),
        )

        # Initial cold run
        run_batch_directory(input_path=self.src_dir, args=args, log_info=log_cb)

        # Modify only UPDACC.cbl
        time.sleep(0.05)
        updacc_path = self.src_dir / "UPDACC.cbl"
        updacc_text = updacc_path.read_text(encoding="utf-8")
        updacc_path.write_text(updacc_text + "\n      * COMMENT MODIFICATION\n", encoding="utf-8")

        logs.clear()
        ret = run_batch_directory(input_path=self.src_dir, args=args, log_info=log_cb)
        self.assertEqual(ret, 0)

        # Verify incremental parse parsed only 1 file and had 1 cache hit
        self.assertTrue(any("Incremental parse: 1 modified/new files, 1 cache hits" in line for line in logs))
