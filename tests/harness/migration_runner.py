"""Benchmark the CLI from the qualified checkout, validating outputs outside timing."""

import argparse
import gzip
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil

from tests.harness.gnucobol_runner import GnuCobolRunner
from tests.harness.migration_corpus import REFERENCE, ROOT, digest, generate, reference

MANIFEST = ROOT / "docs/migration/workloads.json"
POLICY = ROOT / "docs/migration/measurement.json"
FIXTURES = Path("tests/fixtures")
BANK = FIXTURES / "bank_of_z"
LAYOUT = FIXTURES / "TEST-COMPLEX-LAYOUT.cbl"


def measure(argv, cwd, timeout, *, memory_cap=None, sampling_ms=10):
    """Report sampled tree maxima and last-seen CPU per process, never extrapolate."""
    stop = Event()
    cpu = {}
    peak = 0
    status = "ok"

    def terminate_tree():
        try:
            for process in reversed(child.children(recursive=True)):
                try:
                    process.kill()
                except psutil.NoSuchProcess:
                    pass
            child.kill()
        except psutil.NoSuchProcess:
            pass

    def sample():
        nonlocal peak, status
        while not stop.is_set():
            try:
                tree = [child, *child.children(recursive=True)]
            except psutil.NoSuchProcess:
                return
            rss = 0
            for proc in tree:
                try:
                    with proc.oneshot():
                        rss += proc.memory_info().rss
                        values = proc.cpu_times()
                        cpu[proc.pid] = values.user + values.system
                except psutil.NoSuchProcess:
                    pass
            peak = max(peak, rss)
            if memory_cap and peak > memory_cap:
                status = "memory_limit"
                terminate_tree()
                return
            stop.wait(sampling_ms / 1000)

    with TemporaryDirectory() as tmp:
        log = Path(tmp) / "cli.log"
        with log.open("wb") as stream, ThreadPoolExecutor(max_workers=1) as monitor:
            start = time.perf_counter_ns()
            child = psutil.Popen(argv, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT)
            sampling = monitor.submit(sample)
            try:
                child.wait(timeout=timeout)
            except psutil.TimeoutExpired:
                status = "timeout"
                terminate_tree()
                child.wait()
            finally:
                elapsed = (time.perf_counter_ns() - start) / 1e6
                stop.set()
            sampling.result()
        if status == "ok" and child.returncode:
            status = "failed"
        return dict(
            wall_ms=elapsed,
            sampled_cpu_ms=sum(cpu.values()) * 1000,
            rss_bytes=peak,
            status=status,
            verified=False,
            exit_code=child.returncode,
            error=log.read_text(errors="replace")[-1500:] if status != "ok" else "",
        )


def dictionary_facts(path):
    data = json.loads(path.read_bytes())
    listing = REFERENCE / FIXTURES / "gnucobol_golden_listings/TEST-COMPLEX-LAYOUT.listing.txt"
    fields = GnuCobolRunner.parse_listing_output(listing.read_text(encoding="utf-8"), source_file=str(LAYOUT)).fields
    expected = Counter(
        (
            f.section.removesuffix(" SECTION"),
            f.qualified_name,
            None if f.name == "FILLER" else f.line_num,
            f.level,
            f.byte_offset,
            f.byte_length,
        )
        for f in fields
    )
    observed = Counter(
        (
            f["section"],
            f["qualified_name"].upper(),
            None if f["is_filler"] else f["start_line"],
            f["level"],
            f["byte_offset"],
            f["byte_length"],
        )
        for f in data["fields"]
    )
    if data["program_id"] != "TSTCMPLX" or not expected or observed != expected:
        raise ValueError(f"dictionary mismatch: {observed - expected}, missing: {expected - observed}")
    return data


def portal_facts(folder, expected):
    programs = json.loads((folder / "manifest.json").read_bytes())["programs"]
    if not expected or Counter(p["program_id"] for p in programs) != Counter(sorted(expected)):
        raise ValueError("wrong program identities or multiplicities")
    result = {}
    for p in programs:
        name = p["program_id"]
        files = p["artifacts"]
        if p["status"] != "SUCCESS" or not all((folder / f).stat().st_size for f in files.values()):
            raise ValueError(f"missing output for {name}")
        script = (folder / files["unit_data"]).read_text(encoding="utf-8")
        payload = json.loads(script.split(", ", 1)[1].strip().removesuffix(");"))
        graph = payload["call_graph"]["graph"]
        rows = payload["data_dictionary"]["dictionary_rows"]
        if payload["program_id"] != name or graph["program_id"] != name or not graph["nodes"]:
            raise ValueError(f"missing graph for {name}")
        if isinstance(expected, dict):
            spec = expected[name]
            fields = [(f"F{idx}", width) for idx, width in enumerate(spec["widths"])]
            if spec["shared"]:
                fields.insert(0, ("SHARED-VALUE", spec.get("shared_width", 5)))
            if [(r["name"], r["byte_length"]) for r in rows] != fields:
                raise ValueError(f"incorrect fields for {name}")
            if p["total_statements"] != len(spec["calls"]) + 1:
                raise ValueError(f"incorrect statement count for {name}")
        result[name] = (rows, graph)
    if not (folder / "index.html").stat().st_size:
        raise ValueError("empty portal")
    return result


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def run_case(case: dict, work: Path) -> dict:
    name = case["name"]
    folder = work / "out"
    folder.mkdir(exist_ok=True)
    args = [*case["command"]]
    if name == "layout":
        args += [
            str(REFERENCE / LAYOUT),
            "--dict",
            "--dict-format",
            "json",
            "--no-cache",
            "-o",
            str(folder / "layout.json"),
        ]
    else:
        args += [
            str(case["source"]),
            "--graph",
            "--dict",
            "--yes",
            "-I",
            str(case["copy"]),
            "--cache-dir",
            str(work / "cache"),
            "-o",
            str(folder),
        ]
    sample = measure(
        args, REFERENCE, case["timeout_s"], memory_cap=case["memory_cap_bytes"], sampling_ms=case["sampling_ms"]
    )
    sample["argv"] = args
    if sample["status"] != "ok":
        return sample
    try:
        facts = dictionary_facts(folder / "layout.json") if name == "layout" else portal_facts(folder, case["expected"])
        total = compressed = 0
        for path in folder.rglob("*"):
            if path.is_file():
                blob = path.read_bytes()
                total += len(blob)
                compressed += len(gzip.compress(blob, compresslevel=1, mtime=0))
        count = 1 if name == "layout" else len(facts)
        sample.update(
            artifact_bytes=total,
            gzip_bytes=compressed,
            programs_s=count * 1000 / sample["wall_ms"],
            facts=fingerprint(facts),
            verified=True,
        )
    except (ValueError, OSError, IndexError, KeyError, TypeError, AssertionError) as error:
        sample.update(status="invalid_output", error=str(error))
    return sample


