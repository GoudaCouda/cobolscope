import type { UnitLoader } from "../state/unitLoader";
import type {
  CallBinding,
  CobolRsIr,
  ManifestData,
  ProgramEntry,
  UnitPayload,
} from "../types/portal";
import { adaptIrToUnitPayload } from "../wasm/irAdapter";
import {
  buildPortalZipBytes,
  buildStaticManifest,
  triggerBlobDownload,
} from "../wasm/portalExporter";
import type { WasmWorkerPool } from "../wasm/workerPool";

export type CobolFormat = "auto" | "fixed" | "variable" | "tandem";

export interface WorkspaceDataset {
  programs: ProgramEntry[];
  callBindings: CallBinding[];
  activeProgramId?: string;
  isSandbox: boolean;
  openPortal?: boolean;
}

export interface LiveWorkspaceStateOptions {
  demoMode: boolean;
  unitLoader: UnitLoader;
  workerPool: WasmWorkerPool;
  getBaseManifest: () => ManifestData;
  applyWorkspaceDataset: (dataset: WorkspaceDataset) => void;
  onStatus: (text: string, isError?: boolean) => void;
  onProgress: (text: string, percent?: number | null) => void;
  onJclNotice: (text: string) => void;
  onLog: (message: string, level: "info" | "ok" | "err") => void;
  onStateChange: () => void;
  onEditorLoadSource: (source: string) => void;
}

export const DEFAULT_EDITOR_SOURCE_NAME = "PROGRAM.cbl";

export function formatAnalyzerInitError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  const isFileProtocol =
    typeof window !== "undefined" && window.location?.protocol === "file:";
  if (isFileProtocol) {
    return `Browser analyzer is unavailable over file:// (${raw}). Serve over HTTP or a local server.`;
  }
  return `Browser analyzer could not start: ${raw}`;
}

export function mergeCopybooks(
  bundled: Record<string, string>,
  sandbox: Record<string, string>,
): Record<string, string> {
  const merged: Record<string, string> = {};
  const sandboxLower = new Set(Object.keys(sandbox).map((k) => k.toLowerCase()));
  for (const [k, v] of Object.entries(bundled)) {
    if (!sandboxLower.has(k.toLowerCase())) {
      merged[k] = v;
    }
  }
  for (const [k, v] of Object.entries(sandbox)) {
    merged[k] = v;
  }
  return merged;
}

export function deriveProgramStem(fileName: string): string {
  const normalized = fileName.replace(/\\/g, "/");
  const base = normalized.slice(normalized.lastIndexOf("/") + 1);
  return base.replace(/\.(cbl|cob|cobol|pco|sqb)$/i, "").toUpperCase() || "PROGRAM";
}

function readCssOrScriptFallback(selector: string): Uint8Array {
  if (typeof document === "undefined") return new Uint8Array();
  const el = document.querySelector(selector);
  const text = el?.textContent || "";
  return new TextEncoder().encode(text);
}

async function loadCoreAssets(): Promise<Record<string, Uint8Array>> {
  const assetSpecs: Array<{ key: string; url: string; fallbackSelector?: string }> = [
    { key: "assets/portal.css", url: "assets/portal.css", fallbackSelector: "head style" },
    { key: "assets/vendor.bundle.js", url: "assets/vendor.bundle.js" },
    { key: "assets/portal.bundle.js", url: "assets/portal.bundle.js" },
  ];

  const assets: Record<string, Uint8Array> = {};
  await Promise.all(
    assetSpecs.map(async ({ key, url, fallbackSelector }) => {
      if (typeof fetch === "function") {
        try {
          const res = await fetch(url);
          if (res.ok) {
            assets[key] = new Uint8Array(await res.arrayBuffer());
            return;
          }
        } catch {
          // Fall back to inline/empty bytes when offline or in unit tests
        }
      }
      assets[key] = fallbackSelector ? readCssOrScriptFallback(fallbackSelector) : new Uint8Array();
    }),
  );
  return assets;
}

