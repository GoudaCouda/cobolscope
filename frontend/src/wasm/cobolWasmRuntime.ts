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

export interface CobolRsWasmModule {
  default: (moduleOrPath?: { module_or_path: string } | string) => Promise<unknown>;
  parse_cobol: (
    source: string,
    sourceName: string,
    copybooksJson: string,
    format: string,
    ignoreSyntaxErrors: boolean,
  ) => string;
}

export interface CobolWasmRuntime {
  handleMessage: (msg: CobolWorkerRequest) => Promise<CobolWorkerResponse>;
}

export function normalizeWasmBaseUrl(rawUrl?: string): string {
  const base = rawUrl && rawUrl.trim() ? rawUrl.trim() : "assets/wasm/";
  return base.endsWith("/") ? base : `${base}/`;
}

export function formatWasmError(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (typeof err === "string") return err;
  try {
    return JSON.stringify(err);
  } catch {
    return String(err);
  }
}

/**
 * Create a reusable `cobol-rs.wasm` RPC runtime shared by Web Workers and the main-thread fallback.
 */
export function createCobolWasmRuntime(options?: {
  importModule?: (jsUrl: string) => Promise<CobolRsWasmModule>;
}): CobolWasmRuntime {
  const loadModule =
    options?.importModule ??
    ((jsUrl: string) => import(/* @vite-ignore */ jsUrl) as Promise<CobolRsWasmModule>);

  let wasmModule: CobolRsWasmModule | null = null;
  let initPromise: Promise<CobolRsWasmModule> | null = null;
  let loadedBaseUrl = "assets/wasm/";

  async function ensureWasmInitialized(wasmBaseUrl?: string): Promise<CobolRsWasmModule> {
    if (wasmModule) return wasmModule;
    const base = normalizeWasmBaseUrl(wasmBaseUrl ?? loadedBaseUrl);
    loadedBaseUrl = base;
    if (!initPromise) {
      initPromise = (async () => {
        const jsUrl = `${base}cobol_rs.js`;
        const wasmUrl = `${base}cobol_rs_bg.wasm`;
        const mod = await loadModule(jsUrl);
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

  async function handleMessage(msg: CobolWorkerRequest): Promise<CobolWorkerResponse> {
    if (msg.type === "init") {
      try {
        await ensureWasmInitialized(msg.wasmBaseUrl);
        return { id: msg.id, type: "init", ok: true };
      } catch (err) {
        return { id: msg.id, type: "init", ok: false, error: formatWasmError(err) };
      }
    }

    try {
      const mod = await ensureWasmInitialized(msg.wasmBaseUrl);
      const { source, sourceName, copybooksJson, format, ignoreSyntaxErrors } = msg.payload;
      const irJson = mod.parse_cobol(source, sourceName, copybooksJson, format, ignoreSyntaxErrors);
      return { id: msg.id, type: "parse", ok: true, irJson };
    } catch (err) {
      return { id: msg.id, type: "parse", ok: false, error: formatWasmError(err) };
    }
  }

  return { handleMessage };
}
