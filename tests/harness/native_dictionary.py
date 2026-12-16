"""Untimed native dictionary differential. Never alters benchmark fingerprints."""

import json
import re
from collections import Counter
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from tests.harness.gnucobol_runner import GnuCobolRunner
from tests.harness.migration_corpus import REFERENCE, generate
from tests.harness.migration_oracles import facts
from tests.harness.migration_runner import BANK, FIXTURES, LAYOUT, dictionary_facts

PROBES = Path("tests/grammar_probe/fixtures")
CASES = [
    (FIXTURES, FIXTURES, "TEST-COMPLEX-LAYOUT TEST-DATA-DICT TEST-GRAPH-EDGE-CASES"),
    (PROBES, PROBES, "NATIVE-ALIASES NATIVE-SLICE QUALIFIED-FLOW COPY-TREE COPY-FORMS SECTION-DISPATCH"),
    (BANK / "cobol", BANK / "copy", "GETCOMPY GETSCODE CRDTAGY1 INQACC XFRFUN"),
]


def reviewed_fm(usage, original):
    """Only the frozen BI misclassification is approved for STAGE2-002."""
    expected = {"COMP_1": "FP", "COMP_2": "FP", "COMP_3": "PD"}.get(usage)
    if expected and original != "BI":
        raise ValueError(f"Unexpected Python FM type {original} for {usage}")
    return expected or original


def expected_dictionary(path, source):
    """Project the immutable reference onto the native shape, checking every known deviation."""
    original = json.loads(path.read_bytes())
    lines = (REFERENCE / source).read_text(encoding="utf-8").splitlines()
    # These fixtures use one fixed-format COPY per line. Resolve repeated sites
    # by the enclosing declaration, never by a field from the candidate.
    directives = {
        number: match[1].upper() for number, line in enumerate(lines, 1)
        if (match := re.match(r"^.{6} +COPY +([\w-]+)", line, re.I))
    }
    roots = {row["id"]: row for row in original["fields"] if row["depth"] == 0}
    fields = []
    for row in original["fields"]:
        field = row.copy()
        if field.pop("initial_value") != row["value"] or field.pop("occurs_str") != row["occurs"]:
            raise ValueError("Python aliases diverged")
        for key in ("tree_guides", "is_05_break", "redefines_ancestors"):
            field.pop(key)
        ancestors = field.pop("group_ancestors")
        field["parent_id"] = ancestors[-1] if ancestors else None
        field["fm_type"] = reviewed_fm(row["usage"], row["fm_type"])
        if row["source_file"] == source.name:
            if row["copy_line"] != 0 or row["is_from_copybook"] != (source.stem != original["program_id"]):
                raise ValueError(f"Unexpected primary source classification in {source}")
            field.update(is_from_copybook=False, copy_line=None)
        else:
            member = Path(row["source_file"]).stem.upper()
            sites = [n for n, name in directives.items() if name == member]
            same_stem = member == source.stem.upper()
            if not sites or row["copy_line"] != (0 if same_stem else sites[0]) or row["is_from_copybook"] == same_stem:
                raise ValueError(f"Unexpected Python COPY mapping in {source} for {member}")
            site = sites[0]
            root = roots[row["root_field_id"]]
            if root["source_file"] == source.name and root["start_line"] + 1 in directives:
                site = root["start_line"] + 1
                if root["name"] not in lines[site - 2]:
                    raise ValueError(f"Check enclosing declaration in {source}")
                if directives[site] != member:
                    wrapper = REFERENCE / source.parent / f"{directives[site]}.cpy"
                    if wrapper.read_text(encoding="utf-8").strip() != f"COPY {member}.":
                        raise ValueError(f"Unexpected nested COPY in {source}")
            elif len(sites) != 1:
                raise ValueError(f"Ambiguous COPY evidence in {source} for {member}")
            field.update(is_from_copybook=True, copy_line=site)
        fields.append(field)
    return {**original, "fields": fields}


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


def workbook_cells(path):
    """Decode shared and inline strings while preserving sheet, address and numeric types."""
    sheets = facts(path)["sheets"]
    with ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError("Workbook failed its CRC check")
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = ["".join(s.itertext()) for s in ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))]
        for part in archive.namelist():
            if part.startswith("xl/worksheets/") and part.endswith(".xml"):
                if ElementTree.fromstring(archive.read(part)).find(".//{*}f") is not None:
                    raise ValueError("Unexpected formula in dictionary workbook")
    decoded = {}
    for sheet, cells in sheets.items():
        values = {}
        for address, kind, value in cells:
            if kind == "s":
                value, kind = shared[int(value)], "inlineStr"
            if value not in ("", None):
                values[address] = (kind, value)
        decoded[sheet] = values
    return decoded