export function createLiveWorkspaceState(options: LiveWorkspaceStateOptions) {
  const {
    demoMode,
    unitLoader,
    workerPool,
    getBaseManifest,
    applyWorkspaceDataset,
    onStatus,
    onProgress,
    onJclNotice,
    onLog,
    onStateChange,
    onEditorLoadSource,
  } = options;

  let sandboxActive = false;
  let initialized = false;
  let editorFormat: CobolFormat = "auto";
  let ignoreSyntaxErrors = false;
  let activeEditorSourceName = DEFAULT_EDITOR_SOURCE_NAME;
  let activeFileKind: "cobol" | "copybook" = "cobol";
  let parseGeneration = 0;

  let sandboxPrograms: ProgramEntry[] = [];
  let sandboxCallBindings: CallBinding[] = [];
  let lastSandboxProgramId: string | undefined;
  const sandboxUnits = new Map<string, UnitPayload>();
  const sandboxCobolSources = new Map<string, string>();
  const fileToProgramId = new Map<string, string>();
  const sandboxCopybooks: Record<string, string> = {};
  const baseUnitBackup = new Map<string, UnitPayload>();

  function getBaseCopybooks(): Record<string, string> {
    return demoMode ? {} : unitLoader.getCopybooks();
  }

  function backupBaseUnitIfNeeded(unitKey: string): void {
    if (baseUnitBackup.has(unitKey)) return;
    const existing = unitLoader.getCachedUnit(unitKey);
    if (existing) {
      baseUnitBackup.set(unitKey, existing);
    }
  }

  function applySandboxUnitsToLoader(): void {
    sandboxUnits.forEach((payload, unitKey) => {
      backupBaseUnitIfNeeded(unitKey);
      unitLoader.registerUnit(unitKey, payload);
    });
  }

  function restoreBaseUnitsInLoader(): void {
    sandboxUnits.forEach((_payload, unitKey) => {
      const backup = baseUnitBackup.get(unitKey);
      if (backup) {
        unitLoader.registerUnit(unitKey, backup);
      } else {
        unitLoader.removeUnit(unitKey);
      }
    });
  }

  function resolveSandboxProgramId(baseProgramId: string, sourceName: string): string {
    const existingForFile = fileToProgramId.get(sourceName);
    if (existingForFile) return existingForFile;

    const usedIds = new Set(sandboxPrograms.map((p) => p.program_id));
    if (!usedIds.has(baseProgramId)) {
      fileToProgramId.set(sourceName, baseProgramId);
      return baseProgramId;
    }

    const stemCandidate = deriveProgramStem(sourceName);
    if (!usedIds.has(stemCandidate)) {
      fileToProgramId.set(sourceName, stemCandidate);
      return stemCandidate;
    }

    let suffix = 2;
    while (usedIds.has(`${baseProgramId}_${suffix}`)) {
      suffix += 1;
    }
    const uniqueId = `${baseProgramId}_${suffix}`;
    fileToProgramId.set(sourceName, uniqueId);
    return uniqueId;
  }

  function applyAssignedProgramId(
    adapted: ReturnType<typeof adaptIrToUnitPayload>,
    assignedId: string,
  ): void {
    if (adapted.programEntry.program_id === assignedId) return;
    const oldId = adapted.programEntry.program_id;
    adapted.programEntry.program_id = assignedId;
    adapted.unitPayload.program_id = assignedId;
    if (adapted.unitPayload.call_graph?.graph) {
      adapted.unitPayload.call_graph.graph.program_id = assignedId;
    }
    if (adapted.unitPayload.data_dictionary) {
      adapted.unitPayload.data_dictionary.program_id = assignedId;
    }
    for (const b of adapted.callBindings) {
      if (b.caller_program === oldId) b.caller_program = assignedId;
      if (b.caller === oldId) b.caller = assignedId;
    }
  }

  function upsertSandboxProgram(
    programEntry: ProgramEntry,
    unitPayload: UnitPayload | null,
    bindings: CallBinding[],
  ): void {
    const idx = sandboxPrograms.findIndex((p) => p.program_id === programEntry.program_id);
    if (idx >= 0) {
      sandboxPrograms[idx] = programEntry;
    } else {
      sandboxPrograms.push(programEntry);
    }

    if (unitPayload) {
      const unitKey = `program:${programEntry.program_id}`;
      backupBaseUnitIfNeeded(unitKey);
      sandboxUnits.set(unitKey, unitPayload);
      unitLoader.registerUnit(unitKey, unitPayload);
    }

    const filteredBindings = sandboxCallBindings.filter(
      (b) => (b.caller_program || b.caller) !== programEntry.program_id,
    );
    sandboxCallBindings = [...filteredBindings, ...bindings];
    lastSandboxProgramId = programEntry.program_id;
  }

  async function parseSingleSource(source: string, sourceName: string): Promise<void> {
    const gen = ++parseGeneration;
    onStatus(`Parsing ${sourceName}...`);
    const effectiveCopybooks = mergeCopybooks(getBaseCopybooks(), sandboxCopybooks);
    try {
      const irJson = await workerPool.parseProgram({
        source,
        sourceName,
        copybooksJson: JSON.stringify(effectiveCopybooks),
        format: editorFormat,
        ignoreSyntaxErrors,
      });
      if (gen !== parseGeneration) return;

      const ir = JSON.parse(irJson) as CobolRsIr;
      const adapted = adaptIrToUnitPayload(ir, source, sourceName);
      const assignedId = resolveSandboxProgramId(adapted.programEntry.program_id, sourceName);
      applyAssignedProgramId(adapted, assignedId);
      if (Object.keys(effectiveCopybooks).length > 0) {
        adapted.unitPayload.copybook_sources = effectiveCopybooks;
      }
      upsertSandboxProgram(adapted.programEntry, adapted.unitPayload, adapted.callBindings);
      onStateChange();
      onStatus(`Parsed ${adapted.programEntry.program_id}`);
      const ddCount = adapted.unitPayload.data_dictionary?.dictionary_rows?.length || 0;
      const paraCount = adapted.programEntry.total_paragraphs || 0;
      onLog(`✓ ${sourceName} -> Parsed (${paraCount} paragraphs, ${ddCount} data items)`, "ok");

      if (sandboxActive) {
        applyWorkspaceDataset({
          programs: [...sandboxPrograms],
          callBindings: [...sandboxCallBindings],
          activeProgramId: adapted.programEntry.program_id,
          isSandbox: true,
        });
      }
    } catch (err) {
      if (gen !== parseGeneration) return;
      const message = err instanceof Error ? err.message : String(err);
      const pid = resolveSandboxProgramId(deriveProgramStem(sourceName), sourceName);
      upsertSandboxProgram(
        {
          program_id: pid,
          status: "FAILED",
          error: message,
        },
        null,
        [],
      );
      onStateChange();
      onStatus(`Parse error: ${message}`, true);
      onLog(`✗ ${sourceName} -> ${message}`, "err");
      if (sandboxActive) {
        applyWorkspaceDataset({
          programs: [...sandboxPrograms],
          callBindings: [...sandboxCallBindings],
          activeProgramId: pid,
          isSandbox: true,
        });
      }
    }
  }

  async function runBatchOverMap(batchInput: Map<string, string>): Promise<void> {
    if (batchInput.size === 0) return;
    onStatus(`Parsing ${batchInput.size} file(s)...`);
    onProgress(`0 / ${batchInput.size} files queued...`, null);
    onJclNotice("");

    onLog(`Processing ${batchInput.size} file(s)...`, "info");
    const mergedExistingCopybooks = mergeCopybooks(getBaseCopybooks(), sandboxCopybooks);
    const batchResult = await workerPool.parseBatch(
      batchInput,
      editorFormat,
      (done, total, currentFile) => {
        const pct = total > 0 ? Math.round((done / total) * 100) : 100;
        onProgress(`${done} / ${total} programs parsed (${currentFile})`, pct);
      },
      mergedExistingCopybooks,
      ignoreSyntaxErrors,
    );

    for (const [key, val] of Object.entries(batchResult.copybooks)) {
      if (!(key in getBaseCopybooks()) || key in sandboxCopybooks || !batchInput.has(key)) {
        sandboxCopybooks[key] = val;
      }
    }
    for (const [name, content] of batchInput.entries()) {
      const base = name.replace(/\\/g, "/").split("/").pop() || name;
      if (/\.(cpy|copy)$/i.test(base)) {
        for (const existingKey of Object.keys(sandboxCopybooks)) {
          if (existingKey.toLowerCase() === base.toLowerCase() && existingKey !== base) {
            delete sandboxCopybooks[existingKey];
          }
        }
        sandboxCopybooks[base] = content;
      }
    }

    if (batchResult.skippedJclFiles.length > 0) {
      onJclNotice(
        `Skipped ${batchResult.skippedJclFiles.length} JCL file(s) (${batchResult.skippedJclFiles.join(", ")}) — browser mode parses COBOL & copybooks only.`,
      );
      onLog(`Skipped JCL: ${batchResult.skippedJclFiles.join(", ")}`, "info");
    }

    const effectiveCopybooks = mergeCopybooks(getBaseCopybooks(), sandboxCopybooks);
    let firstParsedProgramId: string | undefined;
    for (const [fileName, irJson] of batchResult.results.entries()) {
      const ir = JSON.parse(irJson) as CobolRsIr;
      const src = batchInput.get(fileName) || sandboxCobolSources.get(fileName) || "";
      const adapted = adaptIrToUnitPayload(ir, src, fileName);
      const assignedId = resolveSandboxProgramId(adapted.programEntry.program_id, fileName);
      applyAssignedProgramId(adapted, assignedId);
      if (Object.keys(effectiveCopybooks).length > 0) {
        adapted.unitPayload.copybook_sources = { ...effectiveCopybooks };
      }
      upsertSandboxProgram(adapted.programEntry, adapted.unitPayload, adapted.callBindings);
      const ddCount = adapted.unitPayload.data_dictionary?.dictionary_rows?.length || 0;
      const paraCount = adapted.programEntry.total_paragraphs || 0;
      onLog(`✓ ${fileName} -> Parsed (${paraCount} paragraphs, ${ddCount} data items)`, "ok");
      if (!firstParsedProgramId) {
        firstParsedProgramId = adapted.programEntry.program_id;
        activeEditorSourceName = fileName;
        onEditorLoadSource(src);
      }
    }

    for (const [fileName, errMsg] of batchResult.errors.entries()) {
      const pid = resolveSandboxProgramId(deriveProgramStem(fileName), fileName);
      upsertSandboxProgram({ program_id: pid, status: "FAILED", error: errMsg }, null, []);
      onLog(`✗ ${fileName} -> ${errMsg}`, "err");
      if (!firstParsedProgramId) firstParsedProgramId = pid;
    }

    if (batchResult.results.size === 0 && batchResult.errors.size === 0) {
      const copyCount = Object.keys(sandboxCopybooks).length;
      onProgress(
        copyCount > 0
          ? `Copybook(s) saved (${copyCount} total). Add a .cbl file to parse.`
          : "0 / 0 COBOL programs found in selection.",
        copyCount > 0 ? 100 : undefined,
      );
      if (copyCount > 0) {
        onLog(`Loaded ${copyCount} copybook(s); ready for .cbl files.`, "info");
      }
    } else {
      const totalHandled = batchResult.results.size + batchResult.errors.size;
      onProgress(
        `${totalHandled} / ${totalHandled} program(s) complete (${batchResult.results.size} parsed, ${batchResult.errors.size} failed)`,
        100,
      );
    }

    onStateChange();
    onStatus(
      batchResult.results.size === 0 && batchResult.errors.size === 0
        ? `Saved ${Object.keys(sandboxCopybooks).length} copybook(s)`
        : `Batch complete: ${batchResult.results.size} parsed, ${batchResult.errors.size} failed`,
      batchResult.errors.size > 0,
    );

    if (sandboxActive && sandboxPrograms.length > 0) {
      applyWorkspaceDataset({
        programs: [...sandboxPrograms],
        callBindings: [...sandboxCallBindings],
        activeProgramId: firstParsedProgramId || lastSandboxProgramId,
        isSandbox: true,
      });
    }
  }

  async function handleUploadedFiles(fileList: File[]): Promise<void> {
    if (fileList.length === 0) return;
    try {
      await workerPool.ensureReady();
    } catch (err) {
      const msg = formatAnalyzerInitError(err);
      onStatus(msg, true);
      onJclNotice(msg);
      return;
    }

    const fileMap = new Map<string, string>();
    await Promise.all(
      fileList.map(async (file) => {
        const key = (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name;
        const text = await file.text();
        fileMap.set(key, text);
      }),
    );

    let hasNewCopybook = false;
    for (const [name, content] of fileMap.entries()) {
      const lower = name.toLowerCase();
      if (/\.(cbl|cob|cobol|pco|sqb)$/i.test(lower)) {
        sandboxCobolSources.set(name, content);
      } else if (/\.(cpy|copy)$/i.test(lower)) {
        hasNewCopybook = true;
      }
    }

    const batchInput = new Map<string, string>(fileMap);
    if (hasNewCopybook && sandboxCobolSources.size > 0) {
      for (const [cachedName, cachedSrc] of sandboxCobolSources.entries()) {
        if (!batchInput.has(cachedName)) {
          batchInput.set(cachedName, cachedSrc);
        }
      }
    }

    await runBatchOverMap(batchInput);
  }

  async function exportPortalZip(): Promise<void> {
    if (sandboxPrograms.length === 0) return;
    const staticManifest = buildStaticManifest(
      getBaseManifest(),
      sandboxPrograms,
      sandboxCallBindings,
      "CobolScope Sandbox Export",
    );
    const unitsRecord: Record<string, UnitPayload> = {};
    sandboxUnits.forEach((payload, key) => {
      unitsRecord[key] = payload;
    });
    const coreAssets = await loadCoreAssets();
    const htmlTemplate =
      typeof document !== "undefined"
        ? `<!DOCTYPE html>\n${document.documentElement.outerHTML}`
        : "<!DOCTYPE html><html><body></body></html>";
    const zipBytes = buildPortalZipBytes({
      htmlTemplate,
      manifest: staticManifest,
      units: unitsRecord,
      coreAssets,
    });
    triggerBlobDownload("cobolscope-portal.zip", zipBytes, "application/zip");
  }

  function openPortalResults(): void {
    if (!sandboxActive || sandboxPrograms.length === 0) return;
    applyWorkspaceDataset({
      programs: [...sandboxPrograms],
      callBindings: [...sandboxCallBindings],
      activeProgramId: lastSandboxProgramId,
      isSandbox: true,
      openPortal: true,
    });
  }

  async function enterSandbox(): Promise<void> {
    sandboxActive = true;
    onStateChange();
    onStatus("Preparing analyzer...");
    onProgress("Loading WASM analyzer...", null);

    try {
      await workerPool.ensureReady();
    } catch (err) {
      if (!sandboxActive) return;
      const msg = formatAnalyzerInitError(err);
      onStatus(msg, true);
      onProgress("", undefined);
      onJclNotice(msg);
      return;
    }

    if (!sandboxActive) return;
    onProgress("", undefined);
    onJclNotice("");

    if (!initialized) {
      initialized = true;
      onStatus("Ready");
      applyWorkspaceDataset({
        programs: [],
        callBindings: [],
        activeProgramId: undefined,
        isSandbox: true,
      });
      return;
    }

    onStatus(lastSandboxProgramId ? `Ready (${lastSandboxProgramId})` : "Ready");
    applySandboxUnitsToLoader();
    applyWorkspaceDataset({
      programs: [...sandboxPrograms],
      callBindings: [...sandboxCallBindings],
      activeProgramId: lastSandboxProgramId,
      isSandbox: true,
      openPortal: getParsedProgramCount() > 0,
    });
  }

  function exitSandbox(): void {
    if (!sandboxActive) return;
    sandboxActive = false;
    onStateChange();
    restoreBaseUnitsInLoader();
    const manifest = getBaseManifest();
    applyWorkspaceDataset({
      programs: [...(manifest.programs || [])],
      callBindings: [...(manifest.portfolio?.call_bindings || [])],
      isSandbox: false,
    });
  }

  function getParsedProgramCount(): number {
    return sandboxPrograms.filter((p) => p.status !== "FAILED").length;
  }

  function getProgramSourceById(programId: string): { name: string; content: string } | null {
    for (const [fileName, mappedId] of fileToProgramId.entries()) {
      if (mappedId === programId) {
        const src = sandboxCobolSources.get(fileName);
        if (src !== undefined) return { name: fileName, content: src };
      }
    }
    const upper = programId.toUpperCase();
    for (const [name, content] of sandboxCobolSources.entries()) {
      if (deriveProgramStem(name) === upper) {
        return { name, content };
      }
    }
    const unit = sandboxUnits.get(`program:${programId}`);
    if (unit && typeof unit.source === "string") {
      return { name: `${programId}.cbl`, content: unit.source };
    }
    return null;
  }

  function nextBlankCobolFileName(): string {
    if (!sandboxCobolSources.has(DEFAULT_EDITOR_SOURCE_NAME)) {
      return DEFAULT_EDITOR_SOURCE_NAME;
    }
    let idx = 2;
    while (sandboxCobolSources.has(`PROGRAM_${idx}.cbl`)) {
      idx += 1;
    }
    return `PROGRAM_${idx}.cbl`;
  }

  return {
    isSandboxActive: () => sandboxActive,
    getFormat: () => editorFormat,
    setFormat: (fmt: CobolFormat) => {
      editorFormat = fmt;
    },
    getIgnoreSyntaxErrors: () => ignoreSyntaxErrors,
    setIgnoreSyntaxErrors: (val: boolean) => {
      ignoreSyntaxErrors = val;
    },
    getActiveSourceName: () => activeEditorSourceName,
    getActiveFileKind: () => activeFileKind,
    setActiveFile: (name: string, kind: "cobol" | "copybook") => {
      activeEditorSourceName = name;
      activeFileKind = kind;
    },
    getCobolSources: () => sandboxCobolSources,
    getProgramSourceById,
    nextBlankCobolFileName,
    getCopybooks: () => sandboxCopybooks,
    setCopybook: (name: string, content: string) => {
      sandboxCopybooks[name] = content;
    },
    setCobolSource: (name: string, content: string) => {
      sandboxCobolSources.set(name, content);
    },
    hasPrograms: () => sandboxPrograms.length > 0,
    getParsedProgramCount,
    parseSingleSource,
    runBatchOverMap,
    handleUploadedFiles,
    exportPortalZip,
    openPortalResults,
    enterSandbox,
    exitSandbox,
  };
}
