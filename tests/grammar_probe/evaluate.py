import os
from pathlib import Path
import subprocess
import sys

area = Path(__file__).resolve().parent
exe = Path(sys.argv[1]).resolve()
inputs = area / "oracle-inputs"
env = dict(os.environ, PATH="")
failures = 0
sources = sorted(inputs.glob("*.before-copy"))
if len(sources) != 9:
    raise SystemExit(f"Expected nine oracle inputs in {inputs}, found {len(sources)}")
for source in sources:
    format_input = source.with_suffix(".after-copy")
    checks = []
    for operation, path, required in [
        ("preprocess", source, "(copyStatement" if source.name.startswith("COPYDEMO.") else "(startRule"),
        ("parse", format_input, "(procedureDivision"),
    ]:
        result = subprocess.run([str(exe), operation, str(path)], capture_output=True, env=env, timeout=120)
        (path.parent / (path.name + ".tree")).write_bytes(result.stdout)
        ok = result.returncode == 0 and not result.stderr and required.encode() in result.stdout
        checks.append(ok)
        if not ok:
            print(f"{source.name}: {operation} rc={result.returncode}, stderr={result.stderr[:1200]!r}")
        if source.name.startswith(("BASIC.", "COPYDEMO.")) and operation == "parse":
            for rule in ("(dataDescriptionEntry", "(moveStatement"):
                assert rule.encode() in result.stdout, (path, rule)
    failures += checks.count(False)
    print(f"{source.name.removesuffix('.before-copy')}: directives={checks[0]}, syntax={checks[1]}")

invalid = area / "invalid.cbl"
invalid.write_text("IDENTIFICATION DIVISION. PROGRAM-ID. BAD. PROCEDURE DIVISION. MOVE TO.", encoding="utf-8")
bad = subprocess.run([str(exe), "parse", str(invalid)], capture_output=True, env=env, timeout=120)
assert bad.returncode != 0 or bad.stderr, "expected a syntax diagnostic"
print("Malformed input emitted a diagnostic.")
raise SystemExit(bool(failures))