def compare_workbook(candidate, folder, source):
    old, new = (Path(folder) / f"{source.stem}-{name}.xlsx" for name in ("reference", "native"))
    args = [source, "--dict", "--dict-format", "xlsx", "--no-cache", "-o"]
    subprocess.run([sys.executable, "-m", "cobolscope.cli", *args, old], cwd=REFERENCE, check=True)
    subprocess.run([candidate, *args, new], check=True)
    expected = workbook_cells(old)
    # STAGE2-002 applies only to FM type cells with the corresponding storage usage.
    for cells in expected.values():
        headers = {v.upper(): a[:-1] for a, (_, v) in cells.items() if re.fullmatch(r"[A-Z]+1", a)}
        fm = headers.get("FM TYPE") or headers.get("TYPE")
        usage = headers.get("USAGE")
        if fm and usage:
            for address, (_, value) in cells.items():
                if address.startswith(usage) and value in {"COMP_1", "COMP_2", "COMP_3"}:
                    target = fm + address[len(usage):]
                    kind, original = cells[target]
                    cells[target] = (kind, reviewed_fm(value, original))
    if expected["Overview"].get("C2") == ("inlineStr", "No File Section records"):
        count = sum(re.fullmatch(r"C[0-9]+", address) is not None for address in expected["Full_Dictionary"]) - 1
        if expected["Overview"].pop("F2") != ("n", str(count)):
            raise ValueError("Unexpected Python no-record length")
    actual = workbook_cells(new)
    if list(actual) != list(expected) or actual != expected:
        raise ValueError("Workbook sheets or typed cells differ from reviewed Python output")
    print(f"Checked {len(actual)} worksheets and {sum(map(len, actual.values()))} populated cells")


def compare_records(candidate):
    """Check both exports against Python and recompile the resulting declarations."""
    source = (FIXTURES / "TEST-RECORD-IO.cbl").resolve()
    with TemporaryDirectory() as folder:
        compare_workbook(candidate, folder, source)
        compare_workbook(candidate, folder, (FIXTURES / "TEST-DATA-DICT.cbl").resolve())
        for fmt, suffix in [("record_csv", "csv"), ("copybook", "cpy")]:
            old, new = (Path(folder) / f"{name}.{suffix}" for name in ("reference", "records"))
            args = [source, "--dict", "--dict-format", fmt, "--no-cache", "-o"]
            subprocess.run([sys.executable, "-m", "cobolscope.cli", *args, old], cwd=REFERENCE, check=True)
            subprocess.run([candidate, *args, new], check=True)
            if fmt == "record_csv":
                expected = facts(old)["rows"]
                for row in expected[1:]:
                    row[7] = reviewed_fm(row[12], row[7])
                if facts(new)["rows"] != expected:
                    raise ValueError("Record CSV differs from the reviewed Python export")
            elif new.read_text() != old.read_text().replace("USAGE COMP_3.", "USAGE COMP-3."):
                raise ValueError("Reconstructed declarations differ from the reviewed Python export")

        runner = GnuCobolRunner()
        if not runner.is_available():
            print("GnuCOBOL unavailable, skipped compiler comparison")
            return
        wrapper = Path(folder) / "CHECK.cbl"
        wrapper.write_text("""       IDENTIFICATION DIVISION.
       PROGRAM-ID. CHECKREC.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
           COPY 'records.cpy'.
       PROCEDURE DIVISION.
           STOP RUN.
""", encoding="ascii")
        original = runner.run_xref(source)
        rebuilt = runner.run_xref(wrapper, copybook_dirs=[folder])

        def shape(field):
            return field.name, field.level, field.byte_length, field.pic, field.usage, field.redefines, field.occurs

        wanted = Counter(shape(f) for f in original.fields if f.name not in {"IN-BUF", "OUT-BUF"})
        if sum(wanted.values()) != 11 or Counter(map(shape, rebuilt.fields)) != wanted:
            raise ValueError("Recompiled copybook symbols differ from the original program")
        print("Checked 11 record fields with GnuCOBOL and both exports against Python")


def compare_exports(candidate):
    """Decode the same source using the frozen CSV writer and the native CLI."""
    with TemporaryDirectory() as folder:
        old, new = (Path(folder) / name for name in ("reference.csv", "native.csv"))
        source = REFERENCE / FIXTURES / "TEST-DATA-DICT.cbl"
        args = [source, "--dict", "--dict-format", "csv", "--no-cache", "-o"]
        subprocess.run([sys.executable, "-m", "cobolscope.cli", *args, old], cwd=REFERENCE, check=True)
        subprocess.run([candidate, *args, new], check=True)
        expected = facts(old)["rows"]
        header = expected[0]
        for row in expected[1:]:
            # Apply the reviewed STAGE2-002 File Manager codes only.
            usage = row[header.index("USAGE")]
            fm = header.index("FM Type")
            row[fm] = reviewed_fm(usage, row[fm])
        if facts(new)["rows"] != expected:
            raise ValueError("Decoded native field CSV differs from the reviewed Python export")
        print(f"Checked {len(header)} CSV columns across {len(expected) - 1} fields")


