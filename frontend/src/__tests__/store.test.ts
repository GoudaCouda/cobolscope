import { beforeEach, describe, expect, it, vi } from "vitest";
import { createUnitLoader } from "../state/unitLoader";
import { createPortalStore } from "../state/store";
import type { ManifestData, UnitPayload } from "../types/portal";

describe("unitLoader", () => {
  beforeEach(() => {
    document.head.innerHTML = "";
    delete window.__COBOLSCOPE_LOAD_UNIT__;
  });

  it("resolves pending loadUnit promises when __COBOLSCOPE_LOAD_UNIT__ is called and caches results", async () => {
    const loader = createUnitLoader();
    const payload: UnitPayload = {
      unit_type: "program",
      program_id: "PGMA",
      source: "       IDENTIFICATION DIVISION.",
    };

    const p1 = loader.loadUnit("program:PGMA", "data/PGMA.js");
    const p2 = loader.loadUnit("program:PGMA", "data/PGMA.js");

    // Only one <script> tag should be injected for concurrent requests
    expect(document.head.querySelectorAll("script").length).toBe(1);

    window.__COBOLSCOPE_LOAD_UNIT__?.("program:PGMA", payload);

    const [r1, r2] = await Promise.all([p1, p2]);
    expect(r1).toEqual(payload);
    expect(r2).toEqual(payload);
    expect(loader.getCachedUnit("program:PGMA")).toEqual(payload);
  });

  it("resolves null when unitDataUrl is missing", async () => {
    const loader = createUnitLoader();
    await expect(loader.loadUnit("program:NONE", undefined)).resolves.toBeNull();
  });

  it("resolves null cleanly on script error", async () => {
    const loader = createUnitLoader();
    const p = loader.loadUnit("program:ERR", "data/ERR.js");
    const script = document.head.querySelector("script");
    expect(script).not.toBeNull();
    script?.dispatchEvent(new Event("error"));
    await expect(p).resolves.toBeNull();
  });
});

describe("PortalStore", () => {
  const manifest: ManifestData = {
    programs: [
      {
        program_id: "PGMA",
        status: "SUCCESS",
        artifacts: { call_graph: "PGMA_graph.html", source: "PGMA.txt", data_dictionary_html: "PGMA_dict.html" },
      },
      {
        program_id: "PGMB",
        status: "SUCCESS",
        artifacts: { call_graph: "PGMB_graph.html", source: "PGMB.txt" },
      },
    ],
    jobs: [
      {
        job_name: "JOB1",
        programs_executed: ["PGMA"],
        artifacts: { html: "JOB1_job.html", source: "JOB1.jcl.txt" },
      },
    ],
  };

  it("tracks Back/Forward history across program and job selections", () => {
    const store = createPortalStore(manifest);
    expect(store.canNavBack()).toBe(false);
    expect(store.canNavForward()).toBe(false);

    store.selectProgram("PGMA");
    expect(store.getState().selectedProgramId).toBe("PGMA");
    expect(store.canNavBack()).toBe(false);

    store.selectProgram("PGMB", "source");
    expect(store.getState().selectedProgramId).toBe("PGMB");
    expect(store.getState().activeArtifactType).toBe("source");
    expect(store.canNavBack()).toBe(true);

    store.selectJob("JOB1");
    expect(store.getState().currentScope).toBe("jobs");
    expect(store.getState().selectedJobName).toBe("JOB1");

    store.navBack();
    expect(store.getState().selectedProgramId).toBe("PGMB");
    expect(store.getState().activeArtifactType).toBe("source");
    expect(store.canNavForward()).toBe(true);

    store.navBack();
    expect(store.getState().selectedProgramId).toBe("PGMA");
    expect(store.canNavBack()).toBe(false);

    store.navForward();
    expect(store.getState().selectedProgramId).toBe("PGMB");
  });

  it("discards stale async unit callbacks when user switches programs mid-load", async () => {
    const store = createPortalStore(manifest);
    const loader = createUnitLoader();
    const onMounted = vi.fn();

    store.selectProgram("PGMA");
    const guardA = store.captureSelectionGuard();
    const pendingA = loader.loadUnit("program:PGMA", "data/PGMA.js").then((p) => {
      if (!guardA()) return;
      onMounted(p?.program_id);
    });

    // User switches to PGMB before PGMA finishes loading
    store.selectProgram("PGMB");
    window.__COBOLSCOPE_LOAD_UNIT__?.("program:PGMA", { unit_type: "program", program_id: "PGMA" });
    await pendingA;

    expect(onMounted).not.toHaveBeenCalled();
  });
});

it("opens dictionary-only units without assuming a graph and keeps the source tab across programs", () => {
  const store = createPortalStore({
    programs: ["ONE", "TWO"].map((program_id) => ({
      program_id, status: "SUCCESS", has_call_graph: false,
      artifacts: { unit_data: program_id + ".js", source: "#source", data_dictionary: "#dict" },
    })),
  });
  store.selectProgram("ONE", "call_graph");
  expect(store.getState().activeArtifactType).toBe("data_dictionary");
  store.switchArtifact("source");
  store.selectProgram("TWO");
  expect(store.getState().activeArtifactType).toBe("source");
});
