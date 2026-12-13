from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from setuptools import Distribution, setup
from setuptools.command.build_py import build_py as _build_py

ROOT = Path(__file__).resolve().parent
EXE_NAME = "cobol-rs.exe" if os.name == "nt" else "cobol-rs"


def _ensure_native_parser() -> None:
    if os.environ.get("COBOLSCOPE_SKIP_NATIVE_BUILD", "").strip() in ("1", "true", "yes"):
        return
    dest = ROOT / "cobolscope" / "bin" / EXE_NAME
    if dest.is_file():
        return
    build_script = ROOT / "scripts" / "build_native.py"
    if not build_script.is_file():
        raise RuntimeError(f"Missing {build_script}; cannot stage {EXE_NAME}.")
    subprocess.run([sys.executable, str(build_script)], cwd=ROOT, check=True)


class BuildPyWithNative(_build_py):
    def run(self) -> None:
        _ensure_native_parser()
        super().run()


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
        def get_tag(self) -> tuple[str, str, str]:
            _, _, plat = super().get_tag()
            override = os.environ.get("COBOLSCOPE_WHEEL_PLAT", "").strip()
            if override:
                plat = override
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
