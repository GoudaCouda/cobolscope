import { describe, expect, it } from "vitest";
import { createCodeViewer, escapeHtml, formatCodeLineHtml } from "../views/CodeViewer";

describe("CodeViewer", () => {
  it("escapes HTML entities safely and styles COBOL comments", () => {
    expect(escapeHtml(`<A & 'B'>`)).toBe("&lt;A &amp; &#39;B&#39;&gt;");
    const commentHtml = formatCodeLineHtml("000100* THIS IS A COMMENT");
    expect(commentHtml.startsWith('<span class="code-comment">')).toBe(true);
    expect(commentHtml).not.toContain("code-word");

    const codeHtml = formatCodeLineHtml("000200     MOVE WS-CUST-KEY TO OUT-REC.");
    expect(codeHtml).toContain('data-word="WS-CUST-KEY"');
  });

  it("virtualizes files over 300 lines and highlights scrolled target lines", () => {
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

    const lines = Array.from({ length: 5000 }, (_, i) =>
      `${String((i + 1) * 10).padStart(6, "0")}     MOVE A TO B-${i + 1}.`
    );
    viewer.setSource(lines.join("\n"));

    // Only viewport + overscan rows + bottom spacer should exist in DOM
    expect(tbody.children.length).toBeLessThan(150);

    viewer.highlightLines(2500, 2502);
    const targetRow = document.getElementById("test-line-2500");
    expect(targetRow).not.toBeNull();
    expect(targetRow?.classList.contains("line-highlighted")).toBe(true);
    expect(targetRow?.classList.contains("line-highlight-start")).toBe(true);
  });
});
