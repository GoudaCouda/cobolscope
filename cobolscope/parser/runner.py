"""
cobolscope.parser.runner - Java subprocess runner and classpath resolver for ProLeap parser.
"""

import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

VALID_FORMATS = ("FIXED", "TANDEM", "VARIABLE")
JAVA_MAIN_CLASS = "ProLeapCliRunner"

# Tuned JVM defaults to prevent heap re-allocation and GC stalls during heavy AST construction
DEFAULT_JAVA_ARGS = ["-Xms2g", "-Xmx4g", "-XX:+UseG1GC"]


def resolve_java_args(extra_java_args: Optional[List[str]] = None) -> List[str]:
    """
    Resolves the complete list of JVM arguments for ProLeap subprocess execution.
    Merges DEFAULT_JAVA_ARGS with COBOLSCOPE_JAVA_ARGS (environment variable)
    and any caller-specified extra_java_args.
    """
    resolved: List[str] = list(DEFAULT_JAVA_ARGS)
    env_args = os.environ.get("COBOLSCOPE_JAVA_ARGS", "").strip()
    if env_args:
        resolved.extend(env_args.split())
    if extra_java_args:
        resolved.extend(extra_java_args)
    return resolved


def build_jfr_args(profile_jfr: Optional[Union[str, Path]] = None) -> List[str]:
    """Constructs Java Flight Recorder (JFR) JVM startup arguments if profile_jfr is specified."""
    if not profile_jfr:
        return []
    p = Path(profile_jfr).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    return [f"-XX:StartFlightRecording=filename={p},settings=profile"]



def find_jar(explicit_jar: Optional[Union[str, Path]] = None) -> Path:
    """Locate the proleap-cobol-parser jar."""
    if explicit_jar:
        jar_path = Path(explicit_jar)
        if not jar_path.exists():
            raise FileNotFoundError(f"Specified jar not found: {jar_path}")
        return jar_path

    env_jar = os.environ.get("PROLEAP_JAR")
    if env_jar and Path(env_jar).exists():
        return Path(env_jar)

    pkg_dir = Path(__file__).resolve().parent.parent
    candidates = [
        pkg_dir / "lib" / "proleap-cobol-parser.jar",
        pkg_dir / "proleap-cobol-parser.jar",
        pkg_dir.parent / "lib" / "proleap-cobol-parser.jar",
        pkg_dir.parent / "lib" / "proleap-fat.jar",
    ]
    for cand in candidates:
        if cand.exists():
            return cand

    raise FileNotFoundError(
        "Could not locate proleap-cobol-parser.jar. "
        "Provide it via --jar, the PROLEAP_JAR environment variable, "
        "or place it in the ./lib or cobolscope/lib directory."
    )


def find_runner_classpath(explicit_cp: Optional[Union[str, Path]] = None) -> Optional[Path]:
    """Locate the directory containing ProLeapCliRunner.class if not bundled in jar."""
    if explicit_cp:
        cp_path = Path(explicit_cp)
        if not cp_path.exists():
            raise FileNotFoundError(f"Specified runner classpath not found: {cp_path}")
        return cp_path

    env_cp = os.environ.get("PROLEAP_RUNNER_CP")
    if env_cp and Path(env_cp).exists():
        return Path(env_cp)

    pkg_dir = Path(__file__).resolve().parent.parent
    candidates = [
        pkg_dir / "lib",
        pkg_dir.parent / "lib",
    ]
    for cand in candidates:
        if cand.exists() and (cand / "ProLeapCliRunner.class").exists():
            return cand

    return None


