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
