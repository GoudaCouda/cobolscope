"""Exercise the actual local portal, with no external network access."""

import argparse
import json
import time
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

from tests.test_wasm_portal_e2e import _serve_directory


def run_browser(case: dict, work: Path) -> dict:
    root = Path(case["portal"]).resolve()
    work.mkdir(parents=True, exist_ok=False)
    result = {"engine": case["engine"], "verified": False}
    errors = []
    with sync_playwright() as driver:
        browser = getattr(driver, case["engine"]).launch()
        result["version"] = browser.version

        def open_static(index, program):
            page = browser.new_page(service_workers="block")
            page.route("http://**/*", lambda route: route.abort())
            page.route("https://**/*", lambda route: route.abort())
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("request", lambda r: errors.append(r.url) if r.url.startswith("http") else None)
            page.set_default_timeout(15000)
            start = time.perf_counter()
            page.goto(index.resolve().as_uri())
            item = page.locator(f'.program-item[data-id="{program}"]')
            item.wait_for(state="attached")
            if item.is_hidden():
                page.locator("#btn-toggle-sidebar").click()
            item.wait_for()
            return page, (time.perf_counter() - start) * 1000

        try:
            page, result["first_view_ms"] = open_static(root / "index.html", "GETCOMPY")
            search = page.locator("#prog-search")
            start = time.perf_counter()
            search.fill("GETCOMPY")
            page.wait_for_function("document.querySelectorAll('#program-list .program-item').length === 1")
            result["search_ms"] = (time.perf_counter() - start) * 1000
            page.locator('.program-item[data-id="GETCOMPY"]').click()
            page.locator("#tab-dict").click()
            page.locator("#ndict-tbody tr").first.wait_for()
            if not page.locator("#ndict-tbody").inner_text().strip():
                raise ValueError("empty dictionary")
            page.close()
            if case.get("demo"):
                with _serve_directory(Path(case["demo"]).resolve()) as origin:
                    live = browser.new_page()
                    live.set_default_timeout(20000)
                    live.on("pageerror", lambda err: errors.append(str(err)))

                    def local(route):
                        url = route.request.url
                        if url.startswith(("http:", "https:")) and not url.startswith(origin + "/"):
                            errors.append(url)
                            route.abort()
                        else:
                            route.continue_()

                    live.route("**/*", local)
                    live.goto(origin + "/")
                    start = time.perf_counter()
                    live.get_by_role("button", name="Try Your Own Code").click()
                    live.locator(".live-status-pill", has_text="Ready").wait_for()
                    result["worker_ms"] = (time.perf_counter() - start) * 1000
                    source = work / "EXAMPLE.cbl"
                    source.write_text(
                        "       IDENTIFICATION DIVISION.\n       PROGRAM-ID. EXAMPLE.\n"
                        "       DATA DIVISION.\n       WORKING-STORAGE SECTION.\n"
                        "       COPY LOCALREC.\n       PROCEDURE DIVISION.\n"
                        "       MAIN-PARA.\n           DISPLAY LOCAL-ID.\n           GOBACK.\n"
                    )
                    copy = work / "LOCALREC.cpy"
                    copy.write_text("       01 LOCAL-ID PIC X(6).\n")
                    start = time.perf_counter()
                    live.locator('#live-workspace-drawer input[type="file"]:not([webkitdirectory])').set_input_files(
                        [source, copy]
                    )
                    live.locator("[data-live-log]", has_text="EXAMPLE.cbl -> Parsed").wait_for(state="attached")
                    result["upload_ms"] = (time.perf_counter() - start) * 1000
                    with live.expect_download() as download:
                        live.get_by_role("button", name="Download Portal (.zip)").click()
                    with ZipFile(download.value.path()) as archive:
                        archive.extractall(work / "export")
                    live.close()
                reopened, result["reopen_ms"] = open_static(work / "export/index.html", "EXAMPLE")
                reopened.locator("#tab-dict").click()
                reopened.locator("#ndict-tbody", has_text="LOCAL-ID").wait_for()
            if errors:
                raise ValueError(errors)
            result["verified"] = True
        except Exception as exc:
            result["error"] = str(exc)
            raise
        finally:
            (work / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            browser.close()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=["chromium", "firefox", "webkit"], required=True)
    parser.add_argument("--portal", type=Path, required=True)
    parser.add_argument("--demo", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(run_browser(vars(args), args.out))
