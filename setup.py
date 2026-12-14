from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from setuptools import Distribution, setup
from setuptools.command.build_py import build_py as _build_py

ROOT = Path(__file__).resolve().parent
NATIVE_BUILD = ROOT / "scripts" / "build_native.py"
NATIVE_RECEIPT = ROOT / "build" / "provenance" / "native.json"


def _skip_native_build() -> bool:
    skip = os.environ.get("COBOLSCOPE_SKIP_NATIVE_BUILD", "").strip().lower() in ("1", "true", "yes")
    if skip and os.environ.get("COBOLSCOPE_STRICT_BUILD") == "1":
        raise RuntimeError("COBOLSCOPE_SKIP_NATIVE_BUILD is forbidden for strict builds.")
    return skip


def _receipt_mode() -> list[str]:
    if os.environ.get("COBOLSCOPE_STRICT_BUILD") == "1":
        return []
    return ["--allow-non-strict-receipt"]


def _ensure_native_parser() -> Path | None:
    strict = os.environ.get("COBOLSCOPE_STRICT_BUILD") == "1"
    if _skip_native_build():
        return None
    command = [sys.executable, str(NATIVE_BUILD)]
    verify_command = command + ["--verify-only", *_receipt_mode()]
    result = subprocess.run(verify_command, cwd=ROOT, stdout=subprocess.PIPE, text=True)
    if strict and result.returncode != 3:
        result.check_returncode()
    if result.returncode:
        subprocess.run(command + (["--strict"] if strict else []), cwd=ROOT, check=True)
        result = subprocess.run(verify_command, cwd=ROOT, stdout=subprocess.PIPE, text=True, check=True)
    return Path(result.stdout.strip())


class BuildPyWithNative(_build_py):
    def run(self) -> None:
        self.native_parser = _ensure_native_parser()
        super().run()
        if self.native_parser is not None and not self.editable_mode:
            dest = Path(self.build_lib) / "cobolscope" / "bin"
            dest.mkdir(parents=True, exist_ok=True)
            for filename in ("cobol-rs", "cobol-rs.exe"):
                if filename != self.native_parser.name:
                    (dest / filename).unlink(missing_ok=True)
            shutil.copy2(self.native_parser, dest)

    def find_data_files(self, package, src_dir):
        files = super().find_data_files(package, src_dir)
        if getattr(self, "native_parser", None) is not None and package == "cobolscope":
            files = [name for name in files if Path(name).relative_to(src_dir).parts[0] != "bin"]
        return files


class PlatformDistribution(Distribution):
    def has_ext_modules(self) -> bool:
        return True


cmdclass: dict = {"build_py": BuildPyWithNative}

try:
    from setuptools.command.bdist_wheel import bdist_wheel as _bdist_wheel
except ImportError:  # pragma: no cover
    try:
        from wheel.bdist_wheel import bdist_wheel as _bdist_wheel
    except ImportError:
        _bdist_wheel = None

if _bdist_wheel is not None:

    class PlatformBdistWheel(_bdist_wheel):
        def run(self) -> None:
            skip_native = _skip_native_build()
            if self.skip_build and not skip_native:
                subprocess.run(
                    [sys.executable, str(NATIVE_BUILD), "--verify-only", *_receipt_mode()], cwd=ROOT, check=True,
                )
            super().run()
            if not skip_native:
                _, _, wheel = self.distribution.dist_files[-1]
                subprocess.run(
                    [
                        sys.executable, str(ROOT / "scripts" / "verify_package.py"), wheel,
                        "--receipt", str(NATIVE_RECEIPT), *_receipt_mode(),
                    ],
                    cwd=ROOT,
                    check=True,
                )

        def get_tag(self) -> tuple[str, str, str]:
            _, _, plat = super().get_tag()
            override = os.environ.get("COBOLSCOPE_WHEEL_PLAT", "").strip()
            if override:
                plat = override
            elif (
                plat.startswith("macosx_")
                and plat.endswith("_universal2")
                and not self.plat_name_supplied
                and not _skip_native_build()
            ):
                # The build verifies the receipt before setuptools selects the tag.
                target = json.loads(NATIVE_RECEIPT.read_text(encoding="utf-8"))["target"]
                _, major, minor, _ = plat.split("_")
                if target == "aarch64-apple-darwin":
                    if (int(major), int(minor)) < (11, 0):
                        major, minor = "11", "0"
                    plat = f"macosx_{major}_{minor}_arm64"
                elif target == "x86_64-apple-darwin":
                    plat = f"macosx_{major}_{minor}_x86_64"
            elif plat == "linux_x86_64":
                plat = "manylinux_2_17_x86_64.manylinux2014_x86_64"
            elif plat == "linux_aarch64":
                plat = "manylinux_2_17_aarch64.manylinux2014_aarch64"
            return ("py3", "none", plat)

    cmdclass["bdist_wheel"] = PlatformBdistWheel


setup(
    distclass=PlatformDistribution,
    cmdclass=cmdclass,
)
