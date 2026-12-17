import { beforeEach, onTestFinished, describe, expect, it, vi } from "vitest";
import { createUnitLoader } from "../state/unitLoader";
import type { CobolRsIr, ManifestData } from "../types/portal";
import { createLiveWorkspace as mountWorkspace, type LiveWorkspaceOptions, type WorkspaceDataset } from "../views/LiveWorkspace";
import type { BatchParseResult, WasmWorkerPool } from "../wasm/workerPool";

function createLiveWorkspace(options: LiveWorkspaceOptions) {
  const workspace = mountWorkspace(options);
  onTestFinished(() => workspace.destroy());
  return workspace;
}

function makeSampleIr(programId = "SANDBOX"): CobolRsIr {
  return {
    irSchemaVersion: 3,
    format: "fixed",
    programId,
    dataDictionary: {
      workingStorageBytes: 32,
      fileSection: [],
      workingStorageSection: [
        {
          id: "ws-1",
          level: 1,
          name: "WS-ACCOUNT-REC",
          logicalType: "GROUP",
          byteOffset: 0,
          byteLength: 32,
          location: { startLine: 10, endLine: 10, sourceFile: `${programId}.cbl` },
          children: [
            {
              id: "ws-2",
              level: 5,
              name: "WS-ACCT-ID",
              pic: "X(10)",
              logicalType: "ALPHANUMERIC",
              byteOffset: 0,
              byteLength: 10,
              location: { startLine: 11, endLine: 11, sourceFile: `${programId}.cbl` },
            },
          ],
        },
      ],
      linkageSection: [],
      localStorageSection: [],
    },
    sections: [],
    paragraphs: [
      {
        name: "MAIN-PARA",
        location: { startLine: 14, endLine: 16, sourceFile: `${programId}.cbl` },
        calledBy: [],
        successors: [],
        statements: [
          {
            type: "DISPLAY",
            rawText: 'DISPLAY "HELLO"',
            location: { startLine: 15, endLine: 15, sourceFile: `${programId}.cbl` },
          },
        ],
      },
    ],
  };
}

function makeMockWorkerPool(): {
  pool: WasmWorkerPool;
  ensureReady: ReturnType<typeof vi.fn>;
  parseProgram: ReturnType<typeof vi.fn>;
  parseBatch: ReturnType<typeof vi.fn>;
  terminate: ReturnType<typeof vi.fn>;
} {
  const ensureReady = vi.fn(async () => {});
  const parseProgram = vi.fn(async () => JSON.stringify(makeSampleIr("DEMOPLAY")));
  const parseBatch = vi.fn(
    async (
      files: Map<string, string>,
      _format: string,
      onProgress?: (done: number, total: number, currentFile: string) => void,
      existingCopybooks?: Record<string, string>,
    ): Promise<BatchParseResult> => {
      const results = new Map<string, string>();
      const errors = new Map<string, string>();
      const skippedJclFiles: string[] = [];
      const copybooks: Record<string, string> = { ...existingCopybooks };
      const cobolEntries: Array<[string, string]> = [];

      for (const [name, content] of files.entries()) {
        if (name.toLowerCase().endsWith(".jcl")) {
          skippedJclFiles.push(name);
        } else if (name.toLowerCase().endsWith(".cpy")) {
          copybooks[name] = content;
        } else if (name.toLowerCase().endsWith(".cbl")) {
          cobolEntries.push([name, content]);
        }
      }

      const total = cobolEntries.length;
      cobolEntries.forEach(([name], idx) => {
        const stem = name.replace(/\.cbl$/i, "").toUpperCase();
        results.set(name, JSON.stringify(makeSampleIr(stem)));
        onProgress?.(idx + 1, total, name);
      });

      return { results, errors, skippedJclFiles, copybooks };
    },
  );
  const terminate = vi.fn();

  return {
    pool: {
      ensureReady,
      parseProgram,
      parseBatch,
      terminate,
    },
    ensureReady,
    parseProgram,
    parseBatch,
    terminate,
  };
}