def check_portal(source, site, *, graphs=False):
    expected = json.loads(source.with_suffix(".expected.json").read_bytes())
    manifest = json.loads((site / "manifest.json").read_bytes())
    programs = manifest["programs"]
    if graphs:
        bindings = [(b["caller_program"], b["callee_program"]) for b in manifest["portfolio"]["call_bindings"]]
        expected_links = [(caller, target) for caller, spec in expected.items() for target in spec["calls"]]
        if sorted(bindings) != sorted(expected_links):
            raise ValueError("Incorrect static call bindings")
    if sorted(p["program_id"] for p in programs) != sorted(expected):
        raise ValueError("Wrong native program roster")
    for program in programs:
        name = program["program_id"]
        script = (site / program["artifacts"]["unit_data"]).read_text(encoding="utf-8").strip()
        prefix = f'window.__COBOLSCOPE_LOAD_UNIT__("program:{name}", '
        unit = json.loads(script.removeprefix(prefix).removesuffix(");"))
        if unit["program_id"] != name or unit["source"] != (source / f"{name}.cbl").read_bytes().decode():
            raise ValueError(f"Wrong program identity or source for {name}")
        rows = unit["data_dictionary"]["dictionary_rows"]
        spec = expected[name]
        if graphs:
            graph = unit["call_graph"]["graph"]
            main, = graph["nodes"]
            targets = [c["program"] for c in main["calls"] if not c["dynamic"]]
            if (
                graph["program_id"] != name
                or main["name"] != "MAIN"
                or targets != spec["calls"]
                or graph["edges"]
                or graph["unresolved"]
                or program["total_statements"] != len(targets) + 1
            ):
                raise ValueError(f"Wrong graph for {name}")
        fields = [(f"F{i}", width) for i, width in enumerate(spec["widths"])]
        if spec["shared"]:
            fields.insert(0, ("SHARED-VALUE", 5))
        if [(r["name"], r["byte_length"]) for r in rows] != fields:
            raise ValueError(f"Wrong fields for {name}")
    print(f"Verified {len(expected)} native portal units")


def check_bank_sites(site):
    """Bounded source oracle for these fixed-format fixtures, not a general COBOL parser."""
    programs = json.loads((site / "manifest.json").read_bytes())["programs"]
    paths = {p.stem: p for p in (REFERENCE / BANK / "cobol").glob("*.cbl")}
    if sorted(p["program_id"] for p in programs) != sorted(paths):
        raise ValueError("Wrong Bank of Z program roster")
    count = 0
    for program in programs:
        name = program["program_id"]
        script = (site / program["artifacts"]["unit_data"]).read_text(encoding="utf-8")
        graph = json.loads(script.split(", ", 1)[1].strip().removesuffix(");"))["call_graph"]["graph"]
        expected = Counter()
        commands = Counter()
        in_procedure = False
        for i, line in enumerate(paths[name].read_text(encoding="utf-8").splitlines(), 1):
            if len(line) < 8 or line[6] in "*/":
                continue
            code = line[7:72].strip().upper()
            if code.startswith("PROCEDURE DIVISION"):
                in_procedure = True
            if in_procedure and (command := re.match(r"EXEC\s+(CICS|SQL)\b", code)):
                commands[command[1]] += 1
            match = re.match(r"\s*(PERFORM|GO\s+TO)\s+([A-Z0-9-]+)", line[7:72].upper())
            if match and match[2] not in {"UNTIL", "VARYING", "WITH", "FOREVER"} and not match[2].isdigit():
                verb = "PERFORM" if match[1] == "PERFORM" else "GO_TO"
                expected[i, verb, match[2]] += 1
        actual = Counter(
            (e["line_number"], e["edge_type"], e["operand"])
            for e in graph["edges"] if e["edge_type"] != "FALLTHROUGH"
        )
        observed = Counter()
        for node in graph["nodes"]:
            observed.update(node.get("io_summary", {}))
        for verb in ("CICS", "SQL"):
            if observed[verb] != commands[verb]:
                raise ValueError(f"{name} {verb} expected {commands[verb]}, observed {observed[verb]}")
        ids = {node["id"] for node in graph["nodes"]}
        if len(ids) != len(graph["nodes"]) or any(
            e["source"] not in ids or e["target"] not in ids for e in graph["edges"]
        ):
            raise ValueError(f"Invalid graph endpoints for {name}")
        if expected != actual or graph["unresolved"]:
            raise ValueError(f"{name} missing {expected - actual}, extra {actual - expected}, unresolved {graph['unresolved']}")
        count += sum(expected.values())
    print(f"Checked {count} explicit transfers in {len(programs)} Bank of Z programs")


