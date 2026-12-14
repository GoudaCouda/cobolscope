"""Freeze actual inputs and outcomes of the qualified Python reference."""
import argparse
import hashlib
import json
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.test_nist_suite import sanitize_nist_lines

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "build/ref-1a"
HOLDOUT = "81a9d3c3f052993a083b6b7327807c8fda10996deb6f791176db2a5c2db0d906"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_split(manifest: dict) -> None:
    for col in (0, 1):
        if {r[col] for r in manifest["development"]} & {r[col] for r in manifest["holdout"]}:
            raise ValueError("family or content overlap")


def generate(size: int, seed: int, dest: Path) -> None:
    """Unique identifiers in a portfolio. Reuse locally scoped names across teams."""
    rng = random.Random(seed)
    dest.mkdir(parents=True, exist_ok=False)
    (dest / "SHARED.cpy").write_bytes(b"       01 SHARED-VALUE PIC X(5).\n")
    expected = {}
    for i in range(size):
        first = i // 50 * 50
        team = range(first, min(size, first + 50))
        name = f"P{i:07}"
        calls = rng.sample(team, rng.randrange(min(5, len(team)) + 1))
        if i - first < 2 and len(team) > 1:
            calls = sorted(set(calls) | {first + 1 - (i - first)})
        widths = [rng.randint(1, 60) for _ in range(rng.randint(2, 12))]
        record = {"calls": [f"P{j:07}" for j in calls], "widths": widths, "shared": i % 3 != 2}
        lines = ["IDENTIFICATION DIVISION.", f"PROGRAM-ID. {name}.",
                 "DATA DIVISION.", "WORKING-STORAGE SECTION."]
        if record["shared"]:
            lines.append("COPY SHARED.")
        lines.extend(f"01 F{j} PIC X({n})." for j, n in enumerate(widths))
        lines += ["PROCEDURE DIVISION.", "MAIN."]
        lines.extend(f"    CALL '{callee}'." for callee in record["calls"])
        lines += ["    GOBACK.", f"END PROGRAM {name}."]
        (dest / f"{name}.cbl").write_bytes("".join(f"       {line}\n" for line in lines).encode("ascii"))
        expected[name] = record
    (dest.parent / f"{dest.name}.expected.json").write_text(json.dumps(expected), encoding="utf-8")


def reference(root: Path, qualification: Path) -> dict:
    """Resolve imports in the clean checkout, independent of installed packages."""
    probe = """
import json
from scripts import qualify_parser as q
q.check_environment()
rev = q.clean_revision()
print(json.dumps(dict(q._staged_evidence(), checkout_revision=rev, product_sha256=q.product_fingerprint(rev))))
"""
    live = json.loads(subprocess.check_output([sys.executable, "-c", probe], cwd=root))
    saved = json.loads(qualification.read_bytes())
    if any(saved[k] != v for k, v in live.items()) or saved["report_sha256"] != digest(qualification.with_name("parser.xml")):
        raise ValueError("reference changed since qualification")
    from scripts.qualify_parser import require_passes
    require_passes(qualification.with_name("parser.xml"),
                   set((root / "scripts/parser-qualification-cases.txt").read_text().splitlines()))
    return saved


def freeze(root: Path, qualification: Path) -> dict:
    evidence = reference(root, qualification)
    parser = root / "cobolscope/bin" / next(iter(evidence["artifact_sha256"]["native"]))
    tests = root / "tests"
    bank = tests / "fixtures/bank_of_z"
    nist = tests / "nistcobol85/src"
    hello = tests / "grammar_probe/fixtures/HELLO.cbl"
    layout = tests / "fixtures/TEST-COMPLEX-LAYOUT.cbl"
    jcl = sorted((tests / "fixtures/jcl").glob("*.jcl"))
    paths = [hello, layout, *jcl, root / "poetry.lock", root / "frontend/package-lock.json"]
    accepted = []
    result = {"reference": evidence, "jcl": [p.name for p in jcl], "generator": digest(Path(__file__)),
              "portfolios": [100, 1000, 10000], "seed": 1729, "holdout_sha256": HOLDOUT}

    def classify(path: Path):
        args = [parser, path, "--format", "FIXED", "-I", copy]
        if family == "nist":
            args += ["--copybook-ext", "CPY,cpy,CBL,cbl"]
        run = subprocess.run(args, capture_output=True, timeout=60)
        if run.returncode:
            diagnostic = run.stderr.decode(errors="replace").strip().replace(str(copy), "<inputs>")
            if not diagnostic or run.returncode < 0 or run.returncode > 255:
                raise RuntimeError(f"Unexpected parser failure {path.name}: {run.returncode}")
            return False, diagnostic.splitlines()[0][:200]
        return True, json.loads(run.stdout)["programId"]

    with TemporaryDirectory() as tmp:
        for family, directory, counts in [("bank", bank, [31, 42]), ("nist", nist, [459, 51])]:
            files = sorted(p for p in directory.rglob("*") if p.suffix.lower() in (".cpy", ".cbl"))
            sources = [p for p in files if p.suffix.lower() == ".cbl"]
            if [len(sources), len(files)-len(sources)] != counts:
                raise ValueError(f"Missing or extra {family} input")
            paths.extend(files)
            copy = bank / "copy"
            if family == "nist":
                copy = Path(tmp)
                for p in files:
                    lines = sanitize_nist_lines(p.read_text(encoding="utf-8", errors="replace").splitlines())
                    (copy / p.name).write_bytes("\n".join(lines).encode())
                result["normalized"] = {p.name: digest(copy / p.name) for p in files}
                sources = [copy / p.name for p in sources]
            group = result[family] = {"counts": counts, "accepted": {}, "rejected": {}}
            with ThreadPoolExecutor(max_workers=4) as pool:
                for source, (ok, outcome) in zip(sources, pool.map(classify, sources)):
                    key = source.stem
                    if key in group["accepted"] or key in group["rejected"]:
                        raise ValueError(f"duplicate program path {key}")
                    group["accepted" if ok else "rejected"][key] = outcome
                    if ok:
                        accepted.append(directory / source.name if family == "nist" else source)
    result["largest"] = min(accepted, key=lambda p: (-p.stat().st_size, p.name)).relative_to(root).as_posix()
    result["inputs"] = {p.relative_to(root).as_posix(): digest(p) for p in paths}
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--freeze", action="store_true", required=True)
    cli.add_argument("--root", type=Path, default=REFERENCE)
    cli.add_argument("--out", type=Path, default=ROOT / "build/migration/workloads.json")
    args = cli.parse_args()
    base = args.root.resolve()
    manifest = freeze(base, base / "build/provenance/qualified.json")
    args.out.parent.mkdir(exist_ok=True, parents=True)
    args.out.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
