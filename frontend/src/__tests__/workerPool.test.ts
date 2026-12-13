import { afterEach, describe, expect, it, vi } from "vitest";
import {
  createCobolWasmRuntime,
  formatWasmError,
  normalizeWasmBaseUrl,
  type CobolRsWasmModule,
} from "../wasm/cobolWasmRuntime";
import { createWasmWorkerPool, type ParseTaskInput } from "../wasm/workerPool";

interface WorkerMessageIn {
  id: number;
  type: "init" | "parse";
  wasmBaseUrl?: string;
  payload?: ParseTaskInput;
}

interface FakeWorkerOptions {
  delayMs?: number;
  onPost?: (msg: WorkerMessageIn) => void;
  parseHandler?: (payload: ParseTaskInput) => { ok: true; irJson: string } | { ok: false; error: string };
}

class FakeWorker {
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: ErrorEvent) => void) | null = null;
  terminated = false;
  private readonly opts: FakeWorkerOptions;

  constructor(opts: FakeWorkerOptions = {}) {
    this.opts = opts;
  }

  postMessage(message: WorkerMessageIn): void {
    if (this.terminated) return;
    this.opts.onPost?.(message);

    const respond = () => {
      if (this.terminated || !this.onmessage) return;
      if (message.type === "init") {
        this.onmessage({
          data: { id: message.id, type: "init", ok: true },
        } as MessageEvent);
        return;
      }

      const payload = message.payload!;
      const outcome = this.opts.parseHandler
        ? this.opts.parseHandler(payload)
        : { ok: true as const, irJson: JSON.stringify({ programId: payload.sourceName, format: payload.format }) };

      this.onmessage({
        data: { id: message.id, type: "parse", ...outcome },
      } as MessageEvent);
    };

    const delay = this.opts.delayMs ?? 0;
    if (delay > 0) {
      setTimeout(respond, delay);
    } else {
      queueMicrotask(respond);
    }
  }

  terminate(): void {
    this.terminated = true;
  }
}