def portal_refresh(candidate):
    """Every cache state must reproduce an independently rebuilt site, including roster and assets."""
    with TemporaryDirectory() as folder:
        base = Path(folder)
        source, cache = base / "src", base / "cache"
        generate(3, 42, source)
        member = source / "SHARED.cpy"
        leaf = source / "LEAF.cpy"
        leaf.write_bytes(member.read_bytes())
        member.write_bytes(b"       COPY LEAF.\n")
        args = [candidate, source, "--portal", "--graph", "-I", source]

        def snapshot(path):
            return {p.relative_to(path): p.read_bytes() for p in path.rglob("*") if p.is_file()}

        def compare(label, reused, failed=0):
            site, clean = base / label, base / (label + "-clean")
            result = subprocess.run([*args, "--cache-dir", cache, "-o", site], capture_output=True, text=True)
            if f"Portal cache: {reused} reused," not in result.stderr:
                raise ValueError(f"{label}: unexpected reuse: {result.stderr}")
            fresh = subprocess.run([*args, "--no-cache", "-o", clean], capture_output=True)
            if f"{failed} failed" not in result.stderr:
                raise ValueError(f"{label}: unexpected failure count")
            if result.returncode != fresh.returncode or bool(result.returncode) != bool(failed):
                raise ValueError(f"{label}: inconsistent exit status")
            if snapshot(site) != snapshot(clean):
                raise ValueError(f"{label}: stale portal output")
            return site

        compare("cold", 0)
        check_portal(source, compare("warm", 3), graphs=True)
        leaf.write_bytes(leaf.read_bytes().replace(b"X(5)", b"X(9)"))
        compare("nested-edit", 1)
        leaf.write_bytes(leaf.read_bytes() + b"      * source-only change\n")
        compare("comment", 1)
        program = source / "P0000000.cbl"
        program.write_bytes(program.read_bytes().replace(b"P0000001", b"EXTERNAL"))
        compare("changed-call", 2)
        program.rename(source / "Z.cbl")
        compare("reordered", 2)
        leaf.rename(base / "missing.cpy")
        compare("missing", 1, failed=2)
        (base / "missing.cpy").rename(leaf)
        compare("restored", 3)
        args.extend(["--include-xlsx", "--hide-fillers"])
        compare("options", 0)
        next(cache.glob("*.unit")).write_bytes(b"truncated")
        compare("corrupt", 2)
        before = snapshot(cache)
        subprocess.run([*args, "--cache-dir", cache, "--no-cache", "-o", base / "bypass"], check=True)
        if snapshot(cache) != before or snapshot(base / "bypass") != snapshot(base / "options"):
            raise ValueError("Cache bypass changed cache contents or output")
        archive = base / "cached.zip"
        subprocess.run([*args, "--cache-dir", cache, "--zip", "-o", archive], check=True)
        with ZipFile(archive) as package:
            files = snapshot(base / "options")
            if sorted(package.namelist()) != sorted(p.as_posix() for p in files):
                raise ValueError("Cached ZIP membership differs from clean output")
            if any(package.read(p.as_posix()) != data for p, data in files.items()):
                raise ValueError("Cached ZIP content differs from clean output")
        (source / "Z.cbl").rename(base / "outside.cbl")
        compare("removed", 2)
        diagnostic = source / "diagnostic.cbl"
        diagnostic.write_text("""       IDENTIFICATION DIVISION.
       PROGRAM-ID. WARNINGSAMPLE.
       PROCEDURE DIVISION.
       MAIN-PARA.
           EXEC SQL SELECT COL INTO :MISSING FROM T END-EXEC
           GOBACK.
""", encoding="ascii")
        for mode in ("uncached", "cold", "warm"):
            flags = ["--no-cache"] if mode == "uncached" else ["--cache-dir", cache]
            run = subprocess.run([*args, *flags, "-o", base / f"warning-{mode}"],
                                 capture_output=True, text=True, check=True)
            if run.stderr.count("unresolved or ambiguous SQL host :MISSING") != 1:
                raise ValueError(f"{mode}: unresolved host diagnostic lost or repeated")
            if mode == "warm" and "Portal cache: 3 reused," not in run.stderr:
                raise ValueError("Diagnostic check missed the warm cache path")
        print("Verified portal refresh, including diagnostic replay on warm hits")


