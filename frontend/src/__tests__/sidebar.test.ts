import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPortalStore } from "../state/store";
import { mountSidebar } from "../views/Sidebar";
import type { ManifestData } from "../types/portal";

describe("Sidebar", () => {
  beforeEach(() => {
    document.body.innerHTML = `
      <aside id="portal-sidebar" class="portal-sidebar">
        <span id="sidebar-title">PROGRAMS</span>
        <button id="btn-scope-programs" class="segmented-btn active"></button>
        <button id="btn-scope-jobs" class="segmented-btn"></button>
        <input id="prog-search" type="search" />
        <button id="search-clear" style="display:none;"></button>
        <button id="filter-all" class="filter-chip active"></button>
        <button id="filter-success" class="filter-chip"></button>
        <button id="filter-failed" class="filter-chip"></button>
        <span id="prog-count-label"></span>
        <div id="program-list"></div>
      </aside>
      <div id="sidebar-splitter"></div>
      <span id="btn-toggle-sidebar-label">Programs</span>
    `;
  });

  it("caps initial render at 250 items and expands remaining items on button click", () => {
    const programs = Array.from({ length: 400 }, (_, i) => ({
      program_id: `PGM${String(i).padStart(4, "0")}`,
      status: "SUCCESS",
      total_paragraphs: 3,
      artifacts: { call_graph: `PGM${i}.html` },
    }));
    const manifest: ManifestData = { programs, jobs: [] };
    const store = createPortalStore(manifest);
    const sidebar = mountSidebar(store);

    expect(document.querySelectorAll(".program-item").length).toBe(250);
    const showAllBtn = document.querySelector("#program-list button") as HTMLButtonElement | null;
    expect(showAllBtn?.textContent).toContain("Show all 400 programs (150 more)");

    showAllBtn?.click();
    expect(document.querySelectorAll(".program-item").length).toBe(400);
    expect(sidebar).toBeDefined();
  });

  it("debounces search input and switches between programs and jobs", () => {
    vi.useFakeTimers();
    const manifest: ManifestData = {
      programs: [
        { program_id: "ALPHA", status: "SUCCESS" },
        { program_id: "BETA", status: "FAILED" },
      ],
      jobs: [{ job_name: "NIGHTLY", programs_executed: ["ALPHA"] }],
    };
    const store = createPortalStore(manifest);
    mountSidebar(store);

    const input = document.getElementById("prog-search") as HTMLInputElement;
    input.value = "BETA";
    input.dispatchEvent(new Event("input"));
    vi.advanceTimersByTime(150);

    const items = document.querySelectorAll(".program-item");
    expect(items.length).toBe(1);
    expect((items[0] as HTMLElement).dataset.id).toBe("BETA");

    store.switchScope("jobs");
    input.value = "";
    input.dispatchEvent(new Event("input"));
    vi.advanceTimersByTime(150);
    expect(document.querySelectorAll(".program-item").length).toBe(1);
    expect((document.querySelector(".program-item") as HTMLElement).dataset.id).toBe("NIGHTLY");
    vi.useRealTimers();
  });
});
