from __future__ import annotations

import io
import json
import shutil
import tarfile
from pathlib import Path

import pytest

from cobolscope.pipeline import AnalysisPipeline, PipelineConfig


def _make_wasm_tar_gz(js_bytes: bytes = b"export function parse_cobol() {}", wasm_bytes: bytes = b"\x00asm\x01\x00\x00\x00") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in [("wasm/cobol_rs.js", js_bytes), ("wasm/cobol_rs_bg.wasm", wasm_bytes)]:
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_resolve_wasm_assets_prefers_explicit_wasm_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cobolscope.wasm_assets import resolve_wasm_assets

    explicit_dir = tmp_path / "explicit"
    explicit_dir.mkdir()
    (explicit_dir / "cobol_rs.js").write_text("// explicit js", encoding="utf-8")
    (explicit_dir / "cobol_rs_bg.wasm").write_bytes(b"\x00asm-explicit")

    bundled_assets = tmp_path / "bundled_assets"
    (bundled_assets / "wasm").mkdir(parents=True)
    (bundled_assets / "wasm" / "cobol_rs.js").write_text("// bundled js", encoding="utf-8")
    (bundled_assets / "wasm" / "cobol_rs_bg.wasm").write_bytes(b"\x00asm-bundled")
    monkeypatch.setattr("cobolscope.wasm_assets.get_assets_dir", lambda: bundled_assets)

    js_path, wasm_path = resolve_wasm_assets(wasm_dir=explicit_dir, cache_dir=tmp_path / "cache")
    assert js_path == explicit_dir / "cobol_rs.js"
    assert wasm_path == explicit_dir / "cobol_rs_bg.wasm"


def test_resolve_wasm_assets_prompts_on_tty_and_aborts_on_decline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cobolscope.wasm_assets import resolve_wasm_assets

    empty_assets = tmp_path / "empty_assets"
    empty_assets.mkdir()
    monkeypatch.setattr("cobolscope.wasm_assets.get_assets_dir", lambda: empty_assets)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)

    prompts: list[str] = []

    def fake_input(prompt: str = "") -> str:
        prompts.append(prompt)
        return "n"

    monkeypatch.setattr("builtins.input", fake_input)

    with pytest.raises(RuntimeError, match="declined|aborted"):
        resolve_wasm_assets(cache_dir=tmp_path / "cache")

    assert len(prompts) == 1
    assert "[y/N]" in prompts[0]


def test_resolve_wasm_assets_fails_non_tty_without_yes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cobolscope.wasm_assets import resolve_wasm_assets

    empty_assets = tmp_path / "empty_assets"
    empty_assets.mkdir()
    monkeypatch.setattr("cobolscope.wasm_assets.get_assets_dir", lambda: empty_assets)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)

    with pytest.raises(RuntimeError, match="--yes"):
        resolve_wasm_assets(cache_dir=tmp_path / "cache")


def test_resolve_wasm_assets_downloads_and_extracts_with_yes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.request
    from cobolscope.wasm_assets import resolve_wasm_assets

    empty_assets = tmp_path / "empty_assets"
    empty_assets.mkdir()
    monkeypatch.setattr("cobolscope.wasm_assets.get_assets_dir", lambda: empty_assets)

    tar_bytes = _make_wasm_tar_gz(b"export const ok = 1;", b"\x00asm\x01\x00\x00\x00")
    requested_urls: list[str] = []

    class _FakeResponse(io.BytesIO):
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *args: object) -> None:
            self.close()

    def fake_urlopen(url: str) -> _FakeResponse:
        requested_urls.append(url)
        return _FakeResponse(tar_bytes)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    cache_dir = tmp_path / "wasm_cache"
    js_path, wasm_path = resolve_wasm_assets(yes=True, cache_dir=cache_dir)

    assert len(requested_urls) == 1
    assert "cobol-rs-wasm.tar.gz" in requested_urls[0]
    assert js_path == cache_dir / "cobol_rs.js"
    assert wasm_path == cache_dir / "cobol_rs_bg.wasm"
    assert js_path.read_text(encoding="utf-8") == "export const ok = 1;"
    assert wasm_path.read_bytes() == b"\x00asm\x01\x00\x00\x00"