def prepare(name, work, manifest):
    if name == "layout":
        return {}
    if name == "bank":
        bank = REFERENCE / BANK
        return dict(
            source=bank / "cobol",
            copy=bank / "copy",
            expected={manifest["bank"]["accepted"][p.stem] for p in (bank / "cobol").glob("*.cbl")},
        )
    size = int(name.removeprefix("generated-"))
    if size not in manifest["portfolios"]:
        raise ValueError("unregistered size")
    generate(size, manifest["seed"], work / "sources")
    return dict(
        source=work / "sources",
        copy=work / "sources",
        expected=json.loads((work / "sources.expected.json").read_bytes()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["smoke", "baseline", "paired", "corrected"], required=True)
    parser.add_argument("--case", default="layout")
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if (args.mode in ("paired", "corrected")) != bool(args.candidate):
        parser.error("--candidate required only in paired or corrected mode")
    manifest = json.loads(MANIFEST.read_bytes())
    policy = json.loads(POLICY.read_bytes())
    if reference(REFERENCE, REFERENCE / "build/provenance/qualified.json") != manifest["reference"]:
        raise ValueError("wrong qualified reference")
    for name, expected in manifest["inputs"].items():
        if digest(REFERENCE / name) != expected:
            raise ValueError(f"input changed: {name}")
    if digest(Path(__file__).with_name("migration_corpus.py")) != manifest["generator"]:
        raise ValueError("generator changed")
    host = fingerprint([platform.platform(), platform.processor(), os.cpu_count(), psutil.virtual_memory().total])
    command = [sys.executable, "-m", "cobolscope.cli"]
    runs = 1 if args.mode == "smoke" else policy["capacity_runs" if args.case == "generated-10000" else "primary_runs"]
    if args.mode in ("paired", "corrected"):
        budgets = json.loads((ROOT / "docs/migration/budgets.json").read_bytes())
        if not budgets["approved"] or args.case not in budgets["limits"]:
            raise ValueError("no approved limits for this workload")
        expected = {"reference": budgets["expected_facts"][args.case]}
        expected["candidate"] = (
            budgets["corrected_facts"][args.case] if args.mode == "corrected" else expected["reference"]
        )
        if digest(Path(__file__)) != budgets["runner"]:
            raise ValueError("unregistered measurement runner")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    common = dict(
        case=args.case,
        mode=args.mode,
        host=host,
        manifest=digest(MANIFEST),
        policy=digest(POLICY),
        runner=digest(Path(__file__)),
        reference_commit=manifest["reference"]["checkout_revision"],
    )
    if args.mode == "baseline" and host != policy["host"]:
        raise ValueError("unregistered reference host")
    if args.candidate:
        common["candidate_digest"] = digest(args.candidate)
    first = None
    with (out / "raw.jsonl").open("x", encoding="utf-8") as raw:
        for i in range(runs):
            row = dict(common, index=i)
            with TemporaryDirectory(dir=out) as tmp:
                root = Path(tmp)
                case = dict(policy, name=args.case, **prepare(args.case, root, manifest))
                order = [("reference", command)]
                if args.candidate:
                    order.append(("candidate", [str(args.candidate.resolve())]))
                    if i % 2:
                        order.reverse()
                for role, argv in order:
                    work = root / role
                    work.mkdir()
                    row[role] = run_case(dict(case, command=argv), work)
                ref = row["reference"]
                first = first or ref.get("facts")
                if args.candidate:
                    row["verified"] = all(row[k]["verified"] and row[k]["facts"] == expected[k] for k, _ in order)
                else:
                    row["verified"] = ref["verified"] and ref["facts"] == first
                row["order"] = [k for k, _ in order]
                if not args.candidate:
                    row.pop("reference")
                    row = {**ref, **row}
                print(json.dumps(row), file=raw, flush=True)
                if not row["verified"]:
                    raise SystemExit(f"invalid sample {i}, inspect {raw.name}")
    print(f"{runs} verified {args.case} samples in {out}")


if __name__ == "__main__":
    main()