describe("createWasmWorkerPool", () => {
  const originalHw = Object.getOwnPropertyDescriptor(navigator, "hardwareConcurrency");

  afterEach(() => {
    if (originalHw) {
      Object.defineProperty(navigator, "hardwareConcurrency", originalHw);
    }
    vi.restoreAllMocks();
  });

  it("does not spawn workers until ensureReady or parseProgram is called", async () => {
    let spawnCount = 0;
    const spawned: FakeWorker[] = [];
    const pool = createWasmWorkerPool({
      wasmBaseUrl: "/assets/wasm/",
      workerFactory: () => {
        spawnCount += 1;
        const w = new FakeWorker();
        spawned.push(w);
        return w as unknown as Worker;
      },
    });

    expect(spawnCount).toBe(0);

    await pool.ensureReady();
    expect(spawnCount).toBe(1);

    const irJson = await pool.parseProgram({
      source: "       PROGRAM-ID. DEMO1.",
      sourceName: "DEMO1.cbl",
      copybooksJson: "{}",
      format: "FIXED",
      ignoreSyntaxErrors: false,
    });
    expect(JSON.parse(irJson)).toMatchObject({ programId: "DEMO1.cbl" });
    expect(spawnCount).toBe(1);

    pool.terminate();
    expect(spawned[0].terminated).toBe(true);

    const pool2 = createWasmWorkerPool({
      workerFactory: () => {
        spawnCount += 1;
        return new FakeWorker() as unknown as Worker;
      },
    });
    expect(spawnCount).toBe(1);
    await pool2.parseProgram({
      source: "       PROGRAM-ID. DEMO2.",
      sourceName: "DEMO2.cbl",
      copybooksJson: "{}",
      format: "FIXED",
      ignoreSyntaxErrors: false,
    });
    expect(spawnCount).toBe(2);
    pool2.terminate();
  });

  it("caps concurrent workers at min(4, hardwareConcurrency) and drains queued jobs cleanly", async () => {
    Object.defineProperty(navigator, "hardwareConcurrency", {
      value: 8,
      configurable: true,
    });

    let spawnCount = 0;
    let inFlight = 0;
    let maxInFlight = 0;

    const pool = createWasmWorkerPool({
      workerFactory: () => {
        spawnCount += 1;
        const w = new FakeWorker({
          delayMs: 10,
          onPost: (msg) => {
            if (msg.type === "parse") {
              inFlight += 1;
              if (inFlight > maxInFlight) maxInFlight = inFlight;
            }
          },
          parseHandler: (payload) => {
            inFlight -= 1;
            return { ok: true, irJson: JSON.stringify({ programId: payload.sourceName }) };
          },
        });
        return w as unknown as Worker;
      },
    });

    const jobs = Array.from({ length: 10 }, (_, idx) =>
      pool.parseProgram({
        source: `       PROGRAM-ID. P${idx}.`,
        sourceName: `P${idx}.cbl`,
        copybooksJson: "{}",
        format: "FIXED",
        ignoreSyntaxErrors: false,
      }),
    );

    const results = await Promise.all(jobs);
    expect(results).toHaveLength(10);
    expect(spawnCount).toBe(4);
    expect(maxInFlight).toBe(4);
    expect(inFlight).toBe(0);

    pool.terminate();

    Object.defineProperty(navigator, "hardwareConcurrency", {
      value: 2,
      configurable: true,
    });
    let lowCapSpawns = 0;
    const lowCapPool = createWasmWorkerPool({
      workerFactory: () => {
        lowCapSpawns += 1;
        return new FakeWorker({ delayMs: 5 }) as unknown as Worker;
      },
    });
    await Promise.all(
      Array.from({ length: 5 }, (_, idx) =>
        lowCapPool.parseProgram({
          source: `       PROGRAM-ID. L${idx}.`,
          sourceName: `L${idx}.cbl`,
          copybooksJson: "{}",
          format: "FIXED",
          ignoreSyntaxErrors: false,
        }),
      ),
    );
    expect(lowCapSpawns).toBe(2);
    lowCapPool.terminate();
  });

  it("separates .jcl files into skippedJclFiles and .cpy/.copy files into copybooks while parsing .cbl/.cob batch with progress callbacks", async () => {
    const receivedCopybooksJsons: string[] = [];
    const pool = createWasmWorkerPool({
      workerFactory: () =>
        new FakeWorker({
          parseHandler: (payload) => {
            receivedCopybooksJsons.push(payload.copybooksJson);
            return { ok: true, irJson: JSON.stringify({ programId: payload.sourceName }) };
          },
        }) as unknown as Worker,
    });

    const files = new Map<string, string>([
      ["cobol/PROG1.cbl", "       PROGRAM-ID. PROG1."],
      ["cobol/PROG2.COB", "       PROGRAM-ID. PROG2."],
      ["jcl/NIGHTLY.jcl", "//NIGHTLY JOB"],
      ["copy/CUSTCPY.cpy", "       01 CUST-NAME PIC X(20)."],
      ["ADDR.copy", "       01 ADDR-LINE PIC X(30)."],
    ]);

    const progressUpdates: Array<{ done: number; total: number; currentFile: string }> = [];
    const batch = await pool.parseBatch(
      files,
      "FIXED",
      (done, total, currentFile) => {
        progressUpdates.push({ done, total, currentFile });
      },
      {
        "CUSTCPY.cpy": "       01 OLD-CUST PIC X(10).",
        "BUNDLED.cpy": "       01 BUNDLED-REC PIC X(5).",
      },
    );

    expect(batch.skippedJclFiles).toEqual(["jcl/NIGHTLY.jcl"]);
    expect(batch.copybooks).toEqual({
      "BUNDLED.cpy": "       01 BUNDLED-REC PIC X(5).",
      "CUSTCPY.cpy": "       01 CUST-NAME PIC X(20).",
      "ADDR.copy": "       01 ADDR-LINE PIC X(30).",
    });
    expect(batch.errors.size).toBe(0);
    expect(Array.from(batch.results.keys()).sort()).toEqual(["cobol/PROG1.cbl", "cobol/PROG2.COB"]);
    expect(receivedCopybooksJsons).toHaveLength(2);
    expect(JSON.parse(receivedCopybooksJsons[0])).toEqual(batch.copybooks);
    expect(progressUpdates).toHaveLength(2);
    expect(progressUpdates.map((p) => p.done)).toEqual([1, 2]);
    expect(progressUpdates.every((p) => p.total === 2)).toBe(true);

    pool.terminate();
  });

  it("propagates per-file parse errors in errors map without aborting the remaining batch", async () => {
    const pool = createWasmWorkerPool({
      workerFactory: () =>
        new FakeWorker({
          parseHandler: (payload) => {
            if (payload.sourceName === "BAD.cbl") {
              return { ok: false, error: "Syntax error at line 3" };
            }
            return { ok: true, irJson: JSON.stringify({ programId: payload.sourceName }) };
          },
        }) as unknown as Worker,
    });

    const files = new Map<string, string>([
      ["GOOD1.cbl", "       PROGRAM-ID. GOOD1."],
      ["BAD.cbl", "       BROKEN COBOL"],
      ["GOOD2.cob", "       PROGRAM-ID. GOOD2."],
    ]);

    const progressDone: number[] = [];
    const batch = await pool.parseBatch(files, "FIXED", (done) => {
      progressDone.push(done);
    });

    expect(Array.from(batch.results.keys()).sort()).toEqual(["GOOD1.cbl", "GOOD2.cob"]);
    expect(batch.errors.get("BAD.cbl")).toContain("Syntax error at line 3");
    expect(batch.errors.size).toBe(1);
    expect(progressDone).toEqual([1, 2, 3]);

    pool.terminate();
  });

  it("handles JCL/copybook-only batches without spawning workers and rejects queued tasks on terminate", async () => {
    let spawnCount = 0;
    const pool = createWasmWorkerPool({
      maxWorkers: 1,
      workerFactory: () => {
        spawnCount += 1;
        return new FakeWorker({ delayMs: 25 }) as unknown as Worker;
      },
    });

    const emptyBatch = await pool.parseBatch(
      new Map([
        ["RUN.jcl", "//RUN JOB"],
        ["REC.cpy", "       01 REC PIC X."],
        ["README.md", "# Docs"],
      ]),
      "FIXED",
    );
    expect(spawnCount).toBe(0);
    expect(emptyBatch.skippedJclFiles).toEqual(["RUN.jcl"]);
    expect(emptyBatch.copybooks).toEqual({ "REC.cpy": "       01 REC PIC X." });
    expect(emptyBatch.results.size).toBe(0);
    expect(emptyBatch.errors.size).toBe(0);

    const pending = pool.parseProgram({
      source: "       PROGRAM-ID. SLOW.",
      sourceName: "SLOW.cbl",
      copybooksJson: "{}",
      format: "FIXED",
      ignoreSyntaxErrors: false,
    });
    pool.terminate();
    await expect(pending).rejects.toThrow("Worker pool terminated");
  });

  it("replaces a crashed worker on worker.onerror and continues draining queued tasks", async () => {
    let spawnCount = 0;
    const workers: FakeWorker[] = [];

    const pool = createWasmWorkerPool({
      maxWorkers: 1,
      workerFactory: () => {
        spawnCount += 1;
        const workerIndex = spawnCount;
        const w = new FakeWorker({
          delayMs: 5,
          onPost: (msg) => {
            if (workerIndex === 1 && msg.type === "parse") {
              setTimeout(() => {
                w.onerror?.({ message: "Worker crashed" } as ErrorEvent);
              }, 1);
            }
          },
          parseHandler: (payload) => ({
            ok: true,
            irJson: JSON.stringify({ programId: payload.sourceName }),
          }),
        });
        workers.push(w);
        return w as unknown as Worker;
      },
    });

    const first = pool.parseProgram({
      source: "       PROGRAM-ID. FIRST.",
      sourceName: "FIRST.cbl",
      copybooksJson: "{}",
      format: "FIXED",
      ignoreSyntaxErrors: false,
    });
    const second = pool.parseProgram({
      source: "       PROGRAM-ID. SECOND.",
      sourceName: "SECOND.cbl",
      copybooksJson: "{}",
      format: "FIXED",
      ignoreSyntaxErrors: false,
    });

    await expect(first).rejects.toThrow("Worker crashed");
    await expect(second).resolves.toContain("SECOND.cbl");
    expect(spawnCount).toBe(2);
    expect(workers[0].terminated).toBe(true);
    expect(workers[1].terminated).toBe(false);

    pool.terminate();
  });

  it("cleans up failed init slots and retries cleanly on subsequent ensureReady", async () => {
    let attempt = 0;
    const workers: Array<{ terminated: boolean }> = [];

    const pool = createWasmWorkerPool({
      workerFactory: () => {
        attempt += 1;
        const currentAttempt = attempt;
        const w: {
          onmessage: ((event: MessageEvent) => void) | null;
          onerror: ((event: ErrorEvent) => void) | null;
          terminated: boolean;
          postMessage: (msg: WorkerMessageIn) => void;
          terminate: () => void;
        } = {
          onmessage: null,
          onerror: null,
          terminated: false,
          postMessage(msg: WorkerMessageIn) {
            queueMicrotask(() => {
              if (msg.type === "init" && currentAttempt === 1) {
                w.onmessage?.({
                  data: { id: msg.id, type: "init", ok: false, error: "WASM fetch failed" },
                } as MessageEvent);
                return;
              }
              if (msg.type === "init") {
                w.onmessage?.({ data: { id: msg.id, type: "init", ok: true } } as MessageEvent);
                return;
              }
              w.onmessage?.({
                data: {
                  id: msg.id,
                  type: "parse",
                  ok: true,
                  irJson: JSON.stringify({ programId: msg.payload?.sourceName }),
                },
              } as MessageEvent);
            });
          },
          terminate() {
            w.terminated = true;
          },
        };
        workers.push(w);
        return w as unknown as Worker;
      },
    });

    await expect(pool.ensureReady()).rejects.toThrow("WASM fetch failed");
    expect(workers[0].terminated).toBe(true);

    await expect(pool.ensureReady()).resolves.toBeUndefined();
    expect(attempt).toBe(2);
    expect(workers[1].terminated).toBe(false);

    const irJson = await pool.parseProgram({
      source: "       PROGRAM-ID. RECOVERED.",
      sourceName: "RECOVERED.cbl",
      copybooksJson: "{}",
      format: "FIXED",
      ignoreSyntaxErrors: false,
    });
    expect(JSON.parse(irJson)).toMatchObject({ programId: "RECOVERED.cbl" });

    pool.terminate();
  });

  it("falls back to 2 workers when hardwareConcurrency is 0 or undefined and ignores non-finite maxWorkers", async () => {
    for (const hwValue of [0, undefined]) {
      Object.defineProperty(navigator, "hardwareConcurrency", {
        value: hwValue,
        configurable: true,
      });

      let spawns = 0;
      const pool = createWasmWorkerPool({
        maxWorkers: Number.NaN,
        workerFactory: () => {
          spawns += 1;
          return new FakeWorker({ delayMs: 10 }) as unknown as Worker;
        },
      });

      await Promise.all(
        Array.from({ length: 5 }, (_, idx) =>
          pool.parseProgram({
            source: `       PROGRAM-ID. FB${idx}.`,
            sourceName: `FB${idx}.cbl`,
            copybooksJson: "{}",
            format: "FIXED",
            ignoreSyntaxErrors: false,
          }),
        ),
      );
      expect(spawns).toBe(2);
      pool.terminate();
    }
  });

  it("shared cobolWasmRuntime handles init caching, failure retry, parse dispatch, and error formatting", async () => {
    expect(normalizeWasmBaseUrl(undefined)).toBe("assets/wasm/");
    expect(normalizeWasmBaseUrl(" /custom/wasm ")).toBe("/custom/wasm/");
    expect(formatWasmError(new Error("boom"))).toBe("boom");
    expect(formatWasmError("rust JsValue error")).toBe("rust JsValue error");
    expect(formatWasmError({ code: 42 })).toBe('{"code":42}');

    let importCalls = 0;
    let initCalls = 0;
    let shouldFailInit = true;
    const loadedUrls: string[] = [];
    const initArgs: unknown[] = [];

    const runtime = createCobolWasmRuntime({
      importModule: async (jsUrl): Promise<CobolRsWasmModule> => {
        importCalls += 1;
        loadedUrls.push(jsUrl);
        return {
          default: async (arg) => {
            initCalls += 1;
            initArgs.push(arg);
            if (shouldFailInit) {
              throw new Error("Network error loading wasm");
            }
          },
          parse_cobol: (source, sourceName) => {
            if (source.includes("SYNTAX_ERR")) {
              throw "Unexpected token at line 2";
            }
            return JSON.stringify({ sourceName, ok: true });
          },
        };
      },
    });

    const failedInit = await runtime.handleMessage({
      id: 1,
      type: "init",
      wasmBaseUrl: "/portal/assets/wasm",
    });
    expect(failedInit).toEqual({
      id: 1,
      type: "init",
      ok: false,
      error: "Network error loading wasm",
    });

    shouldFailInit = false;
    const okInit = await runtime.handleMessage({
      id: 2,
      type: "init",
      wasmBaseUrl: "/portal/assets/wasm",
    });
    expect(okInit).toEqual({ id: 2, type: "init", ok: true });
    expect(importCalls).toBe(2);
    expect(loadedUrls).toEqual([
      "/portal/assets/wasm/cobol_rs.js",
      "/portal/assets/wasm/cobol_rs.js",
    ]);
    expect(initArgs[1]).toEqual({ module_or_path: "/portal/assets/wasm/cobol_rs_bg.wasm" });

    const okParse = await runtime.handleMessage({
      id: 3,
      type: "parse",
      payload: {
        source: "       PROGRAM-ID. TEST1.",
        sourceName: "TEST1.cbl",
        copybooksJson: "{}",
        format: "FIXED",
        ignoreSyntaxErrors: false,
      },
    });
    expect(okParse).toEqual({
      id: 3,
      type: "parse",
      ok: true,
      irJson: '{"sourceName":"TEST1.cbl","ok":true}',
    });
    // Cached WASM module should be reused without re-importing or re-initializing
    expect(importCalls).toBe(2);
    expect(initCalls).toBe(2);

    const errParse = await runtime.handleMessage({
      id: 4,
      type: "parse",
      payload: {
        source: "SYNTAX_ERR",
        sourceName: "BAD.cbl",
        copybooksJson: "{}",
        format: "FIXED",
        ignoreSyntaxErrors: false,
      },
    });
    expect(errParse).toEqual({
      id: 4,
      type: "parse",
      ok: false,
      error: "Unexpected token at line 2",
    });
  });

  it("falls back to main-thread runtime cleanly when global Worker is unavailable", async () => {
    const pool = createWasmWorkerPool({ wasmBaseUrl: "/missing/wasm/" });
    // In jsdom, Worker is undefined, so ensureReady exercises createMainThreadFallbackWorker
    // and surfaces a clean rejection when cobol_rs.js cannot be loaded without crashing.
    await expect(pool.ensureReady()).rejects.toThrow();
    pool.terminate();
  });
});