def check_java_available(java_exe: str = "java") -> None:
    """Verify that a Java runtime is on the PATH."""
    try:
        subprocess.run(
            [java_exe, "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        raise EnvironmentError(
            "Java runtime not found. Please install Java (JRE/JDK 17+) "
            "and ensure 'java' is on your PATH."
        )


def build_classpath(runner_dir: Optional[Path], jar_path: Path) -> str:
    """Construct classpath with runner class directory before or with the jar."""
    if runner_dir and runner_dir.exists():
        sep = ";" if os.name == "nt" else ":"
        return f"{runner_dir}{sep}{jar_path}"
    return str(jar_path)



def parse(
    input_file: Union[str, Path],
    format: str = "FIXED",
    copybook_dirs: Optional[List[Union[str, Path]]] = None,
    copybook_exts: Optional[List[str]] = None,
    ignore_syntax_errors: bool = False,
    jar_path: Optional[Union[str, Path]] = None,
    runner_cp: Optional[Union[str, Path]] = None,
    java_exe: str = "java",
    extra_java_args: Optional[List[str]] = None,
    cache_manager: Optional[Any] = None,
    profile_jfr: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """
    Parse a COBOL source file and return the Canonical IR representation as a Python dict.

    Args:
        input_file: Path to COBOL file.
        format: COBOL source format ("FIXED", "TANDEM", or "VARIABLE").
        copybook_dirs: Optional list of directories containing copybooks.
        copybook_exts: Optional list of file extensions for copybooks.
        ignore_syntax_errors: Whether to ignore minor syntax errors during parsing.
        jar_path: Optional path to proleap jar.
        runner_cp: Optional path to compiled ProLeapCliRunner directory.
        java_exe: Java executable name/path.
        extra_java_args: Optional list of JVM options (e.g. ['-Xmx2g']).
        cache_manager: Optional CacheManager instance to check/store cached IR.

    Returns:
        Dict containing programId, dataDictionary, sections, and paragraphs.
    """
    file_path = Path(input_file).resolve()
    if not file_path.exists():
        raise FileNotFoundError(f"Input file not found: {file_path}")

    fmt = format.upper()
    if fmt not in VALID_FORMATS:
        raise ValueError(f"Invalid format '{format}'. Must be one of {VALID_FORMATS}")

    config = {
        "format": fmt,
        "copybook_dirs": [str(Path(d).resolve()) for d in copybook_dirs] if copybook_dirs else [],
        "copybook_exts": list(copybook_exts) if copybook_exts else [],
        "ignore_syntax_errors": ignore_syntax_errors,
    }

    if cache_manager and getattr(cache_manager, "enabled", False):
        cached_file = cache_manager.get_cached_ir(file_path, config)
        if cached_file and cached_file.is_file():
            try:
                with open(cached_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass

    check_java_available(java_exe)
    resolved_jar = find_jar(jar_path)
    resolved_cp = find_runner_classpath(runner_cp)
    classpath = build_classpath(resolved_cp, resolved_jar)

    # Use a temp file for JSON output to avoid pipe buffer issues with large ASTs
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp_file:
        tmp_output_path = Path(tmp_file.name)

    try:
        final_java_args = resolve_java_args(extra_java_args)
        final_java_args.extend(build_jfr_args(profile_jfr))

        cmd = [java_exe]
        cmd.extend(final_java_args)
        cmd.extend(["-cp", classpath, JAVA_MAIN_CLASS, str(file_path), fmt, str(tmp_output_path)])

        if copybook_dirs:
            for cp_dir in copybook_dirs:
                cmd.extend(["-I", str(Path(cp_dir).resolve())])
        if copybook_exts:
            cmd.extend(["--copybook-ext", ",".join(copybook_exts)])
        if ignore_syntax_errors:
            cmd.append("--ignore-syntax-errors")

        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        if result.returncode != 0:
            err_msg = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(f"ProLeap parser failed (exit code {result.returncode}):\n{err_msg}")

        with open(tmp_output_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        if cache_manager and getattr(cache_manager, "enabled", False):
            cache_manager.store_cached_ir(file_path, tmp_output_path, config)

        return data

    finally:
        if tmp_output_path.exists():
            try:
                os.remove(tmp_output_path)
            except OSError:
                pass


def parse_batch(
    input_files: List[Union[str, Path]],
    output_dir: Union[str, Path],
    format: str = "FIXED",
    copybook_dirs: Optional[List[Union[str, Path]]] = None,
    copybook_exts: Optional[List[str]] = None,
    ignore_syntax_errors: bool = False,
    jar_path: Optional[Union[str, Path]] = None,
    runner_cp: Optional[Union[str, Path]] = None,
    java_exe: str = "java",
    extra_java_args: Optional[List[str]] = None,
    on_progress: Optional[Callable[[str, str], None]] = None,
    profile_jfr: Optional[Union[str, Path]] = None,
) -> Dict[str, Path]:
    """
    Parse multiple COBOL source files in a single JVM run and write Canonical IR JSON files.

    Args:
        input_files: List of file paths to parse.
        output_dir: Destination folder to write parsed JSON files.
        format: COBOL source format ("FIXED", "TANDEM", or "VARIABLE").
        copybook_dirs: Optional list of directories containing copybooks.
        copybook_exts: Optional list of file extensions for copybooks.
        ignore_syntax_errors: Whether to ignore minor syntax errors.
        jar_path: Optional path to proleap jar.
        runner_cp: Optional path to compiled ProLeapCliRunner directory.
        java_exe: Java executable name/path.
        extra_java_args: Optional list of JVM options.
        on_progress: Optional callback invoked with (channel, line) as progress updates arrive in real-time.

    Returns:
        Dict mapping source file path string to generated output JSON Path.
    """
    if not input_files:
        return {}

    fmt = format.upper()
    if fmt not in VALID_FORMATS:
        raise ValueError(f"Invalid format '{format}'. Must be one of {VALID_FORMATS}")

    check_java_available(java_exe)
    resolved_jar = find_jar(jar_path)
    resolved_cp = find_runner_classpath(runner_cp)
    classpath = build_classpath(resolved_cp, resolved_jar)

    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as manifest_file:
        for f in input_files:
            p = Path(f).resolve()
            if p.exists():
                manifest_file.write(str(p) + "\n")
        manifest_path = Path(manifest_file.name)

    try:
        final_java_args = resolve_java_args(extra_java_args)
        final_java_args.extend(build_jfr_args(profile_jfr))

        cmd = [java_exe]
        cmd.extend(final_java_args)
        cmd.extend([
            "-cp", classpath, JAVA_MAIN_CLASS,
            "--manifest", str(manifest_path),
            fmt,
            "--output-dir", str(out_path)
        ])

        if copybook_dirs:
            for cp_dir in copybook_dirs:
                cmd.extend(["-I", str(Path(cp_dir).resolve())])
        if copybook_exts:
            cmd.extend(["--copybook-ext", ",".join(copybook_exts)])
        if ignore_syntax_errors:
            cmd.append("--ignore-syntax-errors")

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        stderr_lines: List[str] = []

        def stream_stderr():
            if proc.stderr:
                try:
                    for line in proc.stderr:
                        s = line.rstrip()
                        if s:
                            stderr_lines.append(s)
                            if on_progress:
                                on_progress("stderr", s)
                finally:
                    proc.stderr.close()

        err_thread = threading.Thread(target=stream_stderr, daemon=True)
        err_thread.start()

        if proc.stdout:
            try:
                for line in proc.stdout:
                    s = line.rstrip()
                    if s and on_progress:
                        on_progress("stdout", s)
            finally:
                proc.stdout.close()

        proc.wait()
        err_thread.join(timeout=2.0)

        if proc.returncode != 0:
            err_msg = "\n".join(stderr_lines).strip()
            raise RuntimeError(f"ProLeap batch parser failed (exit code {proc.returncode}):\n{err_msg}")

        results: Dict[str, Path] = {}
        for f in input_files:
            p = Path(f).resolve()
            json_file = out_path / f"{p.stem}.json"
            if json_file.exists():
                results[str(p)] = json_file

        return results

    finally:
        if manifest_path.exists():
            try:
                os.remove(manifest_path)
            except OSError:
                pass

