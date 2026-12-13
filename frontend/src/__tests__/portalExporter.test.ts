import { describe, expect, it, vi } from "vitest";
import { strFromU8, strToU8, unzipSync } from "fflate";
import {
  buildPortalZipBytes,
  buildStaticManifest,
  sanitizeExportHtml,
  triggerBlobDownload,
} from "../wasm/portalExporter";
import type { CallBinding, ManifestData, ProgramEntry, UnitPayload } from "../types/portal";

const SAMPLE_HTML_SHELL = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>CobolScope Documentation Portal - Demo</title>
  <link rel="stylesheet" href="./assets/portal.css" />
  <script src="data/OLDPROG.js" async></script>
</head>
<body>
  <main class="portal-main"></main>
  <script id="cobolscope-manifest" type="application/json">
    {"batch_summary":{"demo_mode":true,"wasm_enabled":true,"copybooks_js":"data/copybooks.js"}}
  </script>
  <script src="portfolio_graph.js"></script>
  <script src="data/copybooks.js"></script>
  <script src="assets/wasm/cobol_rs.js"></script>
  <script src="assets/vendor.bundle.js"></script>
  <script src="assets/portal.bundle.js"></script>
</body>
</html>`;

describe("portalExporter", () => {
  it("buildStaticManifest forces demo_mode=false, wasm_enabled=false, and strips copybooks_js", () => {
    const baseManifest: ManifestData = {
      batch_summary: {
        source_directory: "bank_of_z",
        demo_mode: true,
        wasm_enabled: true,
        copybooks_js: "data/copybooks.js",
        portfolio_graph_js: "portfolio_graph.js",
        portfolio_graph_json: "portfolio_graph.json",
        total_jobs_found: 4,
      },
      programs: [{ program_id: "OLDPROG", status: "SUCCESS" }],
      jobs: [{ job_name: "BANKJOB1" }],
      portfolio: {
        summary: { total_edges: 9 },
        call_bindings: [{ caller_program: "OLDPROG", callee_program: "OTHER" }],
      },
    };

    const programs: ProgramEntry[] = [
      { program_id: "PAYCALC", status: "SUCCESS", total_paragraphs: 2, total_statements: 5 },
      { program_id: "TAXCALC", status: "SUCCESS", total_paragraphs: 1, total_statements: 3 },
    ];
    const bindings: CallBinding[] = [
      { caller_program: "PAYCALC", callee_program: "TAXCALC" },
    ];

    const result = buildStaticManifest(baseManifest, programs, bindings, "Custom Export </script>");

    expect(result.batch_summary?.demo_mode).toBe(false);
    expect(result.batch_summary?.wasm_enabled).toBe(false);
    expect(result.batch_summary?.copybooks_js).toBeUndefined();
    expect("copybooks_js" in (result.batch_summary ?? {})).toBe(false);
    expect(result.batch_summary?.portfolio_graph_js).toBeUndefined();
    expect(result.batch_summary?.source_directory).toBe("Custom Export </script>");
    expect(result.batch_summary?.total_programs_found).toBe(2);
    expect(result.batch_summary?.succeeded).toBe(2);
    expect(result.batch_summary?.failed).toBe(0);
    expect(result.batch_summary?.total_jobs_found).toBe(0);
    expect(result.jobs).toEqual([]);
    expect(result.programs?.map((p) => p.program_id)).toEqual(["PAYCALC", "TAXCALC"]);
    expect(result.programs?.[0]?.artifacts?.unit_data).toBe("data/PAYCALC.js");
    expect(result.portfolio?.call_bindings).toEqual(bindings);
  });

  it("sanitizeExportHtml escapes </ in embedded manifest, strips copybooks.js & wasm scripts, and ensures relative asset tags", () => {
    const manifest: ManifestData = {
      batch_summary: {
        source_directory: "Injected </script><script>alert(1)</script>",
        demo_mode: false,
        wasm_enabled: false,
      },
      programs: [],
      jobs: [],
    };

    const sanitized = sanitizeExportHtml(SAMPLE_HTML_SHELL, manifest);

    expect(sanitized).not.toContain("data/copybooks.js");
    expect(sanitized).not.toContain("data/OLDPROG.js");
    expect(sanitized).not.toContain("portfolio_graph.js");
    expect(sanitized).not.toContain("assets/wasm/");
    expect(sanitized).toContain('href="assets/portal.css"');
    expect(sanitized).toContain('src="assets/vendor.bundle.js"');
    expect(sanitized).toContain('src="assets/portal.bundle.js"');

    const manifestMatch = sanitized.match(
      /<script\s+id=["']cobolscope-manifest["'][^>]*>([\s\S]*?)<\/script>/i
    );
    expect(manifestMatch).not.toBeNull();
    const rawScriptBody = manifestMatch![1];
    expect(rawScriptBody).not.toContain("</script>");
    expect(rawScriptBody).toContain("<\\/script>");

    const parsed = JSON.parse(rawScriptBody.trim()) as ManifestData;
    expect(parsed.batch_summary?.source_directory).toBe("Injected </script><script>alert(1)</script>");
    expect(parsed.batch_summary?.demo_mode).toBe(false);
    expect(parsed.batch_summary?.wasm_enabled).toBe(false);
  });

  it("sanitizeExportHtml resets post-mount live DOM state for clean offline hydration", () => {
    const dirtyHtml = `<!DOCTYPE html>