function createBaseManifest(overrides?: Partial<ManifestData["batch_summary"]>): ManifestData {
  return {
    batch_summary: {
      source_directory: "bank_of_z",
      total_programs_found: 2,
      succeeded: 2,
      failed: 0,
      wasm_enabled: false,
      demo_mode: false,
      ...overrides,
    },
    programs: [
      {
        program_id: "ACCTMGR",
        status: "SUCCESS",
        total_paragraphs: 4,
        artifacts: { call_graph: "#program=ACCTMGR&tab=call_graph", source: "#program=ACCTMGR&tab=source" },
      },
      {
        program_id: "INQACC",
        status: "SUCCESS",
        total_paragraphs: 3,
        artifacts: { call_graph: "#program=INQACC&tab=call_graph", source: "#program=INQACC&tab=source" },
      },
    ],
    jobs: [],
    portfolio: {
      call_bindings: [{ caller_program: "ACCTMGR", callee_program: "INQACC" }],
    },
  };
}

describe("LiveWorkspace Sandbox & UnitLoader hooks", () => {
  let toggleHostEl: HTMLElement;
  let drawerHostEl: HTMLElement;

  beforeEach(() => {
    document.body.innerHTML = `
      <div id="portal-demo-controls" style="display:none;"></div>
      <div id="live-workspace-drawer" style="display:none;"></div>
    `;
    toggleHostEl = document.getElementById("portal-demo-controls")!;
    drawerHostEl = document.getElementById("live-workspace-drawer")!;
  });

  it("supports copybook registration and unit cache management in unitLoader", () => {
    const unitLoader = createUnitLoader(document);
    window.__COBOLSCOPE_LOAD_COPYBOOKS__?.({ "ACCT.cpy": "01 ACCT-REC PIC X(10)." });
    expect(unitLoader.getCopybooks()).toEqual({ "ACCT.cpy": "01 ACCT-REC PIC X(10)." });

    unitLoader.registerUnit("program:A", { unit_type: "program", program_id: "A" });
    unitLoader.registerUnit("sandbox:B", { unit_type: "program", program_id: "B" });
    expect(unitLoader.listUnitKeys()).toContain("program:A");
    expect(unitLoader.listUnitKeys()).toContain("sandbox:B");

    unitLoader.removeUnit("program:A");
    expect(unitLoader.getCachedUnit("program:A")).toBeUndefined();

    unitLoader.clearUnitsByPrefix("sandbox:");
    expect(unitLoader.getCachedUnit("sandbox:B")).toBeUndefined();
  });

  it("renders nothing and never calls ensureReady when demo_mode and wasm_enabled are false", () => {
    const unitLoader = createUnitLoader(document);
    const mockPool = makeMockWorkerPool();
    const applyWorkspaceDataset = vi.fn();

    const controller = createLiveWorkspace({
      toggleHostEl,
      drawerHostEl,
      unitLoader,
      workerPool: mockPool.pool,
      getBaseManifest: () => createBaseManifest({ demo_mode: false, wasm_enabled: false }),
      applyWorkspaceDataset,
    });

    expect(toggleHostEl.children.length).toBe(0);
    expect(toggleHostEl.style.display).toBe("none");
    expect(drawerHostEl.children.length).toBe(0);
    expect(mockPool.ensureReady).not.toHaveBeenCalled();
    expect(controller.isSandboxMode()).toBe(false);
  });

  it("renders Try Your Own Code in demo_mode without eager WASM load, then enters sandbox on click", async () => {
    const unitLoader = createUnitLoader(document);
    const mockPool = makeMockWorkerPool();
    const datasets: WorkspaceDataset[] = [];

    const controller = createLiveWorkspace({
      toggleHostEl,
      drawerHostEl,
      unitLoader,
      workerPool: mockPool.pool,
      getBaseManifest: () => createBaseManifest({ demo_mode: true, wasm_enabled: true }),
      applyWorkspaceDataset: (ds) => datasets.push(ds),
    });

    const tryBtn = Array.from(toggleHostEl.querySelectorAll("button")).find((btn) =>
      btn.textContent?.includes("Try Your Own Code"),
    );
    expect(tryBtn).toBeDefined();
    expect(mockPool.ensureReady).not.toHaveBeenCalled();
    expect(drawerHostEl.style.display).toBe("none");

    tryBtn!.click();
    await vi.waitFor(() => {
      expect(mockPool.ensureReady).toHaveBeenCalledTimes(1);
      expect(datasets.length).toBeGreaterThanOrEqual(1);
    });

    expect(controller.isSandboxMode()).toBe(true);
    expect(drawerHostEl.style.display).not.toBe("none");
    expect(mockPool.parseProgram).not.toHaveBeenCalled();
    expect(drawerHostEl.querySelector<HTMLElement>(".live-editor-pane")?.hidden).toBe(true);
    const lastDataset = datasets[datasets.length - 1];
    expect(lastDataset.isSandbox).toBe(true);
    expect(lastDataset.programs).toEqual([]);

    const pasteBtn = Array.from(drawerHostEl.querySelectorAll("button")).find((btn) =>
      btn.textContent?.includes("Paste / Write COBOL"),
    );
    pasteBtn!.click();
    expect(drawerHostEl.querySelector<HTMLElement>(".live-editor-pane")?.hidden).toBe(false);

    const parseBtn = Array.from(drawerHostEl.querySelectorAll("button")).find((btn) =>
      btn.textContent?.includes("Parse & Generate Docs"),
    );
    expect(parseBtn).toBeDefined();
    const cmContent = drawerHostEl.querySelector(".cm-content")!;
    cmContent.textContent = "       IDENTIFICATION DIVISION.\n       PROGRAM-ID. DEMOPLAY.";
    parseBtn!.click();
    await vi.waitFor(() => {
      expect(mockPool.parseProgram).toHaveBeenCalledTimes(1);
    });
    expect(datasets[datasets.length - 1].programs.length).toBeGreaterThanOrEqual(1);
    const logEl = drawerHostEl.querySelector<HTMLElement>("[data-live-log]")!;
    expect(logEl.textContent).toContain("Parsed");
    const readyCallout = drawerHostEl.querySelector<HTMLElement>(".live-ready-callout")!;
    expect(readyCallout.hidden).toBe(false);
    expect(readyCallout.textContent).toContain("Your docs are ready!");
    expect(drawerHostEl.querySelector(".live-dropzone-title")?.textContent).toBe(
      "Drop your COBOL & copybooks here",
    );
  });

  it("uploads .cbl, .cpy, and .jcl files with progress, JCL notice, zip enablement, and preserves sandbox state across mode toggles", async () => {
    const unitLoader = createUnitLoader(document);
    const mockPool = makeMockWorkerPool();
    const datasets: WorkspaceDataset[] = [];

    const controller = createLiveWorkspace({
      toggleHostEl,
      drawerHostEl,
      unitLoader,
      workerPool: mockPool.pool,
      getBaseManifest: () => createBaseManifest({ demo_mode: true, wasm_enabled: true }),
      applyWorkspaceDataset: (ds) => datasets.push(ds),
    });

    await controller.enterSandbox();

    const fileInput = drawerHostEl.querySelector<HTMLInputElement>('input[type="file"]:not([webkitdirectory])');
    expect(fileInput).not.toBeNull();

    const cblFile = {
      name: "PAYROLL.cbl",
      text: async () => "       IDENTIFICATION DIVISION.\n       PROGRAM-ID. PAYROLL.",
    } as unknown as File;
    const cpyFile = {
      name: "PAYREC.cpy",
      text: async () => "       01 PAY-REC PIC X(20).",
    } as unknown as File;
    const jclFile = {
      name: "NIGHTLY.jcl",
      text: async () => "//NIGHTLY JOB",
    } as unknown as File;

    Object.defineProperty(fileInput!, "files", {
      value: [cblFile, cpyFile, jclFile],
      configurable: true,
    });
    fileInput!.dispatchEvent(new Event("change"));

    await vi.waitFor(() => {
      expect(mockPool.parseBatch).toHaveBeenCalledTimes(1);
      expect(datasets.some((d) => d.isSandbox && d.programs.some((p) => p.program_id === "PAYROLL"))).toBe(true);
    });

    const progressEl = drawerHostEl.querySelector("[data-live-progress]");
    expect(progressEl?.textContent).toContain("1 / 1");

    const jclNoticeEl = drawerHostEl.querySelector<HTMLElement>("[data-live-jcl-notice]");
    expect(jclNoticeEl).not.toBeNull();
    expect(jclNoticeEl!.style.display).not.toBe("none");
    expect(jclNoticeEl!.textContent).toContain("NIGHTLY.jcl");

    const downloadBtn = Array.from(drawerHostEl.querySelectorAll("button")).find((btn) =>
      btn.textContent?.includes("Download Portal"),
    );
    expect(downloadBtn).toBeDefined();
    expect(downloadBtn!.disabled).toBe(false);

    // Switch back to Bank of Z Demo
    const demoBtn = Array.from(toggleHostEl.querySelectorAll("button")).find((btn) =>
      btn.textContent?.includes("Back to Bank of Z"),
    );
    expect(demoBtn).toBeDefined();
    demoBtn!.click();

    expect(controller.isSandboxMode()).toBe(false);
    const afterDemoSwitch = datasets[datasets.length - 1];
    expect(afterDemoSwitch.isSandbox).toBe(false);
    expect(afterDemoSwitch.programs.map((p) => p.program_id)).toEqual(["ACCTMGR", "INQACC"]);

    // Switch back to Try Your Own Code and verify PAYROLL is retained
    const tryBtn = Array.from(toggleHostEl.querySelectorAll("button")).find((btn) =>
      btn.textContent?.includes("Try Your Own Code"),
    );
    tryBtn!.click();
    await vi.waitFor(() => {
      expect(controller.isSandboxMode()).toBe(true);
      const last = datasets[datasets.length - 1];
      expect(last.isSandbox).toBe(true);
      expect(last.programs.some((p) => p.program_id === "PAYROLL")).toBe(true);
    });
  });

  it("merges bundled unitLoader.getCopybooks() when wasm_enabled without demo_mode, and isolates demo_mode", async () => {
    const unitLoader = createUnitLoader(document);
    window.__COBOLSCOPE_LOAD_COPYBOOKS__?.({
      "BUNDLED.cpy": "       01  BUNDLED-REC PIC X(5).",
      "CUSTREC.CPY": "       01  BUNDLED-SHADOWED PIC X(1).",
    });
    const mockPool = makeMockWorkerPool();
    const datasets: WorkspaceDataset[] = [];

    const controller = createLiveWorkspace({
      toggleHostEl,
      drawerHostEl,
      unitLoader,
      workerPool: mockPool.pool,
      getBaseManifest: () => createBaseManifest({ demo_mode: false, wasm_enabled: true }),
      applyWorkspaceDataset: (ds) => datasets.push(ds),
    });

    await controller.enterSandbox();

    const pasteBtn = Array.from(drawerHostEl.querySelectorAll("button")).find((btn) =>
      btn.textContent?.includes("Paste / Write COBOL"),
    );
    pasteBtn!.click();
    const parseBtn = Array.from(drawerHostEl.querySelectorAll("button")).find((btn) =>
      btn.textContent?.includes("Parse & Generate Docs"),
    );
    parseBtn!.click();

    await vi.waitFor(() => {
      expect(mockPool.parseProgram).toHaveBeenCalledTimes(1);
    });
    const parseCall = mockPool.parseProgram.mock.calls[0][0] as { copybooksJson: string };
    const passedCopybooks = JSON.parse(parseCall.copybooksJson) as Record<string, string>;
    expect(passedCopybooks["BUNDLED.cpy"]).toBe("       01  BUNDLED-REC PIC X(5).");
    expect(passedCopybooks["CUSTREC.CPY"]).toBe("       01  BUNDLED-SHADOWED PIC X(1).");

    const fileInput = drawerHostEl.querySelector<HTMLInputElement>('input[type="file"]:not([webkitdirectory])')!;
    const cblFile = {
      name: "USESBUNDLED.cbl",
      text: async () => "       IDENTIFICATION DIVISION.\n       PROGRAM-ID. USESBUNDLED.",
    } as unknown as File;
    const overrideCpy = {
      name: "bundled.cpy",
      text: async () => "       01  OVERRIDE-REC PIC X(9).",
    } as unknown as File;

    Object.defineProperty(fileInput, "files", {
      value: [cblFile, overrideCpy],
      configurable: true,
    });
    fileInput.dispatchEvent(new Event("change"));

    await vi.waitFor(() => {
      expect(mockPool.parseBatch).toHaveBeenCalledTimes(1);
    });
    const existingCopybooksArg = mockPool.parseBatch.mock.calls[0][3] as Record<string, string>;
    expect(existingCopybooksArg["BUNDLED.cpy"]).toBe("       01  BUNDLED-REC PIC X(5).");
    expect(existingCopybooksArg["CUSTREC.CPY"]).toContain("BUNDLED-SHADOWED");
  });

  it("handles ensureReady() rejection and early exitSandbox() cancellation cleanly", async () => {
    const unitLoader = createUnitLoader(document);
    const mockPool = makeMockWorkerPool();
    mockPool.ensureReady.mockRejectedValueOnce(new Error("WebAssembly.instantiate failed"));
    const applyWorkspaceDataset = vi.fn();

    const controller = createLiveWorkspace({
      toggleHostEl,
      drawerHostEl,
      unitLoader,
      workerPool: mockPool.pool,
      getBaseManifest: () => createBaseManifest({ demo_mode: true, wasm_enabled: true }),
      applyWorkspaceDataset,
    });

    await controller.enterSandbox();

    const statusPill = drawerHostEl.querySelector(".live-status-pill");
    expect(statusPill?.classList.contains("is-error")).toBe(true);
    expect(statusPill?.textContent).toContain("WebAssembly.instantiate failed");
    const noticeEl = drawerHostEl.querySelector<HTMLElement>("[data-live-jcl-notice]");
    expect(noticeEl?.style.display).toBe("block");
    expect(noticeEl?.textContent).toContain("WebAssembly.instantiate failed");
    expect(mockPool.parseProgram).not.toHaveBeenCalled();
    expect(applyWorkspaceDataset).not.toHaveBeenCalled();

    // Now test early cancellation before ensureReady() resolves
    let resolveReady!: () => void;
    mockPool.ensureReady.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          resolveReady = resolve;
        }),
    );

    const enterPromise = controller.enterSandbox();
    expect(controller.isSandboxMode()).toBe(true);
    controller.exitSandbox();
    expect(controller.isSandboxMode()).toBe(false);

    resolveReady();
    await enterPromise;
    expect(mockPool.parseProgram).not.toHaveBeenCalled();
    expect(controller.isSandboxMode()).toBe(false);
  });

  it("offers fixed, variable, and tandem format options in the format dropdown", () => {
    const unitLoader = createUnitLoader(document);
    const mockPool = makeMockWorkerPool();

    createLiveWorkspace({
      toggleHostEl,
      drawerHostEl,
      unitLoader,
      workerPool: mockPool.pool,
      getBaseManifest: () => createBaseManifest({ demo_mode: true, wasm_enabled: true }),
      applyWorkspaceDataset: vi.fn(),
    });

    const formatSelect = drawerHostEl.querySelector<HTMLSelectElement>('select[aria-label="COBOL Source Format"]');
    expect(formatSelect).not.toBeNull();
    const values = Array.from(formatSelect!.options).map((opt) => opt.value);
    expect(values).toEqual(["auto", "fixed", "variable", "tandem"]);
    expect(formatSelect!.value).toBe("auto");
  });

  it("defaults Tolerant syntax (ignoreSyntaxErrors) to false and hides singular copybook download controls", async () => {
    const unitLoader = createUnitLoader(document);
    const mockPool = makeMockWorkerPool();

    const controller = createLiveWorkspace({
      toggleHostEl,
      drawerHostEl,
      unitLoader,
      workerPool: mockPool.pool,
      getBaseManifest: () => createBaseManifest({ demo_mode: true, wasm_enabled: true }),
      applyWorkspaceDataset: vi.fn(),
    });

    const tolerantCheckbox = drawerHostEl.querySelector<HTMLInputElement>(".live-check-label input[type='checkbox']");
    expect(tolerantCheckbox).not.toBeNull();
    expect(tolerantCheckbox!.checked).toBe(false);
    expect(drawerHostEl.textContent).not.toContain("Download .cpy");

    await controller.enterSandbox();
    const parseBtn = Array.from(drawerHostEl.querySelectorAll("button")).find((btn) =>
      btn.textContent?.includes("Parse & Generate Docs"),
    );
    parseBtn!.click();
    await vi.waitFor(() => {
      expect(mockPool.parseProgram).toHaveBeenCalledWith(
        expect.objectContaining({ ignoreSyntaxErrors: false }),
      );
    });
  });

  it("automatically re-parses cached uploaded .cbl files when missing copybooks are uploaded later", async () => {
    const unitLoader = createUnitLoader(document);
    const mockPool = makeMockWorkerPool();

    const controller = createLiveWorkspace({
      toggleHostEl,
      drawerHostEl,
      unitLoader,
      workerPool: mockPool.pool,
      getBaseManifest: () => createBaseManifest({ demo_mode: true, wasm_enabled: true }),
      applyWorkspaceDataset: vi.fn(),
    });

    await controller.enterSandbox();

    const fileInput = drawerHostEl.querySelector<HTMLInputElement>('input[type="file"]:not([webkitdirectory])')!;
    const progFile = {
      name: "WAITCOPY.cbl",
      text: async () => "       IDENTIFICATION DIVISION.\n       PROGRAM-ID. WAITCOPY.",
    } as unknown as File;
    Object.defineProperty(fileInput, "files", { configurable: true, value: [progFile] });
    fileInput.dispatchEvent(new Event("change"));

    await vi.waitFor(() => {
      expect(mockPool.parseBatch).toHaveBeenCalledTimes(1);
    });

    const copyFile = {
      name: "LATECOPY.cpy",
      text: async () => "       01  LATE-REC PIC X(4).",
    } as unknown as File;
    Object.defineProperty(fileInput, "files", { configurable: true, value: [copyFile] });
    fileInput.dispatchEvent(new Event("change"));

    await vi.waitFor(() => {
      expect(mockPool.parseBatch).toHaveBeenCalledTimes(2);
    });
    const secondBatchMap = mockPool.parseBatch.mock.calls[1][0] as Map<string, string>;
    expect(secondBatchMap.has("WAITCOPY.cbl")).toBe(true);
    expect(secondBatchMap.has("LATECOPY.cpy")).toBe(true);

    const chips = Array.from(drawerHostEl.querySelectorAll<HTMLButtonElement>(".live-file-chip"));
    expect(chips.some((c) => c.textContent?.includes("LATECOPY.cpy"))).toBe(true);
    expect(chips.some((c) => c.textContent?.includes("WAITCOPY.cbl"))).toBe(false);
    chips.find((c) => c.textContent?.includes("LATECOPY.cpy"))!.click();
    expect(drawerHostEl.querySelector<HTMLElement>(".live-editor-pane")?.hidden).toBe(false);
  });
});
