import CobolWorker from "./cobolWorker.ts?worker&inline";
import type {
  CobolParsePayload,
  CobolWorkerRequest,
  CobolWorkerResponse,
} from "./cobolWorker";

export type ParseTaskInput = CobolParsePayload;

export interface BatchParseResult {
  results: Map<string, string>;
  errors: Map<string, string>;
  skippedJclFiles: string[];
  copybooks: Record<string, string>;
}

export interface WasmWorkerPool {
  ensureReady: () => Promise<void>;
  parseProgram: (input: ParseTaskInput) => Promise<string>;
  parseBatch: (
    files: Map<string, string>,
    format: string,
    onProgress?: (done: number, total: number, currentFile: string) => void,
    existingCopybooks?: Record<string, string>,
  ) => Promise<BatchParseResult>;
  terminate: () => void;
}

export interface WasmWorkerPoolOptions {
  wasmBaseUrl?: string;
  maxWorkers?: number;
  workerFactory?: () => Worker;
}

interface PendingTask {
  input: ParseTaskInput;
  resolve: (irJson: string) => void;
  reject: (err: Error) => void;
}

interface PendingRpc {
  resolve: (value: string) => void;
  reject: (err: Error) => void;
}

interface WorkerSlot {
  worker: Worker;
  busy: boolean;
  readyPromise: Promise<void>;
  pending: Map<number, PendingRpc>;
  dead: boolean;
}

const COBOL_EXTENSIONS = new Set([".cbl", ".cob", ".cobol", ".pco", ".sqb"]);
const COPYBOOK_EXTENSIONS = new Set([".cpy", ".copy"]);

function getBasename(filePath: string): string {
  const normalized = filePath.replace(/\\/g, "/");
  const idx = normalized.lastIndexOf("/");
  return idx >= 0 ? normalized.slice(idx + 1) : normalized;
}

function getExtension(filePath: string): string {
  const base = getBasename(filePath);
  const dotIdx = base.lastIndexOf(".");
  return dotIdx > 0 ? base.slice(dotIdx).toLowerCase() : "";
}

function stripCopybookExtension(baseName: string): string {
  return baseName.replace(/\.(cpy|copy)$/i, "");
}

function resolveWasmBaseUrl(rawUrl?: string): string {
  const base = (rawUrl && rawUrl.trim() ? rawUrl.trim() : "assets/wasm/").replace(/\/?$/, "/");
  if (
    typeof window !== "undefined" &&
    window.location?.href &&
    !window.location.href.startsWith("about:")
  ) {
    try {
      return new URL(base, window.location.href).href;
    } catch {
      return base;
    }
  }
  return base;
}

function resolvePoolLimit(explicitMax?: number): number {
  if (explicitMax !== undefined) {
    return Math.max(1, Math.floor(explicitMax));
  }
  const hw =
    typeof navigator !== "undefined" && typeof navigator.hardwareConcurrency === "number"
      ? navigator.hardwareConcurrency
      : 2;
  return Math.min(4, Math.max(1, hw || 2));
}

function createMainThreadFallbackWorker(): Worker {
  let modPromise: Promise<{
    default: (arg: { module_or_path: string }) => Promise<unknown>;
    parse_cobol: (s: string, n: string, c: string, f: string, i: boolean) => string;
  }> | null = null;
  let terminated = false;

  const fallback: {
    onmessage: ((event: MessageEvent) => void) | null;
    onerror: ((event: ErrorEvent) => void) | null;
    postMessage: (msg: CobolWorkerRequest) => void;
    terminate: () => void;
  } = {
    onmessage: null,
    onerror: null,
    postMessage(msg: CobolWorkerRequest) {
      if (terminated) return;
      void (async () => {
        try {
          const base = (
            "wasmBaseUrl" in msg && msg.wasmBaseUrl ? msg.wasmBaseUrl : "assets/wasm/"
          ).replace(/\/?$/, "/");
          if (!modPromise) {
            modPromise = (async () => {
              const mod = await import(/* @vite-ignore */ `${base}cobol_rs.js`);
              await mod.default({ module_or_path: `${base}cobol_rs_bg.wasm` });
              return mod;
            })().catch((err) => {
              modPromise = null;
              throw err;
            });
          }
          const mod = await modPromise;
          if (terminated) return;
          if (msg.type === "init") {
            fallback.onmessage?.({
              data: { id: msg.id, type: "init", ok: true } satisfies CobolWorkerResponse,
            } as MessageEvent);
          } else {
            const p = msg.payload;
            const irJson = mod.parse_cobol(
              p.source,
              p.sourceName,
              p.copybooksJson,
              p.format,
              p.ignoreSyntaxErrors,
            );
            fallback.onmessage?.({
              data: { id: msg.id, type: "parse", ok: true, irJson } satisfies CobolWorkerResponse,
            } as MessageEvent);
          }
        } catch (err) {
          if (terminated) return;
          const error = err instanceof Error ? err.message : typeof err === "string" ? err : String(err);
          fallback.onmessage?.({
            data: { id: msg.id, type: msg.type, ok: false, error } satisfies CobolWorkerResponse,
          } as MessageEvent);
        }
      })();
    },
    terminate() {
      terminated = true;
    },
  };

  return fallback as Worker;
}

