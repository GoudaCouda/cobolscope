"""
cobolscope.parser.runner - Native Rust parser subprocess runner and manifest batching.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

VALID_FORMATS = ("FIXED", "TANDEM", "VARIABLE")
_NATIVE_EXE_NAMES = (
    ("cobol-rs.exe", "cobolscope-parser.exe")
    if os.name == "nt"
    else ("cobol-rs", "cobolscope-parser")
)


def find_native_parser(explicit_parser: Optional[Union[str, Path]] = None) -> Path:
    """Locate the cobol-rs native parser executable.

    Resolution order:
    1. Explicit path argument (`--native-parser`)
    2. `COBOLSCOPE_NATIVE_PARSER` environment variable
    3. Bundled binary in `cobolscope/bin/`
    4. Executable on `PATH`
    """
    if explicit_parser is not None:
        return Path(explicit_parser).resolve(strict=True)

    env_parser = os.environ.get("COBOLSCOPE_NATIVE_PARSER", "").strip()
    if env_parser:
        return Path(env_parser).resolve(strict=True)

    pkg_dir = Path(__file__).resolve().parent.parent
    for exe_name in _NATIVE_EXE_NAMES:
        for cand in (pkg_dir / "bin" / exe_name, pkg_dir.parent / "cobol-rs" / "target" / "release" / exe_name):
            if cand.is_file():
                return cand.resolve()

    for exe_name in _NATIVE_EXE_NAMES:
        on_path = shutil.which(exe_name)
        if on_path:
            return Path(on_path).resolve()

    raise FileNotFoundError(
        "Could not locate cobol-rs native parser executable. "
        "Run scripts/build_native.py, set COBOLSCOPE_NATIVE_PARSER, "
        "or pass --native-parser."
    )


@functools.lru_cache(maxsize=8)
def _binary_fingerprint(resolved_path: Path, size: int, mtime_ns: int) -> str:
    hasher = hashlib.sha256()
    with open(resolved_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def _parser_identity(executable: Path) -> str:
    stat = executable.stat()
    digest = _binary_fingerprint(executable, stat.st_size, stat.st_mtime_ns)
    return f"cobol-rs:{executable.name}:{digest[:16]}"


def _parse_native(
    executable: Path,
    source: Path,
    format: str,
    copybook_dirs: Optional[List[Union[str, Path]]],
    copybook_exts: Optional[List[str]],
    ignore_syntax_errors: bool,
) -> Dict[str, Any]:
    cmd = [str(executable), str(source), "--format", format]
    for directory in copybook_dirs or []:
        cmd.extend(["-I", str(Path(directory).resolve())])
    if copybook_exts:
        cmd.extend(["--copybook-ext", ",".join(copybook_exts)])
    if ignore_syntax_errors:
        cmd.append("--ignore-syntax-errors")
    result = subprocess.run(cmd, capture_output=True, encoding="utf-8")
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(
            f"Native COBOL parser failed: {result.stderr.strip() or result.returncode}"
        )
    return json.loads(result.stdout)


def parse(
    input_file: Union[str, Path],
    format: str = "FIXED",
    copybook_dirs: Optional[List[Union[str, Path]]] = None,
    copybook_exts: Optional[List[str]] = None,
    ignore_syntax_errors: bool = False,
    cache_manager: Optional[Any] = None,
    native_parser: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Parse a COBOL source file and return Canonical IR v3 as a Python dict."""
    file_path = Path(input_file).resolve()
    if not file_path.exists():
        raise FileNotFoundError(f"Input file not found: {file_path}")

    fmt = format.upper()
    if fmt not in VALID_FORMATS:
        raise ValueError(f"Invalid format '{format}'. Must be one of {VALID_FORMATS}")

    executable = find_native_parser(native_parser)
    config = {
        "parser": _parser_identity(executable),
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

    data = _parse_native(
        executable, file_path, fmt, copybook_dirs, copybook_exts, ignore_syntax_errors
    )

    if cache_manager and getattr(cache_manager, "enabled", False):
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", encoding="utf-8", delete=False
        ) as tmp_file:
            tmp_output_path = Path(tmp_file.name)
            json.dump(data, tmp_file)
        try:
            cache_manager.store_cached_ir(file_path, tmp_output_path, config)
        finally:
            tmp_output_path.unlink(missing_ok=True)

    return data


def parse_batch(
    input_files: List[Union[str, Path]],
    output_dir: Union[str, Path],
    format: str = "FIXED",
    copybook_dirs: Optional[List[Union[str, Path]]] = None,
    copybook_exts: Optional[List[str]] = None,
    ignore_syntax_errors: bool = False,
    on_progress: Optional[Callable[[str, str], None]] = None,
    native_parser: Optional[Union[str, Path]] = None,
) -> Dict[str, Path]:
    """Parse multiple COBOL source files in parallel via cobol-rs --manifest mode."""
    if not input_files:
        return {}

    fmt = format.upper()
    if fmt not in VALID_FORMATS:
        raise ValueError(f"Invalid format '{format}'. Must be one of {VALID_FORMATS}")

    executable = find_native_parser(native_parser)
    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    unique_sources = list(dict.fromkeys(Path(f).resolve() for f in input_files if Path(f).resolve().exists()))
    if not unique_sources:
        return {}

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", delete=False, encoding="utf-8"
    ) as manifest_file:
        for source in unique_sources:
            manifest_file.write(f"{source}\n")
        manifest_path = Path(manifest_file.name)

    staging_dir = Path(tempfile.mkdtemp(prefix=".cobolrs_batch_", dir=out_path))
    try:
        cmd = [
            str(executable),
            "--manifest",
            str(manifest_path),
            fmt,
            "--output-dir",
            str(staging_dir),
        ]
        for cp_dir in copybook_dirs or []:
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
            encoding="utf-8",
            bufsize=1,
        )

        stderr_lines: List[str] = []

        def stream_stderr() -> None:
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
            raise RuntimeError(
                f"Native batch parser failed (exit code {proc.returncode}):\n{err_msg}"
            )

        stem_counts: Dict[str, int] = {}
        for source in unique_sources:
            stem = source.stem or "program"
            stem_counts[stem] = stem_counts.get(stem, 0) + 1

        results: Dict[str, Path] = {}
        for idx, source in enumerate(unique_sources):
            stem = source.stem or "program"
            staged = staging_dir / f"{idx:04}_{stem}.json"
            if staged.is_file():
                if stem_counts[stem] > 1:
                    digest = hashlib.sha256(os.fsencode(source)).hexdigest()
                    out_name = f"{stem}_{digest[:8]}.json"
                else:
                    out_name = f"{stem}.json"
                destination = out_path / out_name
                staged.replace(destination)
                results[str(source)] = destination

        return results
    finally:
        manifest_path.unlink(missing_ok=True)
        shutil.rmtree(staging_dir, ignore_errors=True)