def portal_smoke(candidate):
    with TemporaryDirectory() as folder:
        source = Path(folder) / "src"
        generate(3, 42, source)
        args = [candidate, source, "--portal", "-I", source, "-o"]
        site = Path(folder) / "site"
        subprocess.run([*args, site], check=True)
        check_portal(source, site)
        graph_site = Path(folder) / "graphs"
        subprocess.run([*args, graph_site, "--graph"], check=True)
        check_portal(source, graph_site, graphs=True)
        archive = Path(folder) / "team.zip"
        subprocess.run([*args, archive, "--graph", "--zip"], check=True)
        files = {f.relative_to(graph_site).as_posix(): f for f in graph_site.rglob("*") if f.is_file()}
        with ZipFile(archive) as package:
            if sorted(package.namelist()) != sorted(files):
                raise ValueError("Archive membership differs from the folder including multiplicity")
            for name, path in files.items():
                if package.read(name) != path.read_bytes():
                    raise ValueError(f"Archive content differs for {name}")
        nested = source / "nested"
        nested.mkdir()
        duplicate = nested / "another.COB"
        duplicate.write_bytes((source / "P0000000.cbl").read_bytes())
        result = subprocess.run([*args, Path(folder) / "duplicate"], capture_output=True)
        if result.returncode == 0 or b"duplicate program ID" not in result.stderr:
            raise ValueError("Duplicate program ID accepted")
        duplicate.write_bytes(b"       IDENTIFICATION DIVISION.\n       PROGRAM-ID. INVALID.\n       COPY MISSINGBOOK.\n")
        partial = Path(folder) / "partial"
        result = subprocess.run([*args, partial], capture_output=True)
        entries = json.loads((partial / "manifest.json").read_bytes())["programs"]
        if result.returncode == 0 or sorted(p["status"] for p in entries) != ["FAILED"] + ["SUCCESS"] * 3:
            raise ValueError("Missing copybook was not reported alongside successful programs")


def portal_parallel(candidate):
    """Verify --jobs > 1 reproduces sequential directory trees, ZIPs, failures, cache hits and diagnostics."""
    with TemporaryDirectory() as folder:
        base = Path(folder)
        source, cache = base / "src", base / "cache"
        generate(12, 42, source)
        args = [candidate, source, "--portal", "--graph", "-I", source]

        def snapshot(path):
            return {p.relative_to(path): p.read_bytes() for p in path.rglob("*") if p.is_file()}

        seq = base / "seq"
        par = base / "par"
        subprocess.run([*args, "--jobs", "1", "-o", seq], check=True)
        subprocess.run([*args, "--jobs", "4", "-o", par], check=True)
        if snapshot(seq) != snapshot(par):
            raise ValueError("Parallel directory output differs from sequential")
        check_portal(source, par, graphs=True)

        seq_zip, par_zip = base / "seq.zip", base / "par.zip"
        subprocess.run([*args, "--jobs", "1", "--zip", "-o", seq_zip], check=True)
        subprocess.run([*args, "--jobs", "4", "--zip", "-o", par_zip], check=True)
        with ZipFile(seq_zip) as left, ZipFile(par_zip) as right:
            if left.namelist() != right.namelist():
                raise ValueError("Parallel ZIP member order differs from sequential")
            for name in left.namelist():
                if left.read(name) != right.read(name):
                    raise ValueError(f"Parallel ZIP member {name} differs from sequential")

        # Cold and warm cache with parallel workers.
        cold = subprocess.run([*args, "--jobs", "4", "--cache-dir", cache, "-o", base / "cold"],
                              capture_output=True, text=True, check=True)
        warm = subprocess.run([*args, "--jobs", "4", "--cache-dir", cache, "-o", base / "warm"],
                              capture_output=True, text=True, check=True)
        if "Portal cache: 0 reused, 12 rebuilt, 0 failed" not in cold.stderr:
            raise ValueError(f"Unexpected parallel cold cache stats: {cold.stderr}")
        if "Portal cache: 12 reused, 0 rebuilt, 0 failed" not in warm.stderr:
            raise ValueError(f"Unexpected parallel warm cache stats: {warm.stderr}")
        if snapshot(seq) != snapshot(base / "cold") or snapshot(seq) != snapshot(base / "warm"):
            raise ValueError("Parallel cached output differs from sequential")

        # Partial parse failure parity.
        bad = source / "Z_BAD.cbl"
        bad.write_bytes(b"       IDENTIFICATION DIVISION.\n       PROGRAM-ID. BADPGM.\n       COPY MISSINGBOOK.\n")
        seq_fail = subprocess.run([*args, "--jobs", "1", "-o", base / "seq-fail"], capture_output=True, text=True)
        par_fail = subprocess.run([*args, "--jobs", "4", "-o", base / "par-fail"], capture_output=True, text=True)
        if seq_fail.returncode == 0 or seq_fail.returncode != par_fail.returncode:
            raise ValueError("Parallel partial failure exit code differs from sequential")
        if snapshot(base / "seq-fail") != snapshot(base / "par-fail"):
            raise ValueError("Parallel partial failure output differs from sequential")
        bad.unlink()

        # Duplicate program ID parity.
        dup = source / "Z_DUP.cbl"
        dup.write_bytes((source / "P0000000.cbl").read_bytes())
        seq_dup = subprocess.run([*args, "--jobs", "1", "-o", base / "seq-dup"], capture_output=True, text=True)
        par_dup = subprocess.run([*args, "--jobs", "4", "-o", base / "par-dup"], capture_output=True, text=True)
        if seq_dup.returncode == 0 or par_dup.returncode == 0 or "duplicate program ID" not in par_dup.stderr:
            raise ValueError("Parallel duplicate program ID was not rejected")
        print("Verified parallel portal parity across dirs, ZIPs, cache hits, failures and duplicate IDs")


