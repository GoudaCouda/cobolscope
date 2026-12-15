"""Summarize immutable measurements. A smoke run can never qualify a candidate."""

import argparse
import hashlib
import json
import math
import random
import statistics
from itertools import groupby
from pathlib import Path


def p95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def evaluate(samples: list[dict], gate: dict) -> str:
    capacity = gate.get("capacity")
    count = 5 if capacity else 100 if gate.get("interactive") else 30
    if len(samples) != count or any(
        row.get("mode") not in ("paired", "corrected")
        or not row.get("verified")
        or row.get("status", "ok") != "ok"
        or not row.get("host")
        or not row.get("case")
        for row in samples
    ):
        return "incomplete"
    if len({(r["host"], r["case"]) for r in samples}) != 1:
        return "incomplete"
    pairs = [(r.get("reference"), r.get("candidate")) for r in samples]
    if any(type(x) not in (float, int) or not math.isfinite(x) or x <= 0 for p in pairs for x in p):
        return "incomplete"
    inverse = gate["metric"] in ("throughput", "programs_s")
    if "cap" in gate:
        if any((y < gate["cap"] if inverse else y > gate["cap"]) for _, y in pairs):
            return "fail"
        if capacity:
            return "pass"
    if capacity or not gate.get("limit"):
        return "incomplete"
    stat = p95 if gate.get("interactive") else statistics.median
    rng = random.Random(1729)
    ratios = []
    for _ in range(10000):
        a, b = zip(*rng.choices(pairs, k=count))
        ratios.append(stat(a) / stat(b) if inverse else stat(b) / stat(a))
    ratios.sort()
    if ratios[9749] <= gate["limit"]:
        return "pass"
    return "fail" if ratios[249] > gate["limit"] else "inconclusive"


def summarize(rows):
    summary = {"attempts": len(rows), "verified": sum(r["verified"] for r in rows)}
    if summary["verified"] != len(rows):
        return summary
    for key in ("wall_ms", "sampled_cpu_ms", "rss_bytes", "artifact_bytes", "gzip_bytes", "programs_s"):
        values = [r[key] for r in rows]
        med = statistics.median(values)
        summary[key] = {"median": med, "mad": statistics.median(abs(x - med) for x in values), "max": max(values)}
        if len(rows) >= 100:
            summary[key]["p95"] = p95(values)
    return summary


def report(path: Path, mode: str):
    raw = (path / "raw.jsonl").read_bytes()
    rows = [json.loads(line) for line in raw.splitlines()]
    budgets = json.loads((Path(__file__).resolve().parents[2] / "docs/migration/budgets.json").read_bytes())
    if (
        not rows
        or len(
            {(r["host"], r["manifest"], r["mode"], r["runner"], r["policy"], r.get("candidate_digest")) for r in rows}
        )
        != 1
        or rows[0]["mode"] != mode
    ):
        raise ValueError("Empty, mixed or mislabeled run")
    output = {}
    for key, records in groupby(sorted(rows, key=lambda r: r["case"]), key=lambda r: r["case"]):
        group = list(records)
        if [r["index"] for r in group] != list(range(len(group))):
            raise ValueError("Duplicate or missing sample index")
        expected_count = 1 if mode == "smoke" else 5 if key == "generated-10000" else 30
        if len(group) != expected_count or not all(r["verified"] for r in group):
            raise ValueError("Missing or unverified samples")
        if mode != "smoke" and key in budgets["limits"]:
            runners = {budgets["runner"]}
            if mode != "corrected":
                runners.add(budgets["original_runner"])
            for r in group:
                if r["runner"] not in runners or any(
                    r[field] != budgets[field] for field in ("host", "manifest", "policy", "reference_commit")
                ):
                    raise ValueError("Run does not match registered conditions")
            if mode == "baseline" and group[0]["facts"] != budgets["expected_facts"][key]:
                raise ValueError("Baseline does not match registered output")
        if mode in ("paired", "corrected"):
            targets = budgets["corrected_facts"] if mode == "corrected" else budgets["expected_facts"]
            if not budgets["approved"]:
                raise ValueError("No approved limits")
            for r in group:
                if r["order"] != (["candidate", "reference"] if r["index"] % 2 else ["reference", "candidate"]):
                    raise ValueError("Invalid paired order")
                for side, facts in (("candidate", targets), ("reference", budgets["expected_facts"])):
                    if (
                        not r[side]["verified"]
                        or r[side]["status"] != "ok"
                        or r[side]["facts"] != facts[key]
                    ):
                        raise ValueError("Incorrect result in pair")
            output[key] = {}
            for metric, gate in budgets["limits"][key].items():
                samples = [dict(r, reference=r["reference"][metric], candidate=r["candidate"][metric]) for r in group]
                output[key][metric] = evaluate(samples, dict(gate, metric=metric))
        else:
            if any(r["status"] != "ok" or r["facts"] != group[0]["facts"] for r in group):
                raise ValueError("Inconsistent baseline facts")
            output[key] = summarize(group)
    if mode == "baseline" and path.name in budgets["archives"]:
        if hashlib.sha256(raw).hexdigest() != budgets["archives"][path.name]:
            raise ValueError("Archive checksum mismatch")
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--input", type=Path, required=True)
    cli.add_argument("--mode", choices=["smoke", "baseline", "paired", "corrected"], required=True)
    args = cli.parse_args()
    print(json.dumps(report(args.input, args.mode), indent=2))
