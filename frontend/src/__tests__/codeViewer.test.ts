import { describe, expect, it } from "vitest";
import { createCodeViewer, escapeHtml, formatCodeLineHtml } from "../views/CodeViewer";

describe("CodeViewer (CodeMirror 6)", () => {
  it("keeps legacy escapeHtml and formatCodeLineHtml helpers working", () => {
    expect(escapeHtml(`<A & 'B'>`)).toBe("&lt;A &amp; &#39;B&#39;&gt;");
    const commentHtml = formatCodeLineHtml("000100* THIS IS A COMMENT");
    expect(commentHtml.startsWith('<span class="code-comment">')).toBe(true);
    expect(commentHtml).not.toContain("code-word");

    const codeHtml = formatCodeLineHtml("000200     MOVE WS-CUST-KEY TO OUT-REC.");
    expect(codeHtml).toContain('data-word="WS-CUST-KEY"');
  });

  it("mounts CodeMirror 6, virtualizes 5000 lines, highlights lines/words, searches, and toggles editability", () => {
    const wrap = document.createElement("div");
    wrap.className = "source-table-wrap";
    Object.defineProperty(wrap, "clientHeight", { value: 400, configurable: true });
    const table = document.createElement("table");
    const tbody = document.createElement("tbody");
    table.appendChild(tbody);
    wrap.appendChild(table);
    document.body.appendChild(wrap);

    const viewer = createCodeViewer({
      tbody,
      table,
      scrollContainer: wrap,
      lineIdPrefix: "test-line-",
    });

    expect(table.style.display).toBe("none");
    expect(wrap.querySelector(".cm-editor")).not.toBeNull();

    const lines = Array.from({ length: 5000 }, (_, i) =>
      i === 1
        ? "000020     MOVE WS-CUST-KEY TO OUT-REC."
        : `${String((i + 1) * 10).padStart(6, "0")}     MOVE A TO B-${i + 1}.`
    );
    viewer.setSource(lines.join("\n"));

    expect(viewer.getLineCount()).toBe(5000);
    // CodeMirror renders viewport subset rather than all 5000 DOM lines
    const renderedLines = wrap.querySelectorAll(".cm-line");
    expect(renderedLines.length).toBeGreaterThan(0);
    expect(renderedLines.length).toBeLessThan(200);

    viewer.highlightLines(2, 2);
    const line2El = document.getElementById("test-line-2");
    expect(line2El).not.toBeNull();
    expect(line2El?.classList.contains("line-highlighted")).toBe(true);
    expect(line2El?.classList.contains("line-highlight-start")).toBe(true);

    viewer.highlightWord("WS-CUST-KEY", true);
    expect(wrap.querySelector(".var-highlight")?.textContent).toBe("WS-CUST-KEY");

    expect(viewer.jumpOrSearch("2")).toBe(2);
    expect(viewer.jumpOrSearch("OUT-REC", { highlightMatch: true })).toBe(2);
    expect(wrap.querySelector(".var-highlight")?.textContent).toBe("OUT-REC");

    const cmContent = wrap.querySelector(".cm-content") as HTMLElement | null;
    expect(cmContent?.getAttribute("contenteditable")).toBe("false");
    viewer.setEditable(true);
    expect(cmContent?.getAttribute("contenteditable")).toBe("true");
    expect(viewer.getSource()).toContain("WS-CUST-KEY");

    viewer.destroy();
    wrap.remove();
  });
});