/**
 * Create a lazy Web Worker pool for client-side `cobol-rs.wasm` parsing.
 * Workers are never spawned until `ensureReady()`, `parseProgram()`, or `parseBatch()` is called.
 */
export function createWasmWorkerPool(options: WasmWorkerPoolOptions = {}): WasmWorkerPool {
  const wasmBaseUrl = resolveWasmBaseUrl(options.wasmBaseUrl);
  const slots: WorkerSlot[] = [];
  const taskQueue: PendingTask[] = [];
  let nextRequestId = 1;
  let maxWorkersCache: number | null = null;

  function getMaxWorkers(): number {
    if (maxWorkersCache === null) {
      maxWorkersCache = resolvePoolLimit(options.maxWorkers);
    }
    return maxWorkersCache;
  }

  function instantiateWorker(): Worker {
    if (options.workerFactory) {
      return options.workerFactory();
    }
    if (typeof Worker !== "undefined") {
      try {
        return new CobolWorker();
      } catch {
        // Fallback for environments (e.g., restricted file:// origins) that block Worker construction
        return createMainThreadFallbackWorker();
      }
    }
    return createMainThreadFallbackWorker();
  }

  function rejectAllPendingInSlot(slot: WorkerSlot, err: Error): void {
    for (const rpc of slot.pending.values()) {
      rpc.reject(err);
    }
    slot.pending.clear();
  }

  function removeSlot(slot: WorkerSlot): void {
    slot.dead = true;
    const idx = slots.indexOf(slot);
    if (idx >= 0) {
      slots.splice(idx, 1);
    }
    try {
      slot.worker.terminate();
    } catch {
      // Ignore cleanup errors on dead workers
    }
  }

  function spawnSlot(): WorkerSlot {
    const worker = instantiateWorker();
    const pending = new Map<number, PendingRpc>();
    const initId = nextRequestId++;

    const slot: WorkerSlot = {
      worker,
      busy: false,
      readyPromise: Promise.resolve(),
      pending,
      dead: false,
    };

    worker.onmessage = (event: MessageEvent<CobolWorkerResponse>) => {
      const msg = event.data;
      if (!msg || typeof msg.id !== "number") return;
      const rpc = slot.pending.get(msg.id);
      if (!rpc) return;
      slot.pending.delete(msg.id);
      if (msg.ok) {
        rpc.resolve(msg.type === "parse" ? msg.irJson : "");
      } else {
        rpc.reject(new Error(msg.error || "COBOL WASM worker failed"));
      }
    };

    worker.onerror = (event: ErrorEvent) => {
      const err = new Error(event.message || "COBOL WASM worker encountered an error");
      rejectAllPendingInSlot(slot, err);
      removeSlot(slot);
      pumpQueue();
    };

    slot.readyPromise = new Promise<void>((resolve, reject) => {
      slot.pending.set(initId, {
        resolve: () => resolve(),
        reject: (err) => {
          removeSlot(slot);
          reject(err);
        },
      });
      worker.postMessage({ id: initId, type: "init", wasmBaseUrl } satisfies CobolWorkerRequest);
    });

    slots.push(slot);
    return slot;
  }

  function runTaskOnSlot(slot: WorkerSlot, task: PendingTask): void {
    slot.busy = true;
    void slot.readyPromise
      .then(() => {
        if (slot.dead) {
          throw new Error("COBOL WASM worker terminated before task dispatch");
        }
        const reqId = nextRequestId++;
        return new Promise<string>((resolve, reject) => {
          slot.pending.set(reqId, { resolve, reject });
          slot.worker.postMessage({
            id: reqId,
            type: "parse",
            wasmBaseUrl,
            payload: task.input,
          } satisfies CobolWorkerRequest);
        });
      })
      .then(
        (irJson) => {
          slot.busy = false;
          task.resolve(irJson);
          pumpQueue();
        },
        (err: unknown) => {
          slot.busy = false;
          task.reject(err instanceof Error ? err : new Error(String(err)));
          pumpQueue();
        },
      );
  }

  function pumpQueue(): void {
    const limit = getMaxWorkers();
    while (taskQueue.length > 0) {
      let idleSlot = slots.find((s) => !s.busy && !s.dead);
      if (!idleSlot) {
        if (slots.length < limit) {
          idleSlot = spawnSlot();
        } else {
          break;
        }
      }
      const nextTask = taskQueue.shift();
      if (!nextTask) break;
      runTaskOnSlot(idleSlot, nextTask);
    }
  }

  async function ensureReady(): Promise<void> {
    if (slots.length === 0) {
      const slot = spawnSlot();
      await slot.readyPromise;
      return;
    }
    await Promise.all(slots.map((s) => s.readyPromise));
  }

  function parseProgram(input: ParseTaskInput): Promise<string> {
    return new Promise<string>((resolve, reject) => {
      taskQueue.push({ input, resolve, reject });
      pumpQueue();
    });
  }

  async function parseBatch(
    files: Map<string, string>,
    format: string,
    onProgress?: (done: number, total: number, currentFile: string) => void,
    existingCopybooks?: Record<string, string>,
  ): Promise<BatchParseResult> {
    const results = new Map<string, string>();
    const errors = new Map<string, string>();
    const skippedJclFiles: string[] = [];
    const copybooks: Record<string, string> = { ...(existingCopybooks ?? {}) };
    const cobolFiles: Array<[string, string]> = [];

    for (const [fileName, content] of files.entries()) {
      const ext = getExtension(fileName);
      if (ext === ".jcl") {
        skippedJclFiles.push(fileName);
        continue;
      }
      if (COPYBOOK_EXTENSIONS.has(ext)) {
        const base = getBasename(fileName);
        const baseLower = base.toLowerCase();
        const stemLower = stripCopybookExtension(base).toLowerCase();
        for (const existingKey of Object.keys(copybooks)) {
          const existingBaseLower = getBasename(existingKey).toLowerCase();
          const existingStemLower = stripCopybookExtension(existingBaseLower);
          if (existingBaseLower === baseLower || existingStemLower === stemLower) {
            delete copybooks[existingKey];
          }
        }
        copybooks[base] = content;
        continue;
      }
      if (COBOL_EXTENSIONS.has(ext)) {
        cobolFiles.push([fileName, content]);
      }
    }

    const total = cobolFiles.length;
    if (total === 0) {
      return { results, errors, skippedJclFiles, copybooks };
    }

    const copybooksJson = JSON.stringify(copybooks);
    let done = 0;

    await Promise.all(
      cobolFiles.map(([fileName, source]) =>
        parseProgram({
          source,
          sourceName: fileName,
          copybooksJson,
          format,
          ignoreSyntaxErrors: false,
        })
          .then((irJson) => {
            results.set(fileName, irJson);
          })
          .catch((err: unknown) => {
            const msg = err instanceof Error ? err.message : String(err);
            errors.set(fileName, msg);
          })
          .finally(() => {
            done += 1;
            onProgress?.(done, total, fileName);
          }),
      ),
    );

    return { results, errors, skippedJclFiles, copybooks };
  }

  function terminate(): void {
    const err = new Error("Worker pool terminated");
    while (taskQueue.length > 0) {
      const pending = taskQueue.shift();
      pending?.reject(err);
    }
    const activeSlots = slots.splice(0, slots.length);
    for (const slot of activeSlots) {
      slot.dead = true;
      rejectAllPendingInSlot(slot, err);
      try {
        slot.worker.terminate();
      } catch {
        // Ignore terminate errors
      }
    }
    maxWorkersCache = null;
  }

  return {
    ensureReady,
    parseProgram,
    parseBatch,
    terminate,
  };
}