def portal_ops(candidate):
    """Verify --verbose ordered progress, --clear-cache and --prune-cache safety."""
    with TemporaryDirectory() as folder:
        base = Path(folder)
        source, cache = base / "src", base / "cache"
        generate(4, 42, source)
        args = [candidate, source, "--portal", "--graph", "-I", source]

        def progress_lines(stderr):
            return [line for line in stderr.splitlines() if line.startswith("[")]

        seq = subprocess.run([*args, "--jobs", "1", "-v", "-o", base / "v-seq"],
                             capture_output=True, text=True, check=True)
        par = subprocess.run([*args, "--jobs", "4", "-v", "-o", base / "v-par"],
                             capture_output=True, text=True, check=True)
        if len(progress_lines(seq.stderr)) != 4 or progress_lines(seq.stderr) != progress_lines(par.stderr):
            raise ValueError("Verbose progress lines differ between sequential and parallel runs")
        if "Portal completed: 4 ok (0 reused), 0 failed in " not in par.stderr:
            raise ValueError(f"Missing verbose summary: {par.stderr}")

        # Populate cache, add a non-.unit sentinel file, then verify --clear-cache.
        subprocess.run([*args, "--cache-dir", cache, "-o", base / "c1"], check=True)
        keep = cache / "keep.txt"
        keep.write_text("sentinel", encoding="ascii")
        cleared = subprocess.run([*args, "--cache-dir", cache, "--clear-cache", "-v", "-o", base / "c2"],
                                 capture_output=True, text=True, check=True)
        if "Portal cache: 0 reused, 4 rebuilt, 0 failed" not in cleared.stderr:
            raise ValueError(f"Expected 0 reused after --clear-cache: {cleared.stderr}")
        if keep.read_text(encoding="ascii") != "sentinel":
            raise ValueError("--clear-cache modified non-.unit file")

        # Remove one program and verify --prune-cache deletes only the orphaned .unit.
        (source / "P0000003.cbl").unlink()
        pruned = subprocess.run([*args, "--jobs", "4", "--cache-dir", cache, "--prune-cache", "-o", base / "c3"],
                                capture_output=True, text=True, check=True)
        if "3 reused, 0 rebuilt, 0 failed, 1 pruned" not in pruned.stderr:
            raise ValueError(f"Unexpected prune summary: {pruned.stderr}")
        if len(list(cache.glob("*.unit"))) != 3 or keep.read_text(encoding="ascii") != "sentinel":
            raise ValueError("--prune-cache did not leave exact 3 active units and sentinel")
        print("Verified --verbose ordered telemetry, --clear-cache and --prune-cache")


def rules_cli(candidate):
    """Verify --rules on single-program --graph, portal cache invalidation, and fail-fast errors."""
    with TemporaryDirectory() as folder:
        base = Path(folder)
        src = base / "src"
        src.mkdir()
        pgm = src / "ABEND.cbl"
        pgm.write_text(
            "       IDENTIFICATION DIVISION.\n"
            "       PROGRAM-ID. ABENDPGM.\n"
            "       PROCEDURE DIVISION.\n"
            "       MAIN-PARA.\n"
            "           CALL 'CEE3ABD'.\n"
            "       AFTER-CALL.\n"
            "           GOBACK.\n",
            encoding="ascii",
        )
        rules_a = base / "rules-a.yaml"
        rules_a.write_text("runtime_modules: [CEE3ABD]\n", encoding="ascii")
        rules_b = base / "rules-b.yaml"
        rules_b.write_text("runtime_modules: []\n", encoding="ascii")

        g_default = base / "default.json"
        g_ruled = base / "ruled.json"
        subprocess.run([candidate, pgm, "--graph", "-o", g_default], check=True)
        subprocess.run([candidate, pgm, "--graph", "--rules", rules_a, "-o", g_ruled], check=True)
        if json.loads(g_default.read_bytes())["nodes"][1]["reachability"] != "reachable":
            raise ValueError("Default graph without --rules unexpectedly treated CEE3ABD as terminal")
        if json.loads(g_ruled.read_bytes())["nodes"][1]["reachability"] != "unreachable":
            raise ValueError("--rules failed to terminate CALL 'CEE3ABD'")

        # Portal cache must invalidate when --rules changes.
        cache = base / "cache"
        r1 = subprocess.run([candidate, src, "--portal", "--graph", "--cache-dir", cache, "--rules", rules_a, "-o", base / "p1"],
                            capture_output=True, text=True, check=True)
        r2 = subprocess.run([candidate, src, "--portal", "--graph", "--cache-dir", cache, "--rules", rules_a, "-o", base / "p2"],
                            capture_output=True, text=True, check=True)
        r3 = subprocess.run([candidate, src, "--portal", "--graph", "--cache-dir", cache, "--rules", rules_b, "-o", base / "p3"],
                            capture_output=True, text=True, check=True)
        if "0 reused, 1 rebuilt" not in r1.stderr or "1 reused, 0 rebuilt" not in r2.stderr or "0 reused, 1 rebuilt" not in r3.stderr:
            raise ValueError(f"Unexpected rules cache invalidation: {r1.stderr} / {r2.stderr} / {r3.stderr}")

        # Missing or invalid rules files must fail fast.
        bad_yaml = base / "bad.yaml"
        bad_yaml.write_text("runtime_modules: [unclosed\n", encoding="ascii")
        for bad in (base / "missing.yaml", bad_yaml):
            res = subprocess.run([candidate, pgm, "--graph", "--rules", bad, "-o", base / f"err-{bad.stem}.json"],
                                 capture_output=True, text=True)
            if res.returncode == 0:
                raise ValueError(f"Invalid rules file {bad} was accepted")
        print("Verified --rules graph semantics, cache invalidation and fail-fast errors")


