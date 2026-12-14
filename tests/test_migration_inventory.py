import json
import subprocess
from pathlib import Path

from cobolscope.cli import build_arg_parser

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "docs" / "migration" / "inventory.json"


def rows():
    return json.loads(INVENTORY.read_text(encoding="utf-8"))


def keys(kind):
    return {row["key"] for row in rows() if row["kind"] == kind}


def tracked_python_files():
    files = set()
    for options in ([], ["--others", "--exclude-standard"]):
        result = subprocess.check_output(
            ["git", "ls-files", "-z", *options, "--", "*.py"],
            cwd=ROOT,
            encoding="utf-8",
        )
        files.update(path for path in result.split("\0") if path)
    return files


def cli_options():
    return {
        option
        for action in build_arg_parser()._actions
        for option in action.option_strings
    }


def test_inventory_complete():
    assert keys("module") == set(tracked_python_files())
    assert keys("flag") == set(cli_options())
    assert {"dictionary", "graph", "portal", "portal-zip", "cache", "wasm"} <= keys("artifact")
    assert all(r["evidence"] and r["consumer"] for r in rows())


def test_inventory_rows_are_unique_and_have_all_fields():
    inventory = rows()
    assert len(inventory) == len({(row["kind"], row["key"]) for row in inventory})
    required = {"kind", "key", "owner", "consumer", "disposition", "evidence", "status"}
    assert all(required <= row.keys() and all(row[field] for field in required) for row in inventory)