def test_batch_portal_excludes_wasm_by_default_and_includes_on_enable_wasm(tmp_path: Path) -> None:
    fixtures_dir = Path(__file__).resolve().parent / "fixtures" / "bank_of_z"
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    shutil.copy2(fixtures_dir / "cobol" / "INQACC.cbl", src_dir / "INQACC.cbl")

    copy_dir = tmp_path / "copy"
    shutil.copytree(fixtures_dir / "copy", copy_dir)
    # Add a harmless comment containing </script> to verify </ escaping in data/copybooks.js
    sortcode_cpy = copy_dir / "SORTCODE.cpy"
    sortcode_cpy.write_text(
        sortcode_cpy.read_text(encoding="utf-8") + "\n      * </script> test escape\n",
        encoding="utf-8",
    )

    wasm_dir = tmp_path / "wasm_src"
    wasm_dir.mkdir()
    (wasm_dir / "cobol_rs.js").write_text("// stub cobol_rs.js", encoding="utf-8")
    (wasm_dir / "cobol_rs_bg.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")

    # 1. Default build: no WASM, no copybooks.js, no wasm_enabled/demo_mode
    default_out = tmp_path / "out_default"
    default_cfg = PipelineConfig(
        copybook_dirs=[copy_dir],
        generate_graph=True,
        generate_dictionary=True,
        no_cache=True,
    )
    default_res = AnalysisPipeline.run(target=src_dir, config=default_cfg, output_dir=default_out)
    assert default_res.exit_code == 0
    assert not (default_out / "assets" / "wasm").exists()
    assert not (default_out / "data" / "copybooks.js").exists()
    default_manifest = json.loads((default_out / "manifest.json").read_text(encoding="utf-8"))
    assert "wasm_enabled" not in default_manifest["batch_summary"]
    assert "demo_mode" not in default_manifest["batch_summary"]
    assert "data/copybooks.js" not in (default_out / "index.html").read_text(encoding="utf-8")

    # 2. --demo (implies enable_wasm=True) + --wasm-dir
    demo_out = tmp_path / "out_demo"
    demo_cfg = PipelineConfig(
        copybook_dirs=[copy_dir],
        generate_graph=True,
        generate_dictionary=True,
        no_cache=True,
        demo_mode=True,
        wasm_dir=wasm_dir,
    )
    assert demo_cfg.enable_wasm is True
    demo_res = AnalysisPipeline.run(target=src_dir, config=demo_cfg, output_dir=demo_out)
    assert demo_res.exit_code == 0
    assert (demo_out / "assets" / "wasm" / "cobol_rs.js").is_file()
    assert (demo_out / "assets" / "wasm" / "cobol_rs_bg.wasm").is_file()

    copybooks_js = (demo_out / "data" / "copybooks.js").read_text(encoding="utf-8")
    assert copybooks_js.startswith("window.__COBOLSCOPE_LOAD_COPYBOOKS__(")
    assert "</script>" not in copybooks_js
    assert r"<\/script>" in copybooks_js
    assert "SORTCODE" in copybooks_js
    assert "ACCOUNT" in copybooks_js

    demo_manifest = json.loads((demo_out / "manifest.json").read_text(encoding="utf-8"))
    assert demo_manifest["batch_summary"]["wasm_enabled"] is True
    assert demo_manifest["batch_summary"]["demo_mode"] is True
    assert demo_manifest["batch_summary"]["copybooks_js"] == "data/copybooks.js"

    portal_html = (demo_out / "index.html").read_text(encoding="utf-8")
    assert '<script src="data/copybooks.js"></script>' in portal_html


def test_cli_flags_map_to_pipeline_config(tmp_path: Path) -> None:
    from cobolscope.cli import parse_args

    args_default = parse_args([str(tmp_path)])
    cfg_default = PipelineConfig.from_args(args_default)
    assert cfg_default.enable_wasm is False
    assert cfg_default.demo_mode is False
    assert cfg_default.wasm_dir is None
    assert cfg_default.yes is False

    wasm_dir = tmp_path / "wasm"
    args_demo = parse_args(["--demo", "--wasm-dir", str(wasm_dir), "--yes", str(tmp_path)])
    cfg_demo = PipelineConfig.from_args(args_demo)
    assert cfg_demo.enable_wasm is True
    assert cfg_demo.demo_mode is True
    assert cfg_demo.wasm_dir == str(wasm_dir)
    assert cfg_demo.yes is True