def jcl_differential(candidate):
    """Compare native JclJob output field-for-field against Python JclParser on all JCL fixtures."""
    from cobolscope.parser.jcl_parser import parse_jcl_file

    jcl_dir = FIXTURES / "jcl"
    fixtures = sorted(jcl_dir.glob("*.jcl"))
    if len(fixtures) < 4:
        raise ValueError(f"Expected >= 4 JCL fixtures in {jcl_dir}")
    with TemporaryDirectory() as folder:
        base = Path(folder)
        for fixture in fixtures:
            out = base / f"{fixture.stem}.json"
            subprocess.run([candidate, fixture, "--graph", "-o", out], check=True, capture_output=True)
            native = json.loads(out.read_bytes())
            py = parse_jcl_file(fixture).to_dict()
            for key in ("job_name", "job_card", "joblib", "comments", "source_file"):
                if native.get(key) != py.get(key, [] if key in ("joblib", "comments") else {} if key == "job_card" else None):
                    raise ValueError(f"{fixture.name} {key} mismatch: native={native.get(key)} python={py.get(key)}")
            py_steps = py.get("steps", [])
            if len(native["steps"]) != len(py_steps):
                raise ValueError(f"{fixture.name} step count mismatch")
            for ns, ps in zip(native["steps"], py_steps):
                for key in ("name", "step_type", "target", "proc_name", "actual_program", "db2_plan", "parm", "cond", "steplib", "comments"):
                    expected = ps.get(key, [] if key in ("steplib", "comments") else None)
                    if ns.get(key) != expected:
                        raise ValueError(f"{fixture.name} step {ps.get('name')} {key} mismatch: native={ns.get(key)} python={expected}")
                py_dds = ps.get("dd_statements", [])
                if len(ns["dd_statements"]) != len(py_dds):
                    raise ValueError(f"{fixture.name} step {ps.get('name')} DD count mismatch")
                for nd, pd in zip(ns["dd_statements"], py_dds):
                    for key in ("dd_name", "dsn", "base_dsn", "gdg_generation", "disp", "io_type", "is_temporary", "unit", "space", "sysout", "sysin_data", "is_concatenation"):
                        default = [] if key == "disp" else False if key in ("is_temporary", "is_concatenation") else None
                        expected = pd.get(key, default)
                        if nd.get(key) != expected:
                            raise ValueError(f"{fixture.name} {ps.get('name')}.{pd.get('dd_name')} {key} mismatch: native={nd.get(key)} python={expected}")
    print(f"Verified exact JCL differential parity across {len(fixtures)} multi-step fixtures")


