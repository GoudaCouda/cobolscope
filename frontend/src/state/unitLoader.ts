import type { UnitPayload } from "../types/portal";

export interface UnitLoader {
  loadUnit: (unitKey: string, unitDataUrl?: string) => Promise<UnitPayload | null>;
  registerUnit: (unitKey: string, payload: UnitPayload) => void;
  getCachedUnit: (unitKey: string) => UnitPayload | undefined;
  removeUnit: (unitKey: string) => void;
  clearUnitsByPrefix: (prefix: string) => void;
  listUnitKeys: () => string[];
  registerCopybooks: (copybooks: Record<string, string>) => void;
  getCopybooks: () => Record<string, string>;
  getCachedSource: (key: string) => string | undefined;
  setCachedSource: (key: string, source: string) => void;
}

const pendingCopybooks: Array<Record<string, string>> = [];
if (typeof window !== "undefined" && !window.__COBOLSCOPE_LOAD_COPYBOOKS__) {
  window.__COBOLSCOPE_LOAD_COPYBOOKS__ = (copybooks: Record<string, string>) => {
    if (copybooks && typeof copybooks === "object") {
      pendingCopybooks.push(copybooks);
    }
  };
}

export function createUnitLoader(doc: Document = document): UnitLoader {
  const unitCache = new Map<string, UnitPayload>();
  const unitPending = new Map<string, Array<(payload: UnitPayload | null) => void>>();
  const sourceCache = new Map<string, string>();
  const copybookCache = new Map<string, string>();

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

  function registerCopybooks(copybooks: Record<string, string>): void {
    if (!copybooks || typeof copybooks !== "object") return;
    for (const [name, content] of Object.entries(copybooks)) {
      if (typeof content === "string") {
        copybookCache.set(name, content);
      }
    }
  }

  function getCopybooks(): Record<string, string> {
    const out: Record<string, string> = {};
    copybookCache.forEach((content, name) => {
      out[name] = content;
    });
    return out;
  }

  function removeUnit(unitKey: string): void {
    unitCache.delete(unitKey);
    sourceCache.delete(unitKey);
  }

  function clearUnitsByPrefix(prefix: string): void {
    for (const key of Array.from(unitCache.keys())) {
      if (key.startsWith(prefix)) {
        unitCache.delete(key);
      }
    }
    for (const key of Array.from(sourceCache.keys())) {
      if (key.startsWith(prefix)) {
        sourceCache.delete(key);
      }
    }
  }

  function listUnitKeys(): string[] {
    return Array.from(unitCache.keys());
  }

  if (typeof window !== "undefined") {
    window.__COBOLSCOPE_LOAD_UNIT__ = registerUnit;
    window.__COBOLSCOPE_LOAD_COPYBOOKS__ = registerCopybooks;
    while (pendingCopybooks.length > 0) {
      const batch = pendingCopybooks.shift();
      if (batch) {
        registerCopybooks(batch);
      }
    }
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
    removeUnit,
    clearUnitsByPrefix,
    listUnitKeys,
    registerCopybooks,
    getCopybooks,
    getCachedSource: (k) => sourceCache.get(k),
    setCachedSource: (k, s) => {
      sourceCache.set(k, s);
    },
  };
}
