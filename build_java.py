"""Compile the Java bridge and safely update the bundled ProLeap JAR."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
JAVA_SOURCES = sorted((ROOT / "java").rglob("*.java"))
JAR_PATH = ROOT / "cobolscope" / "lib" / "proleap-cobol-parser.jar"
MAVEN_PROLEAP_JAR = ROOT / "proleap-cobol-parser" / "target" / "proleap-cobol-parser-4.0.0.jar"


def require_javac() -> str:
    executable = shutil.which("javac")
    if executable is None:
        raise SystemExit("Required JDK tool 'javac' was not found on PATH.")
    return executable


def sync_grammar_classes() -> None:
    if not MAVEN_PROLEAP_JAR.exists():
        print(f"Maven ProLeap JAR not found at {MAVEN_PROLEAP_JAR}; skipping grammar sync.")
        return

    print(f"Syncing ANTLR grammar and ASG classes from {MAVEN_PROLEAP_JAR}...")
    maven_entries: dict[str, bytes] = {}
    with zipfile.ZipFile(MAVEN_PROLEAP_JAR, "r") as mz:
        for name in mz.namelist():
            if name.startswith("io/proleap/") or name.endswith(".tokens"):
                maven_entries[name] = mz.read(name)

    temp_jar = JAR_PATH.with_suffix(".jar.sync.tmp")
    seen: set[str] = set()
    with zipfile.ZipFile(JAR_PATH, "r") as source, zipfile.ZipFile(temp_jar, "w") as destination:
        for info in source.infolist():
            if info.filename in maven_entries or info.filename in seen:
                continue
            seen.add(info.filename)
            destination.writestr(info, source.read(info.filename))
        for name, data in maven_entries.items():
            destination.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
    os.replace(temp_jar, JAR_PATH)
    print(f"Successfully synced {len(maven_entries)} grammar/ASG entries into {JAR_PATH}")


def update_jar(classes_dir: Path) -> None:
    compiled = {
        path.relative_to(classes_dir).as_posix(): path
        for path in classes_dir.rglob("*.class")
    }
    temp_jar = JAR_PATH.with_suffix(".jar.tmp")
    seen: set[str] = set()
    try:
        with zipfile.ZipFile(JAR_PATH, "r") as source, zipfile.ZipFile(
            temp_jar, "w"
        ) as destination:
            for info in source.infolist():
                if info.filename in compiled or info.filename in seen:
                    continue
                seen.add(info.filename)
                destination.writestr(info, source.read(info.filename))
            for archive_name, class_file in compiled.items():
                destination.write(
                    class_file, archive_name, compress_type=zipfile.ZIP_DEFLATED
                )
        os.replace(temp_jar, JAR_PATH)
    finally:
        temp_jar.unlink(missing_ok=True)


def main() -> int:
    import sys
    if not JAR_PATH.exists():
        raise SystemExit(f"Bundled ProLeap JAR not found: {JAR_PATH}")
    if not JAVA_SOURCES:
        raise SystemExit(f"No Java sources found under {ROOT / 'java'}")

    sync_requested = "--sync-grammar" in sys.argv or os.environ.get("COBOLSCOPE_SYNC_GRAMMAR") == "1"
    if sync_requested:
        sync_grammar_classes()

    javac = require_javac()
    with tempfile.TemporaryDirectory(prefix="cobolscope-java-") as temp_dir:
        classes_dir = Path(temp_dir)
        print(f"Compiling {len(JAVA_SOURCES)} Java source files with Java 17...")
        subprocess.run(
            [
                javac,
                "--release",
                "17",
                "-cp",
                str(JAR_PATH),
                "-d",
                str(classes_dir),
                *(str(source) for source in JAVA_SOURCES),
            ],
            check=True,
        )
        update_jar(classes_dir)

        # If lib/ exists, also synchronize classes to avoid stale classpath overrides
        lib_dir = ROOT / "lib"
        if lib_dir.exists():
            for class_file in classes_dir.rglob("*.class"):
                rel_path = class_file.relative_to(classes_dir)
                dest = lib_dir / rel_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(class_file, dest)

    print(f"Updated Java bridge classes in {JAR_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
