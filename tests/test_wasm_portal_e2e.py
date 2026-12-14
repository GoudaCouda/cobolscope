"""End-to-end Playwright browser smoke test for lazy WASM loading and demo/sandbox toggle."""

from __future__ import annotations

import functools
import http.server
import json
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

from cobolscope.assets import get_assets_dir
from cobolscope.cli import main as cli_main
from cobolscope.parser import parse

playwright_sync = pytest.importorskip("playwright.sync_api")


class _StaticSiteHandler(http.server.SimpleHTTPRequestHandler):
    """Static HTTP handler with explicit MIME types for ES modules and WASM."""

    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "application/javascript",
        ".mjs": "application/javascript",
        ".wasm": "application/wasm",
        ".css": "text/css",
        ".html": "text/html",
        ".json": "application/json",
        ".svg": "image/svg+xml",
    }

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@contextmanager
def _serve_directory(directory: Path) -> Iterator[str]:
    handler = functools.partial(_StaticSiteHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_demo_portal_lazy_wasm_load_and_sandbox_toggle(tmp_path: Path) -> None:
    wasm_dir = get_assets_dir() / "wasm"
    if not (wasm_dir / "cobol_rs.js").is_file() or not (wasm_dir / "cobol_rs_bg.wasm").is_file():
        pytest.skip("Prebuilt WASM assets (cobol_rs.js, cobol_rs_bg.wasm) are not present.")

    repo_root = Path(__file__).resolve().parent.parent
    cobol_dir = repo_root / "tests" / "fixtures" / "bank_of_z" / "cobol"
    copy_dir = repo_root / "tests" / "fixtures" / "bank_of_z" / "copy"
    site_dir = tmp_path / "site"

    exit_code = cli_main(["-I", str(copy_dir), "--demo", "--yes", "--output", str(site_dir), str(cobol_dir)])
    assert exit_code == 0
    assert (site_dir / "index.html").is_file()
    for asset in ("cobol_rs.js", "cobol_rs_bg.wasm"):
        assert (site_dir / "assets" / "wasm" / asset).read_bytes() == (wasm_dir / asset).read_bytes()

    with _serve_directory(site_dir) as base_url, playwright_sync.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as exc:  # pragma: no cover - environment-dependent Chromium availability
            pytest.skip(f"Playwright Chromium failed to launch: {exc}")

        try:
            page = browser.new_page()
            requests: list[str] = []
            wasm_responses: list[tuple[str, int]] = []
            page_errors: list[str] = []
            console_errors: list[str] = []

            page.on("request", lambda req: requests.append(req.url))
            page.on(
                "response",
                lambda resp: wasm_responses.append((resp.url, resp.status))
                if "cobol_rs_bg.wasm" in resp.url
                else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )

            page.goto(f"{base_url}/index.html", wait_until="networkidle")

            try_btn = page.get_by_role("button", name="Try Your Own Code")
            demo_btn = page.get_by_role("button", name="← Back to Bank of Z")
            try_btn.wait_for(state="visible", timeout=10000)
            assert demo_btn.is_hidden()

            sidebar_items = page.locator("#program-list .program-item")
            sidebar_items.first.wait_for(state="visible", timeout=10000)
            initial_program_ids = sidebar_items.evaluate_all(
                "els => els.map(el => el.getAttribute('data-id'))"
            )
            assert "INQACC" in initial_program_ids
            assert "INQCUST" in initial_program_ids

            # Zero initial page-load WASM fetch
            assert not any("cobol_rs_bg.wasm" in url for url in requests)
            assert not any("cobol_rs.js" in url for url in requests)
            assert page_errors == []
            assert console_errors == []

            # Enter live WASM sandbox mode (starts empty cleanly)
            try_btn.click()

            drawer = page.locator("#live-workspace-drawer")
            drawer.wait_for(state="visible", timeout=10000)
            status_pill = page.locator(".live-status-pill")
            page.wait_for_function(
                "() => { const el = document.querySelector('.live-status-pill'); "
                "return el && el.textContent && el.textContent.includes('Ready'); }",
                timeout=20000,
            )
            assert any(status == 200 for _url, status in wasm_responses)
            assert page.locator(".live-editor-pane").is_hidden()
            assert sidebar_items.count() == 0

            # Upload custom COBOL + copybook files into Manage Files
            demo_cbl = tmp_path / "DEMOPLAY.cbl"
            demo_cbl.write_text(
                "       IDENTIFICATION DIVISION.\n"
                "       PROGRAM-ID. DEMOPLAY.\n"
                "       DATA DIVISION.\n"
                "       WORKING-STORAGE SECTION.\n"
                "       COPY CUSTREC.\n"
                "       01  WS-STATUS PIC X(2) VALUE 'OK'.\n"
                "       PROCEDURE DIVISION.\n"
                "       MAIN-PARA.\n"
                "           MOVE '00001001' TO CUST-ID.\n"
                "           STOP RUN.\n",
                encoding="utf-8",
            )
            custrec_cpy = tmp_path / "CUSTREC.cpy"
            custrec_cpy.write_text(
                "       01  CUST-RECORD.\n"
                "           05  CUST-ID   PIC X(8).\n"
                "           05  CUST-NAME PIC X(24).\n",
                encoding="utf-8",
            )
            file_input = drawer.locator('input[type="file"]:not([webkitdirectory])')
            file_input.set_input_files([str(demo_cbl), str(custrec_cpy)])

            page.wait_for_function(
                "() => { const el = document.querySelector('[data-live-log]'); "
                "return el && el.textContent && el.textContent.includes('DEMOPLAY.cbl -> Parsed'); }",
                timeout=20000,
            )
            assert "is-error" not in (status_pill.get_attribute("class") or "")

            # Continue to Portal Results to view full-screen Call Graph & Data Dictionary
            page.get_by_role("button", name="View Portal Results →").click()

            # Sidebar updates to sandbox dataset
            page.locator('#program-list .program-item[data-id="DEMOPLAY"]').wait_for(
                state="visible", timeout=10000
            )
            sandbox_program_ids = sidebar_items.evaluate_all(
                "els => els.map(el => el.getAttribute('data-id'))"
            )
            assert sandbox_program_ids == ["DEMOPLAY"]
            assert "Showing 1" in (page.locator("#prog-count-label").text_content() or "")

            # Call Graph updates for DEMOPLAY
            graph_view = page.locator("#native-graph-view")
            graph_view.wait_for(state="visible", timeout=10000)
            assert (page.locator("#ngraph-stats").text_content() or "").strip() != ""
            page.locator("#ngraph-cy canvas").first.wait_for(state="attached", timeout=10000)

            # Data Dictionary updates for DEMOPLAY (including starter copybook CUSTREC)
            page.locator("#tab-dict").click()
            dict_view = page.locator("#native-dict-view")
            dict_view.wait_for(state="visible", timeout=10000)
            assert (page.locator("#ndict-stats").text_content() or "").strip() != ""
            dict_tbody_text = page.locator("#ndict-tbody").text_content() or ""
            assert "CUST-ID" in dict_tbody_text
            assert "WS-STATUS" in dict_tbody_text

            # Toggle back to Bank of Z Demo
            demo_btn.click()
            drawer.wait_for(state="hidden", timeout=10000)
            page.locator('#program-list .program-item[data-id="INQACC"]').wait_for(
                state="attached", timeout=10000
            )
            restored_program_ids = sidebar_items.evaluate_all(
                "els => els.map(el => el.getAttribute('data-id'))"
            )
            assert restored_program_ids == initial_program_ids
            assert "DEMOPLAY" not in restored_program_ids

            # Verify Bank of Z preserves active tab (Data Dictionary) and updates Call Graph cleanly
            page.locator('#program-list .program-item[data-id="INQACC"]').click()
            dict_view.wait_for(state="visible", timeout=10000)
            page.locator("#tab-graph").click()
            graph_view.wait_for(state="visible", timeout=10000)
            inqacc_stats = (page.locator("#ngraph-stats").text_content() or "").strip()
            assert "routines" in inqacc_stats

            page.locator("#btn-toggle-sidebar").click()
            page.locator('#program-list .program-item[data-id="GETSCODE"]').click()
            page.wait_for_function(
                f"() => {{ const el = document.querySelector('#ngraph-stats'); "
                f"return el && el.textContent && el.textContent.trim() !== {inqacc_stats!r}; }}",
                timeout=10000,
            )

            assert page_errors == []
            assert console_errors == []
        finally:
            browser.close()

@pytest.fixture
def parser_browser():
    with playwright_sync.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except playwright_sync.Error as exc:
            pytest.skip(f"Playwright Chromium failed to launch: {exc}")
        try:
            yield browser
        finally:
            browser.close()


@pytest.mark.parametrize("name", ["HELLO", "NATIVE-SLICE", "unclosed-exec"])
def test_fixed_parser_parity(name, tmp_path, parser_browser, record_property):
    wasm_dir = get_assets_dir() / "wasm"
    if not all((wasm_dir / asset).is_file() for asset in ("cobol_rs.js", "cobol_rs_bg.wasm")):
        pytest.skip("Prebuilt WASM assets are not present.")

    fixtures = Path(__file__).parent / "grammar_probe" / "fixtures"
    source = fixtures / f"{name}.cbl"
    if name == "unclosed-exec":
        source = tmp_path / source.name
        source.write_text(
            "       IDENTIFICATION DIVISION.\n"
            "       PROGRAM-ID. BROKEN.\n"
            "       PROCEDURE DIVISION.\n"
            "           EXEC SQL SELECT 1\n"
            "           GOBACK.\n",
            encoding="ascii",
        )
    copybooks = {"SAMPLE.cpy": (fixtures / "SAMPLE.cpy").read_text(encoding="ascii")}
    record_property("chromium", parser_browser.version)
    with _serve_directory(wasm_dir) as origin:
        page = parser_browser.new_page()
        page.goto(f"{origin}/")
        result = page.evaluate(
            """async ([source, name, copybooks]) => {
                const parser = await import("/cobol_rs.js");
                await parser.default();
                let ir;
                try {
                    ir = parser.parse_cobol(source, name, copybooks, "FIXED", false);
                } catch (error) {
                    return {error: String(error)};
                }
                return {ir: JSON.parse(ir)};
            }""",
            [source.read_text(encoding="ascii"), source.name, json.dumps(copybooks)],
        )

    if name == "unclosed-exec":
        category = "missing END_EXEC"
        with pytest.raises(RuntimeError, match=category):
            parse(source, copybook_dirs=[fixtures])
        assert category in result["error"]
        return

    native = parse(source, copybook_dirs=[fixtures])
    wasm = result["ir"]
    assert native == wasm
    assert native["irSchemaVersion"] == 3
    assert native["format"] == "FIXED"
    if name == "HELLO":
        assert native["programId"] == "hello"
        assert native["dataDictionary"] == {"workingStorageBytes": 0}
        return

    assert native["programId"] == "NATIVE-SLICE"
    declarations = native["dataDictionary"]["workingStorageSection"]
    assert [field["name"] for field in declarations] == ["WS-GROUP", "WS-N", "WS-TEXT"]
    assert [field["name"] for field in declarations[0]["children"]] == ["WS-CHILD"]
    field = declarations[1]
    assert field["pic"] == "9(2)"
    assert field["location"] == {
        "sourceFile": "SAMPLE.cpy", "startLine": 1, "startColumn": 7, "endLine": 1, "endColumn": 23,
    }
    main, sub = native["paragraphs"]
    assert [main["name"], sub["name"]] == ["MAIN-PARA", "SUB-PARA"]
    move, perform, _stop = main["statements"]
    display = sub["statements"][0]
    assert move["targetFieldIds"] == display["sourceFieldIds"] == [field["id"]]
    assert perform["target"] == "SUB-PARA"
    for statement, line, end in [(move, 11, 22), (perform, 12, 19), (display, 15, 24)]:
        assert statement["location"] == {
            "sourceFile": "NATIVE-SLICE.cbl",
            "startLine": line, "startColumn": 11, "endLine": line, "endColumn": end,
        }
