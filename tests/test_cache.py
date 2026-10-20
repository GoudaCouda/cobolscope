"""
Unit tests for CobolScope content-addressed file hashing and caching subsystem.
"""

import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from cobolscope.cache import (
    CacheManager,
    compute_config_hash,
    compute_file_sha256,
    compute_string_sha256,
    resolve_copybook,
    scan_copybook_references,
)


class TestCacheSubsystem(unittest.TestCase):

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="cobolscope_cache_test_"))
        self.cache_dir = self.temp_dir / ".cache"
        self.cache_manager = CacheManager(cache_dir=self.cache_dir, enabled=True)

    def tearDown(self):
        if self.temp_dir.exists():
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_sha256_computation(self):
        """Verify SHA-256 computation on string and file matches standard hash."""
        sample_file = self.temp_dir / "sample.txt"
        content = "HELLO COBOL SCOPE"
        sample_file.write_text(content, encoding="utf-8")

        file_hash = compute_file_sha256(sample_file)
        str_hash = compute_string_sha256(content)
        self.assertEqual(file_hash, str_hash)

    def test_copybook_scanner(self):
        """Verify regex scanning of COPY and EXEC SQL INCLUDE statements."""
        sample_cobol = """
        IDENTIFICATION DIVISION.
        PROGRAM-ID. TESTPGM.
        DATA DIVISION.
        WORKING-STORAGE SECTION.
            COPY CUSTREC.
            COPY "ACCTINFO.CPY".
            COPY 'COMMON-DATA'.
            EXEC SQL
                INCLUDE DB2REC
            END-EXEC.
        """
        refs = scan_copybook_references(sample_cobol)
        self.assertIn("CUSTREC", refs)
        self.assertIn("ACCTINFO.CPY", refs)
        self.assertIn("COMMON-DATA", refs)
        self.assertIn("DB2REC", refs)
        self.assertEqual(len(refs), 4)

    def test_resolve_copybook(self):
        """Verify copybook file resolution across search directories and extensions."""
        copy_dir = self.temp_dir / "copybooks"
        copy_dir.mkdir()
        book_file = copy_dir / "CUSTREC.cpy"
        book_file.write_text("01 CUST-DATA PIC X(10).", encoding="utf-8")

        # Exact case with ext
        resolved = resolve_copybook("CUSTREC", [copy_dir], ["cpy", "cbl"])
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.resolve(), book_file.resolve())

        # Missing copybook returns None
        missing = resolve_copybook("UNKNOWN_BOOK", [copy_dir], ["cpy"])
        self.assertIsNone(missing)

    def test_config_hash_consistency(self):
        """Verify deterministic hashing of configuration dictionaries."""
        cfg1 = {"format": "FIXED", "ignore_syntax_errors": False, "copybook_dirs": ["/dirA", "/dirB"]}
        cfg2 = {"copybook_dirs": ["/dirA", "/dirB"], "format": "FIXED", "ignore_syntax_errors": False}
        cfg3 = {"format": "VARIABLE", "ignore_syntax_errors": False, "copybook_dirs": ["/dirA", "/dirB"]}

        hash1 = compute_config_hash(cfg1)
        hash2 = compute_config_hash(cfg2)
        hash3 = compute_config_hash(cfg3)

        self.assertEqual(hash1, hash2, "Identical configs in different key orders must produce identical hashes")
        self.assertNotEqual(hash1, hash3, "Different configs must produce different hashes")

    def test_cache_miss_store_and_hit(self):
        """Verify full lifecycle: miss -> store -> hit."""
        src_file = self.temp_dir / "PGM1.cbl"
        src_file.write_text("IDENTIFICATION DIVISION. PROGRAM-ID. PGM1.", encoding="utf-8")

        ir_file = self.temp_dir / "PGM1_ir.json"
        ir_content = {"programId": "PGM1", "paragraphs": []}
        ir_file.write_text(json.dumps(ir_content), encoding="utf-8")

        config = {"format": "FIXED", "ignore_syntax_errors": False}

        # 1. Initial lookup -> miss
        hit = self.cache_manager.get_cached_ir(src_file, config)
        self.assertIsNone(hit)

        # 2. Store IR in cache
        cached_cas = self.cache_manager.store_cached_ir(src_file, ir_file, config)
        self.assertIsNotNone(cached_cas)
        self.assertTrue(cached_cas.is_file())

        # 3. Subsequent lookup -> hit
        hit2 = self.cache_manager.get_cached_ir(src_file, config)
        self.assertIsNotNone(hit2)
        self.assertEqual(hit2.resolve(), cached_cas.resolve())

    def test_source_modification_invalidates_cache(self):
        """Verify modifying source file invalidates cache."""
        src_file = self.temp_dir / "PGM2.cbl"
        src_file.write_text("VERSION 1", encoding="utf-8")

        ir_file = self.temp_dir / "ir.json"
        ir_file.write_text(json.dumps({"version": 1}), encoding="utf-8")

        config = {"format": "FIXED"}
        self.cache_manager.store_cached_ir(src_file, ir_file, config)

        # Verify hit
        self.assertIsNotNone(self.cache_manager.get_cached_ir(src_file, config))

        # Modify source file
        time.sleep(0.05)  # Ensure mtime changes
        src_file.write_text("VERSION 2", encoding="utf-8")

        # Must miss after modification
        self.assertIsNone(self.cache_manager.get_cached_ir(src_file, config))

    def test_copybook_modification_invalidates_cache(self):
        """Verify modifying an included copybook invalidates the cache for the program."""
        copy_dir = self.temp_dir / "copy"
        copy_dir.mkdir()
        book = copy_dir / "HEADER.cpy"
        book.write_text("01 HEADER PIC X(5).", encoding="utf-8")

        src_file = self.temp_dir / "PGM3.cbl"
        src_file.write_text("IDENTIFICATION DIVISION. PROGRAM-ID. PGM3. COPY HEADER.", encoding="utf-8")

        ir_file = self.temp_dir / "ir.json"
        ir_file.write_text(json.dumps({"programId": "PGM3"}), encoding="utf-8")

        config = {"format": "FIXED", "copybook_dirs": [str(copy_dir)]}
        self.cache_manager.store_cached_ir(src_file, ir_file, config)

        # Hit while copybook unchanged
        self.assertIsNotNone(self.cache_manager.get_cached_ir(src_file, config))

        # Modify copybook
        time.sleep(0.05)
        book.write_text("01 HEADER PIC X(20).", encoding="utf-8")

        # Must miss after copybook modification
        self.assertIsNone(self.cache_manager.get_cached_ir(src_file, config))

    def test_clear_cache(self):
        """Verify clear_cache purges all cached CAS files and index."""
        src_file = self.temp_dir / "PGM4.cbl"
        src_file.write_text("PGM4", encoding="utf-8")
        ir_file = self.temp_dir / "ir4.json"
        ir_file.write_text(json.dumps({"programId": "PGM4"}), encoding="utf-8")

        config = {"format": "FIXED"}
        self.cache_manager.store_cached_ir(src_file, ir_file, config)
        self.assertIsNotNone(self.cache_manager.get_cached_ir(src_file, config))

        self.cache_manager.clear_cache()
        self.assertIsNone(self.cache_manager.get_cached_ir(src_file, config))
