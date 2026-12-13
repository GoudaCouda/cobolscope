import {
  createCobolWasmRuntime,
  type CobolWorkerRequest,
  type CobolWorkerResponse,
} from "./cobolWasmRuntime";

export type {
  CobolParsePayload,
  CobolWorkerRequest,
  CobolWorkerResponse,
} from "./cobolWasmRuntime";

interface WorkerScopeLike {
  onmessage: ((event: MessageEvent<CobolWorkerRequest>) => void) | null;
  postMessage: (message: CobolWorkerResponse) => void;
}

const runtime = createCobolWasmRuntime();

if (typeof window === "undefined" && typeof globalThis !== "undefined") {
  const scope = globalThis as unknown as WorkerScopeLike;
  if (typeof scope.postMessage === "function") {
    scope.onmessage = (event: MessageEvent<CobolWorkerRequest>) => {
      void runtime.handleMessage(event.data).then((response) => {
        scope.postMessage(response);
      });
    };
  }
}
