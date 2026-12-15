"""Untimed native dictionary differential. Never alters benchmark fingerprints."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.harness.migration_corpus import REFERENCE
from tests.harness.migration_runner import BANK, FIXTURES, LAYOUT, dictionary_facts

PROBES = Path("tests/grammar_probe/fixtures")
CASES = [
    (FIXTURES, FIXTURES, "TEST-COMPLEX-LAYOUT TEST-DATA-DICT TEST-GRAPH-EDGE-CASES"),
    (PROBES, PROBES, "NATIVE-ALIASES NATIVE-SLICE QUALIFIED-FLOW COPY-TREE COPY-FORMS SECTION-DISPATCH"),
    (BANK / "cobol", BANK / "copy", "GETCOMPY GETSCODE CRDTAGY1 INQACC XFRFUN"),
]


def expected_dictionary(path, source):
    """Apply only the independently checked STAGE2-002 differences to reference rows."""
    data = json.loads(path.read_bytes())
    copy_sites = {"GETCOMPY": 31, "GETSCODE": 33, "INQACC": 199, "XFRFUN": 265}
    for field in data["fields"]:
        if field["source_file"] == source.name:
            field["is_from_copybook"] = False
        elif source.stem in copy_sites and field["source_file"] == source.with_suffix(".cpy").name:
            field.update(is_from_copybook=True, copy_line=copy_sites[source.stem])
        if field["usage"] in {"COMP_1", "COMP_2", "COMP_3"}:
            field["fm_type"] = "PD" if field["usage"] == "COMP_3" else "FP"
    return data


def compare(candidate, source, include):
    with TemporaryDirectory() as folder:
        old, new = (Path(folder) / name for name in ("reference.json", "native.json"))
        args = [REFERENCE / source, "--dict", "--dict-format", "json", "--no-cache", "-I", REFERENCE / include, "-o"]
        subprocess.run([sys.executable, "-m", "cobolscope.cli", *args, old], cwd=REFERENCE, check=True)
        subprocess.run([candidate, *args, new], cwd=REFERENCE, check=True)
        actual = dictionary_facts(new) if source == LAYOUT else json.loads(new.read_bytes())
        if actual != expected_dictionary(old, source):
            raise ValueError(f"Unexpected dictionary difference for {source}")
        print(f"{source.name} matched {len(actual['fields'])} fields")


if __name__ == "__main__":
    for directory, include, names in CASES:
        for name in names.split():
            compare(Path(sys.argv[1]).resolve(), directory / f"{name}.cbl", include)
