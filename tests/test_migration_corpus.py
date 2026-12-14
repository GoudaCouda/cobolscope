from pathlib import Path

import pytest

from tests.harness.migration_corpus import digest, generate, validate_split


def test_family_overlap():
    for other in [("bank", "different"), ("alias", "a")]:
        with pytest.raises(ValueError, match="overlap"):
            validate_split({"development": [("bank", "a")], "holdout": [other]})


def test_reproduction_and_content_mutation(tmp_path):
    def snapshot(directory: Path, seed: int):
        generate(100, seed, directory)
        return {file.relative_to(directory): digest(file) for file in directory.rglob("*") if file.is_file()}

    a = snapshot(tmp_path / "a", 1729)
    assert len([f for f in a if f.suffix == ".cbl"]) == 100
    assert a == snapshot(tmp_path / "b", 1729)
    assert a != snapshot(tmp_path / "c", 1730)
    copy = next((tmp_path / "a").rglob("*.cpy"))
    copy.write_bytes(copy.read_bytes() + b"\n")
    assert digest(copy) != a[copy.relative_to(tmp_path / "a")]


def test_real_manifest():
    import json

    data = json.loads(Path("docs/migration/workloads.json").read_text())
    assert data["bank"]["counts"] == [31, 42]
    assert data["nist"]["counts"] == [459, 51]
    assert len(data["jcl"]) == 4
    assert set(data["bank"]["rejected"]) == set(
        "BANKDATA BNK1CCA BNK1CCS BNK1CRA BNK1DAC BNK1DCS BNK1TFN BNK1UAC BNKMENU CRECUST".split()
    )
    for group in ("bank", "nist"):
        assert len(data[group]["accepted"]) + len(data[group]["rejected"]) == data[group]["counts"][0]
