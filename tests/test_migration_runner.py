import sys

import pytest

from tests.harness.migration_runner import measure, portal_facts
from tests.harness.migration_report import evaluate


def test_timeout(tmp_path):
    sample = measure([sys.executable, "-c", "import time; time.sleep(3)"], tmp_path, 0.05)
    assert sample["status"] == "timeout"
    assert not sample["verified"]


def test_missing_output(tmp_path):
    (tmp_path / "manifest.json").write_text('{"programs":[]}')
    with pytest.raises(ValueError):
        portal_facts(tmp_path, {"HELLO"})


def test_gate():
    samples = [dict(mode="paired", host="a", case="one", verified=True, reference=10, candidate=10)] * 30
    gate = dict(limit=1.05, metric="wall")
    assert evaluate(samples, gate) == "pass"
    assert evaluate(samples[:-1], gate) == "incomplete"
    assert evaluate(samples + [{"status": "timeout"}], gate) == "incomplete"
    for key, value in [("mode", "smoke"), ("host", "other"), ("reference", 0), ("verified", False)]:
        assert evaluate([dict(samples[0], **{key: value}), *samples[1:]], gate) == "incomplete"
    assert evaluate([dict(s, candidate=12) for s in samples], gate) == "fail"
    assert evaluate([dict(s, candidate=12) for s in samples], dict(gate, metric="throughput")) == "pass"
    assert evaluate(samples * 3, dict(gate, interactive=True)) == "incomplete"
    assert evaluate([dict(s, candidate=12) for s in samples[:5]], dict(gate, capacity=True, cap=11)) == "fail"
    spread = [dict(s, candidate=7 if i % 2 else 15) for i, s in enumerate(samples)]
    assert evaluate(spread, gate) == "inconclusive"


def test_archived_measurements_and_truncation(tmp_path):
    import json
    from pathlib import Path
    from tests.harness.migration_report import report

    for run in ["layout-c", "layout-d"]:
        directory = Path("docs/migration/evidence") / run
        result = report(directory, "baseline")["layout"]
        assert result["attempts"] == result["verified"] == 30
        assert result["artifact_bytes"]["median"] == 105550
    lines = (directory / "raw.jsonl").read_text().splitlines()
    raw = tmp_path / "raw.jsonl"
    raw.write_text("\n".join(lines[:-1]))
    with pytest.raises(ValueError, match="Missing"):
        report(tmp_path, "baseline")
    lines[1] = json.dumps(dict(json.loads(lines[1]), facts="changed"))
    raw.write_text("\n".join(lines))
    with pytest.raises(ValueError, match="Inconsistent"):
        report(tmp_path, "baseline")

    other = tmp_path / "layout-c"
    other.mkdir()
    (other / "raw.jsonl").write_bytes((directory / "raw.jsonl").read_bytes())
    with pytest.raises(ValueError, match="checksum"):
        report(other, "baseline")


def test_shared_copybook_edit_matches_fresh_parse(tmp_path):
    from cobolscope.cache import CacheManager
    from cobolscope.parser import parse

    cache = CacheManager(cache_dir=tmp_path / "cache", enabled=True)
    shared = tmp_path / "COMMONREC.cpy"
    shared.write_text("       01 SHARED-FIELD PIC X(5).\n", encoding="ascii")
    programs = {}
    for name in ("A", "B", "C"):
        source = tmp_path / f"{name}.cbl"
        declaration = "COPY COMMONREC." if name != "C" else "01 LOCAL-FIELD PIC X(5)."
        source.write_text(
            "       IDENTIFICATION DIVISION.\n"
            f"       PROGRAM-ID. TEST-{name}.\n"
            "       DATA DIVISION.\n       WORKING-STORAGE SECTION.\n"
            f"       {declaration}\n       PROCEDURE DIVISION.\n           GOBACK.\n",
            encoding="ascii",
        )
        programs[name] = source

    def read(manager):
        return {name: parse(path, copybook_dirs=[tmp_path], cache_manager=manager) for name, path in programs.items()}

    before = read(cache)
    assert read(cache) == before
    shared.write_text("       01 SHARED-FIELD PIC X(9).\n", encoding="ascii")
    after = read(cache)
    assert after == read(None)
    assert {name for name in before if before[name] != after[name]} == {"A", "B"}
    assert [after[name]["dataDictionary"]["workingStorageBytes"] for name in programs] == [9, 9, 5]


def test_corrected_archive_requires_distinct_reviewed_facts(tmp_path):
    import json
    from pathlib import Path

    from tests.harness.migration_report import report

    archive = Path("docs/migration/evidence/layout-corrected-1")
    assert set(report(archive, "corrected")["layout"].values()) == {"pass"}
    with pytest.raises(ValueError, match="mislabeled"):
        report(archive, "paired")

    lines = (archive / "raw.jsonl").read_text().splitlines()
    for side, other in [("reference", "candidate"), ("candidate", "reference")]:
        pair = json.loads(lines[0])
        pair[side]["facts"] = pair[other]["facts"]
        (tmp_path / "raw.jsonl").write_text("\n".join([json.dumps(pair), *lines[1:]]))
        with pytest.raises(ValueError, match="Incorrect result"):
            report(tmp_path, "corrected")