def jcl_portal_and_dsn(candidate):
    """Verify end-to-end JCL discovery in portals, manifest jcl_invocations, and DSN bindings in record-csv/xlsx."""
    with TemporaryDirectory() as folder:
        base = Path(folder)
        src = base / "src"
        src.mkdir()
        cbl = src / "ACCTREP.cbl"
        cbl.write_text(
            "       IDENTIFICATION DIVISION.\n"
            "       PROGRAM-ID. ACCTREP.\n"
            "       ENVIRONMENT DIVISION.\n"
            "       INPUT-OUTPUT SECTION.\n"
            "       FILE-CONTROL.\n"
            "           SELECT CUST-IN ASSIGN TO UT-S-CUSTIN.\n"
            "           SELECT REP-OUT ASSIGN TO REPOUT.\n"
            "       DATA DIVISION.\n"
            "       FILE SECTION.\n"
            "       FD  CUST-IN.\n"
            "       01  CUST-REC PIC X(25).\n"
            "       FD  REP-OUT.\n"
            "       01  REP-REC PIC X(80).\n"
            "       PROCEDURE DIVISION.\n"
            "       MAIN-PARA.\n"
            "           OPEN INPUT CUST-IN OUTPUT REP-OUT\n"
            "           READ CUST-IN\n"
            "           WRITE REP-REC\n"
            "           CLOSE CUST-IN REP-OUT\n"
            "           GOBACK.\n",
            encoding="ascii",
        )
        jcl = src / "NIGHTLY.jcl"
        jcl.write_text(
            "//NIGHTLY  JOB (ACCT999),'NIGHTLY',CLASS=A,MSGCLASS=X,NOTIFY=OPER1\n"
            "//STEP01   EXEC PGM=ACCTREP\n"
            "//CUSTIN   DD DSN=BANK.PROD.CUSTOMER.MASTER,DISP=SHR\n"
            "//REPOUT   DD DSN=BANK.DAILY.REPORT,DISP=(NEW,CATLG,DELETE)\n",
            encoding="ascii",
        )
        rec_csv = base / "records.csv"
        subprocess.run([candidate, cbl, "--dict", "--dict-format", "record-csv", "--jcl", jcl, "-o", rec_csv], check=True)
        rows = facts(rec_csv)["rows"]
        dsn_col = rows[0].index("DSN")
        observed_dsns = {row[dsn_col] for row in rows[1:]}
        if observed_dsns != {"BANK.PROD.CUSTOMER.MASTER", "BANK.DAILY.REPORT"}:
            raise ValueError(f"Unexpected record-csv DSNs: {observed_dsns}")

        wb = base / "records.xlsx"
        subprocess.run([candidate, cbl, "--dict", "--dict-format", "xlsx", "--jcl", jcl, "-o", wb], check=True)
        overview = workbook_cells(wb)["Overview"]
        if ("inlineStr", "BANK.PROD.CUSTOMER.MASTER") not in overview.values() or ("inlineStr", "BANK.DAILY.REPORT") not in overview.values():
            raise ValueError(f"Missing DSN in XLSX Overview: {overview}")

        site = base / "portal"
        cache_dir = base / "cache"
        overlap_jcl = src / ".." / "src" / "NIGHTLY.jcl"
        subprocess.run(
            [candidate, src, "--portal", "--graph", "--include-xlsx", "--cache-dir", cache_dir, "-J", overlap_jcl, "--jobs", "2", "-v", "-o", site],
            check=True,
        )
        manifest = json.loads((site / "manifest.json").read_bytes())
        if len(manifest["jobs"]) != 1 or manifest["jobs"][0]["job_name"] != "NIGHTLY":
            raise ValueError(f"Unexpected jobs manifest: {manifest['jobs']}")
        if manifest["programs"][0]["jcl_invocations"] != [{"job_name": "NIGHTLY", "step_name": "STEP01"}]:
            raise ValueError(f"Unexpected jcl_invocations: {manifest['programs'][0]}")
        if 'id="btn-scope-jobs"' not in (site / "index.html").read_text(encoding="utf-8"):
            raise ValueError("Missing JCL Jobs scope selector in portal index.html")
        job_js = (site / manifest["jobs"][0]["artifacts"]["unit_data"]).read_text(encoding="utf-8")
        if "BANK.PROD.CUSTOMER.MASTER" not in job_js or "BANK.DAILY.REPORT" not in job_js:
            raise ValueError("Job unit payload missing DSNs")

        # Separate OS process with multi-key JOB card must hit warm cache under --include-xlsx.
        warm_site = base / "portal-warm"
        warm = subprocess.run(
            [candidate, src, "--portal", "--graph", "--include-xlsx", "--cache-dir", cache_dir, "-v", "-o", warm_site],
            check=True,
            capture_output=True,
            text=True,
        )
        if "1 reused" not in warm.stderr:
            raise ValueError(f"Expected warm cache hit with multi-key JOB card + --include-xlsx, got stderr: {warm.stderr!r}")
        print("Verified JCL portal units, manifest invocations, warm cache reuse, and record-csv/xlsx DSN bindings")


if __name__ == "__main__":
    for directory, include, names in CASES:
        for name in names.split():
            compare(Path(sys.argv[1]).resolve(), directory / f"{name}.cbl", include)
    compare_exports(Path(sys.argv[1]).resolve())
    compare_records(Path(sys.argv[1]).resolve())
    portal_smoke(Path(sys.argv[1]).resolve())
    portal_refresh(Path(sys.argv[1]).resolve())
    portal_parallel(Path(sys.argv[1]).resolve())
    portal_ops(Path(sys.argv[1]).resolve())
    rules_cli(Path(sys.argv[1]).resolve())
    jcl_differential(Path(sys.argv[1]).resolve())
    jcl_portal_and_dsn(Path(sys.argv[1]).resolve())
