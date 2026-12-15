import { beforeEach, describe, expect, it, vi } from "vitest";
import { createCallGraphView } from "../views/CallGraphView";
import { createJclPipelineView } from "../views/JclPipelineView";
import type { CallGraphPayload, UnitPayload } from "../types/portal";

function createMockCytoscapeFactory() {
  const removeFn = vi.fn();
  const addFn = vi.fn();
  const resizeFn = vi.fn();
  const fitFn = vi.fn();
  const runFn = vi.fn();
  const layoutFn = vi.fn(() => ({ run: runFn }));
  const elementsFn = vi.fn(() => ({ remove: removeFn, length: 1, removeClass: vi.fn(), addClass: vi.fn() }));

  const instance = {
    on: vi.fn(),
    batch: vi.fn((cb: () => void) => cb()),
    elements: elementsFn,
    add: addFn,
    resize: resizeFn,
    fit: fitFn,
    layout: layoutFn,
    nodes: vi.fn(() => ({ filter: () => ({ first: () => ({ length: 0 }) }) })),
    center: vi.fn(),
  };

  const factory = vi.fn(() => instance);
  return { factory, instance, removeFn, addFn, runFn };
}

describe("CallGraphView & JclPipelineView", () => {
  beforeEach(() => {
    document.body.innerHTML = `
      <div id="native-graph-view"></div>
      <div id="native-jcl-view"></div>
    `;
    delete window.cytoscape;
  });

  it("reports isAvailable() === false cleanly when cytoscape is missing", () => {
    const cg = createCallGraphView({
      getProgramIds: () => new Set(["PGMA"]),
      onSelectProgram: vi.fn(),
    });
    expect(cg.isAvailable()).toBe(false);
  });

  it("reuses one persistent Cytoscape instance across consecutive program mounts", () => {
    const mock = createMockCytoscapeFactory();
    window.cytoscape = mock.factory;

    const cg = createCallGraphView({
      getProgramIds: () => new Set(["PGMA", "PGMB"]),
      onSelectProgram: vi.fn(),
    });
    const container = document.getElementById("native-graph-view") as HTMLElement;

    const payloadA: CallGraphPayload = {
      graph: { program_id: "PGMA", nodes: [{ id: "A" }], edges: [] },
      cytoElements: [{ data: { id: "A", label: "0000-MAIN" } }],
      initialEnginePreference: "dagre",
    };
    const payloadB: CallGraphPayload = {
      graph: { program_id: "PGMB", nodes: [{ id: "B1" }, { id: "B2" }], edges: [{ id: "e1" }] },
      cytoElements: [{ data: { id: "B1", label: "1000-START" } }],
      initialEnginePreference: "breadthfirst",
    };

    expect(cg.mount(container, payloadA, "000000 0000-MAIN.")).toBe(true);
    expect(cg.mount(container, payloadB, "000000 1000-START.")).toBe(true);

    // Cytoscape constructor called only once; elements swapped in-place
    expect(mock.factory).toHaveBeenCalledTimes(1);
    expect(mock.removeFn).toHaveBeenCalledTimes(2);
    expect(mock.addFn).toHaveBeenCalledTimes(2);
    expect(document.getElementById("ngraph-stats")?.textContent).toContain("2 routines");

    // Also handles legacy/dict-keyed graph.nodes and "cytoscape" engine preference
    const payloadDict = {
      graph: {
        program_id: "PGMC",
        nodes: { C1: { id: "C1", label: "MAIN-PARA", start_line: 10, end_line: 12 } },
        edges: [],
      },
      cytoElements: [{ data: { id: "C1", label: "MAIN-PARA" } }],
      initialEnginePreference: "cytoscape",
    } as unknown as CallGraphPayload;
    expect(cg.mount(container, payloadDict, "000000 MAIN-PARA.")).toBe(true);
    expect(document.getElementById("ngraph-stats")?.textContent).toContain("1 routines");
    expect((document.getElementById("ngraph-engine") as HTMLSelectElement)?.value).toBe("dagre");
  });

  it("renders JCL steps table and triggers onSelectProgram for known COBOL programs", () => {
    const onSelectProgram = vi.fn();
    const jclView = createJclPipelineView({
      getProgramIds: () => new Set(["PGMA"]),
      onSelectProgram,
    });
    const container = document.getElementById("native-jcl-view") as HTMLElement;
    const payload: UnitPayload = {
      unit_type: "job",
      job_name: "NIGHTLY",
      jcl_model: {
        job_name: "NIGHTLY",
        steps: [
          {
            step_name: "STEP01",
            target: "PGMA",
            dd_statements: [{ ddname: "INFILE", dsn: "PROD.CUST", disp: ["SHR"] }],
          },
        ],
      },
    };

    expect(jclView.mount(container, payload, "jcl_steps")).toBe(true);
    const btn = document.querySelector("#njcl-steps-tbody .conn-pill") as HTMLButtonElement;
    expect(btn?.textContent).toBe("PGMA");
    btn.click();
    expect(onSelectProgram).toHaveBeenCalledWith("PGMA");
  });
});

it("projects native transfers without inventing resolved targets or merging repeated sites", () => {
  const mock = createMockCytoscapeFactory();
  window.cytoscape = mock.factory;
  const cg = createCallGraphView({ getProgramIds: () => new Set(), onSelectProgram: vi.fn() });
  const site = { source: "r0", target: "r1", edge_type: "PERFORM", operand: "WORK" };
  const graph = {
    program_id: "SITES",
    nodes: [{ id: "r0", label: "MAIN" }, { id: "r1", label: "WORK" }],
    edges: [{ ...site, line_number: 5 }, { ...site, line_number: 6 }],
    unresolved: [{ source: "r0", edge_type: "GO_TO", line_number: 7, operand: "MISSING" }],
  };
  const container = document.createElement("div");
  document.body.replaceChildren(container);
  expect(cg.mount(container, { graph }, "")).toBe(true);
  const elements = mock.addFn.mock.calls[0][0];
  expect(elements).toHaveLength(4);
  expect(elements[2].data.id).not.toBe(elements[3].data.id);
  expect(elements[0].data.transfers).toEqual(["L5 PERFORM WORK", "L6 PERFORM WORK", "L7 GO TO MISSING (unresolved)"]);
  expect(document.getElementById("ngraph-stats")?.textContent).toContain("1 unresolved");
});
