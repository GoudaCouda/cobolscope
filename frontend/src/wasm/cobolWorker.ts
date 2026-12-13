export interface CobolParsePayload {
  source: string;
  sourceName: string;
  copybooksJson: string;
  format: string;
  ignoreSyntaxErrors: boolean;
}

export type CobolWorkerRequest =
  | { id: number; type: "init"; wasmBaseUrl: string }
  | { id: number; type: "parse"; wasmBaseUrl?: string; payload: CobolParsePayload };

export type CobolWorkerResponse =
  | { id: number; type: "init"; ok: true }
  | { id: number; type: "init"; ok: false; error: string }
  | { id: number; type: "parse"; ok: true; irJson: string }
  | { id: number; type: "parse"; ok: false; error: string };

interface CobolRsWasmModule {
  default: (moduleOrPath?: { module_or_path: string } | string) => Promise<unknown>;
  parse_cobol: (
    source: string,
    sourceName: string,
    copybooksJson: string,
    format: string,
    ignoreSyntaxErrors: boolean,
  ) => string;
}

interface WorkerScopeLike {
  onmessage: ((event: MessageEvent<CobolWorkerRequest>) => void) | null;
  postMessage: (message: CobolWorkerResponse) => void;
}

let wasmModule: CobolRsWasmModule | null = null;
let initPromise: Promise<CobolRsWasmModule> | null = null;
let loadedBaseUrl = "assets/wasm/";

function normalizeBaseUrl(rawUrl?: string): string {
  const base = rawUrl && rawUrl.trim() ? rawUrl.trim() : "assets/wasm/";
  return base.endsWith("/") ? base : `${base}/`;
}

function formatError(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (typeof err === "string") return err;
  try {
    return JSON.stringify(err);
  } catch {
    return String(err);
  }
}

async function ensureWasmInitialized(wasmBaseUrl?: string): Promise<CobolRsWasmModule> {
  if (wasmModule) return wasmModule;
  const base = normalizeBaseUrl(wasmBaseUrl ?? loadedBaseUrl);
  loadedBaseUrl = base;
  if (!initPromise) {
    initPromise = (async () => {
      const jsUrl = `${base}cobol_rs.js`;
      const wasmUrl = `${base}cobol_rs_bg.wasm`;
      const mod = (await import(/* @vite-ignore */ jsUrl)) as CobolRsWasmModule;
      await mod.default({ module_or_path: wasmUrl });
      wasmModule = mod;
      return mod;
    })().catch((err) => {
      initPromise = null;
      throw err;
    });
  }
  return initPromise;
}

async function handleWorkerMessage(
  scope: WorkerScopeLike,
  msg: CobolWorkerRequest,
): Promise<void> {
  if (msg.type === "init") {
    try {
      await ensureWasmInitialized(msg.wasmBaseUrl);
      scope.postMessage({ id: msg.id, type: "init", ok: true });
    } catch (err) {
      scope.postMessage({ id: msg.id, type: "init", ok: false, error: formatError(err) });
    }
    return;
  }

  try {
    const mod = await ensureWasmInitialized(msg.wasmBaseUrl);
    const { source, sourceName, copybooksJson, format, ignoreSyntaxErrors } = msg.payload;
    const irJson = mod.parse_cobol(source, sourceName, copybooksJson, format, ignoreSyntaxErrors);
    scope.postMessage({ id: msg.id, type: "parse", ok: true, irJson });
  } catch (err) {
    scope.postMessage({ id: msg.id, type: "parse", ok: false, error: formatError(err) });
  }
}

if (typeof window === "undefined" && typeof globalThis !== "undefined") {
  const scope = globalThis as unknown as WorkerScopeLike;
  if (typeof scope.postMessage === "function") {
    scope.onmessage = (event: MessageEvent<CobolWorkerRequest>) => {
      void handleWorkerMessage(scope, event.data);
    };
  }
}