<html lang="en">
<head>
  <link rel="stylesheet" href="assets/portal.css" />
</head>
<body>
  <aside>
    <div id="program-list"><div class="program-item">DEMOPLAY</div></div>
    <div id="job-list"><div class="job-item">BANKJOB1</div></div>
  </aside>
  <div id="portal-demo-controls" style="display: inline-flex;"><button>Try Your Own Code</button></div>
  <div id="live-workspace-drawer" class="live-workspace-drawer" style="display: flex;"><div>Editor</div></div>
  <div id="program-connections-bar" style="display: flex;"><span>Calls TAXCALC</span></div>
  <div id="blank-state-container" style="display: none;"><div>Select a unit</div></div>
  <div id="native-graph-view" data-initialized="1" style="display: block;"><div class="cy-canvas">mounted</div></div>
  <div id="native-dict-view" data-initialized="1" style="display: none;"><table><tbody><tr><td>ROW</td></tr></tbody></table></div>
  <div id="source-container" style="display: flex;">
    <div id="portal-source-tabs"><button>CUSTREC.cpy</button></div>
    <div class="source-table-wrap">
      <div class="cm-viewer-mount"><div class="cm-editor">stale editor</div></div>
      <table id="portal-source-table"><tbody id="portal-source-tbody"><tr><td>1</td></tr></tbody></table>
    </div>
  </div>
  <script id="cobolscope-manifest" type="application/json">{"batch_summary":{"demo_mode":true,"wasm_enabled":true}}</script>
  <script src="data/copybooks.js"></script>
  <script src="assets/wasm/cobol_rs.js"></script>
  <script src="assets/vendor.bundle.js"></script>
  <script src="assets/portal.bundle.js"></script>
