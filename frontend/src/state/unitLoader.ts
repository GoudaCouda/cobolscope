import type { UnitPayload } from "../types/portal";

export interface UnitLoader {
  loadUnit: (unitKey: string, unitDataUrl?: string) => Promise<UnitPayload | null>;
  registerUnit: (unitKey: string, payload: UnitPayload) => void;
  getCachedUnit: (unitKey: string) => UnitPayload | undefined;
  getCachedSource: (key: string) => string | undefined;
  setCachedSource: (key: string, source: string) => void;
}

export function createUnitLoader(doc: Document = document): UnitLoader {
  const unitCache = new Map<string, UnitPayload>();
  const unitPending = new Map<string, Array<(payload: UnitPayload | null) => void>>();
  const sourceCache = new Map<string, string>();

  function registerUnit(unitKey: string, payload: UnitPayload): void {
    const normalized = payload || ({ unit_type: "program" } as UnitPayload);
    unitCache.set(unitKey, normalized);
    if (typeof normalized.source === "string") {
      sourceCache.set(unitKey, normalized.source);
    }
    const resolvers = unitPending.get(unitKey);
    if (resolvers) {
      unitPending.delete(unitKey);
      resolvers.forEach((fn) => fn(normalized));
    }
  }

  if (typeof window !== "undefined") {
    window.__COBOLSCOPE_LOAD_UNIT__ = registerUnit;
  }

  function loadUnit(unitKey: string, unitDataUrl?: string): Promise<UnitPayload | null> {
    const cached = unitCache.get(unitKey);
    if (cached) {
      return Promise.resolve(cached);
    }
    if (!unitDataUrl) {
      return Promise.resolve(null);
    }

    return new Promise((resolve) => {
      let pending = unitPending.get(unitKey);
      if (!pending) {
        pending = [];
        unitPending.set(unitKey, pending);
        const script = doc.createElement("script");
        script.src = unitDataUrl;
        script.async = true;
        script.onerror = () => {
          const resolvers = unitPending.get(unitKey);
          unitPending.delete(unitKey);
          resolvers?.forEach((fn) => fn(null));
        };
        doc.head.appendChild(script);
      }
      pending.push(resolve);
    });
  }

  return {
    loadUnit,
    registerUnit,
    getCachedUnit: (k) => unitCache.get(k),
    getCachedSource: (k) => sourceCache.get(k),
    setCachedSource: (k, s) => {
      sourceCache.set(k, s);
    },
  };
}