</body>
</html>`;

    const sanitized = sanitizeExportHtml(dirtyHtml, {
      batch_summary: { demo_mode: true, wasm_enabled: true },
      programs: [{ program_id: "DEMOPLAY", status: "SUCCESS" }],
      jobs: [],
    });

    const doc = new DOMParser().parseFromString(sanitized, "text/html");
    const graphView = doc.getElementById("native-graph-view")!;
    const dictView = doc.getElementById("native-dict-view")!;
    const sourceContainer = doc.getElementById("source-container")!;
    const programList = doc.getElementById("program-list")!;
    const jobList = doc.getElementById("job-list")!;
    const connectionsBar = doc.getElementById("program-connections-bar")!;
    const demoControls = doc.getElementById("portal-demo-controls")!;
    const liveDrawer = doc.getElementById("live-workspace-drawer")!;
    const blankState = doc.getElementById("blank-state-container")!;

    expect(graphView.hasAttribute("data-initialized")).toBe(false);
    expect(graphView.children.length).toBe(0);
    expect(graphView.style.display).toBe("none");

    expect(dictView.hasAttribute("data-initialized")).toBe(false);
    expect(dictView.children.length).toBe(0);
    expect(dictView.style.display).toBe("none");

    expect(sourceContainer.querySelector(".cm-viewer-mount")).toBeNull();
    expect(doc.getElementById("portal-source-tbody")!.children.length).toBe(0);
    expect(doc.getElementById("portal-source-tabs")!.hasAttribute("hidden")).toBe(true);
    expect(sourceContainer.style.display).toBe("none");

    expect(programList.children.length).toBe(0);
    expect(jobList.children.length).toBe(0);
    expect(connectionsBar.children.length).toBe(0);
    expect(connectionsBar.style.display).toBe("none");
    expect(demoControls.children.length).toBe(0);
    expect(demoControls.style.display).toBe("none");
    expect(liveDrawer.children.length).toBe(0);
    expect(liveDrawer.style.display).toBe("none");
    expect(blankState.style.display).not.toBe("none");

    expect(sanitized).not.toContain("data/copybooks.js");
    expect(sanitized).not.toContain("assets/wasm/");
    const parsed = JSON.parse(doc.getElementById("cobolscope-manifest")!.textContent!.trim()) as ManifestData;
    expect(parsed.batch_summary?.demo_mode).toBe(false);
    expect(parsed.batch_summary?.wasm_enabled).toBe(false);
  });

  it("buildPortalZipBytes packages a 2-program offline portal zip excluding WASM and copybooks.js", () => {
    const baseManifest: ManifestData = {
      batch_summary: {
        demo_mode: true,
        wasm_enabled: true,
        copybooks_js: "data/copybooks.js",
      },
    };
    const programs: ProgramEntry[] = [
      { program_id: "PAYCALC", status: "SUCCESS", total_paragraphs: 1, total_statements: 2 },
      { program_id: "TAXCALC", status: "SUCCESS", total_paragraphs: 1, total_statements: 1 },
    ];
    const bindings: CallBinding[] = [
      { caller_program: "PAYCALC", callee_program: "TAXCALC" },
    ];
    const staticManifest = buildStaticManifest(
      baseManifest,
      programs,
      bindings,
      "Payroll </script> Portal"
    );

    const units: Record<string, UnitPayload> = {
      PAYCALC: {
        unit_type: "program",
        program_id: "PAYCALC",
        source: "*> COMMENT WITH </script> IN SOURCE\n       PROGRAM-ID. PAYCALC.",
        call_graph: { cytoElements: [{ data: { id: "MAIN" } }] },
        data_dictionary: { program_id: "PAYCALC", dictionary_rows: [] },
      },
      "program:TAXCALC": {
        unit_type: "program",
        program_id: "TAXCALC",
        source: "       PROGRAM-ID. TAXCALC.",
        call_graph: { cytoElements: [{ data: { id: "TAX" } }] },
        data_dictionary: { program_id: "TAXCALC", dictionary_rows: [] },
      },
    };

    const coreAssets: Record<string, Uint8Array> = {
      "assets/portal.bundle.js": strToU8("console.log('portal');"),
      "portal.css": strToU8("body { margin: 0; }"),
      "assets/vendor.bundle.js": strToU8("console.log('vendor');"),
      "assets/wasm/cobol_rs_bg.wasm": new Uint8Array([0x00, 0x61, 0x73, 0x6d]),
      "assets/wasm/cobol_rs.js": strToU8("export default function() {}"),
      "data/copybooks.js": strToU8("window.__COBOLSCOPE_LOAD_COPYBOOKS__({});"),
      "assets/extra.txt": strToU8("ignore me"),
    };

    const zipBytes = buildPortalZipBytes({
      htmlTemplate: SAMPLE_HTML_SHELL,
      manifest: staticManifest,
      units,
      coreAssets,
    });

    expect(zipBytes).toBeInstanceOf(Uint8Array);
    expect(zipBytes.byteLength).toBeGreaterThan(0);

    const unpacked = unzipSync(zipBytes);
    const keys = Object.keys(unpacked).sort();

    // 1. Required files exist
    expect(keys).toContain("index.html");
    expect(keys).toContain("manifest.json");
    expect(keys).toContain("assets/portal.bundle.js");
    expect(keys).toContain("assets/portal.css");
    expect(keys).toContain("assets/vendor.bundle.js");
    expect(keys).toContain("data/PAYCALC.js");
    expect(keys).toContain("data/TAXCALC.js");

    // 2. Zero keys match assets/wasm/ or copybooks.js or extra files
    expect(keys.some((k) => k.includes("assets/wasm/") || k.endsWith(".wasm"))).toBe(false);
    expect(keys.some((k) => k.includes("copybooks.js"))).toBe(false);
    expect(keys).not.toContain("assets/extra.txt");

    // 3. Parse #cobolscope-manifest from exported index.html
    const exportedHtml = strFromU8(unpacked["index.html"]);
    const doc = new DOMParser().parseFromString(exportedHtml, "text/html");
    const manifestEl = doc.getElementById("cobolscope-manifest");
    expect(manifestEl).not.toBeNull();
    expect(manifestEl!.textContent).not.toContain("</script>");
    expect(manifestEl!.textContent).toContain("<\\/script>");

    const parsedHtmlManifest = JSON.parse(manifestEl!.textContent!.trim()) as ManifestData;
    expect(parsedHtmlManifest.batch_summary?.demo_mode).toBe(false);
    expect(parsedHtmlManifest.batch_summary?.wasm_enabled).toBe(false);
    expect(parsedHtmlManifest.batch_summary?.copybooks_js).toBeUndefined();
    expect(parsedHtmlManifest.batch_summary?.source_directory).toBe("Payroll </script> Portal");

    // 4. Verify manifest.json matches
    const parsedFileManifest = JSON.parse(strFromU8(unpacked["manifest.json"])) as ManifestData;
    expect(parsedFileManifest.batch_summary?.demo_mode).toBe(false);
    expect(parsedFileManifest.batch_summary?.wasm_enabled).toBe(false);

    // 5. Verify data/<prog>.js escapes </ and registers units via __COBOLSCOPE_LOAD_UNIT__
    const paycalcJs = strFromU8(unpacked["data/PAYCALC.js"]);
    expect(paycalcJs).not.toContain("</script>");
    expect(paycalcJs).toContain("<\\/script>");

    const loadedUnits: Record<string, UnitPayload> = {};
    const mockWin = {
      __COBOLSCOPE_LOAD_UNIT__: (key: string, payload: UnitPayload) => {
        loadedUnits[key] = payload;
      },
    };
    new Function("window", paycalcJs)(mockWin);
    new Function("window", strFromU8(unpacked["data/TAXCALC.js"]))(mockWin);

    expect(loadedUnits["program:PAYCALC"]?.program_id).toBe("PAYCALC");
    expect(loadedUnits["program:PAYCALC"]?.source).toContain("</script>");
    expect(loadedUnits["program:TAXCALC"]?.program_id).toBe("TAXCALC");
  });

  it("triggerBlobDownload creates an object URL, clicks a download anchor, and revokes the URL", () => {
    vi.useFakeTimers();
    const createObjectURL = vi.fn(() => "blob:mock-url");
    const revokeObjectURL = vi.fn();
    vi.stubGlobal("URL", { createObjectURL, revokeObjectURL });
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    try {
      triggerBlobDownload("portal.zip", new Uint8Array([1, 2, 3]), "application/zip");
      triggerBlobDownload("dict.csv", "col1,col2\n", "text/csv;charset=utf-8");

      expect(createObjectURL).toHaveBeenCalledTimes(2);
      expect(clickSpy).toHaveBeenCalledTimes(2);
      vi.advanceTimersByTime(1000);
      expect(revokeObjectURL).toHaveBeenCalledTimes(2);
    } finally {
      clickSpy.mockRestore();
      vi.unstubAllGlobals();
      vi.useRealTimers();
    }
  });
});
