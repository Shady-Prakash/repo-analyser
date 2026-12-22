import { describe, expect, it } from "vitest";
import { formatWait, isValidRepo, normaliseRepo, spokenWait } from "./format.js";
import { escapeHtml, renderMarkdown } from "./markdown.js";
import { countLabel, pageItems, pagerModel } from "./pagination.js";

describe("repository input", () => {
  it("accepts URLs and deep links", () => {
    expect(normaliseRepo("https://github.com/pallets/flask/tree/main/src")).toBe("pallets/flask");
    expect(normaliseRepo(" github.com/expressjs/express.git/ ")).toBe("expressjs/express");
  });
  it("rejects what isn't owner/repo", () => {
    expect(isValidRepo("not a repo")).toBe(false);
    expect(isValidRepo("owner/..")).toBe(false);
    expect(isValidRepo("gin-gonic/gin")).toBe(true);
  });
});

describe("markdown", () => {
  it("escapes HTML from the model before adding markup", () => {
    const html = renderMarkdown("**bold** <img src=x onerror=alert(1)>");
    expect(html).toContain("<strong>bold</strong>");
    expect(html).not.toContain("<img");
    expect(escapeHtml(`"'<>&`)).toBe("&quot;&#39;&lt;&gt;&amp;");
  });
  it("renders code, lists and tables", () => {
    const html = renderMarkdown("## Title\n- a\n- b\n\n| x | y |\n|---|---|\n| 1 | 2 |\n\n```\n<b>\n```");
    expect(html).toContain("<h3>Title</h3>");
    expect(html).toContain("<ul><li>a</li><li>b</li></ul>");
    expect(html).toContain("<td>1</td>");
    expect(html).toContain("<pre><code>&lt;b&gt;</code></pre>");
  });
});

describe("pagination", () => {
  it("keeps a constant number of slots", () => {
    expect(pageItems(1, 12, 1)).toEqual([1, 2, 3, 4, 5, "…", 12]);
    expect(pageItems(6, 12, 1)).toEqual([1, "…", 5, 6, 7, "…", 12]);
    expect(pageItems(12, 12, 1)).toEqual([1, "…", 8, 9, 10, 11, 12]);
    expect(pageItems(2, 4, 1)).toEqual([1, 2, 3, 4]);
  });
  it("guesses one more page when the total is unknown", () => {
    const data = { page: 3, has_next: true, total_pages: null, items: [], per_page: 10 };
    expect(pagerModel(data, {})).toMatchObject({ last: 4, known: false, hasNext: true, hasPrev: true });
    expect(countLabel({ total: null, total_pages: 5, per_page: 10, items: [] })).toBe("40+");
  });
});

describe("waits", () => {
  it("formats countdowns", () => {
    expect(formatWait(75000)).toBe("1:15");
    expect(formatWait(3725000)).toBe("1:02:05");
    expect(spokenWait(30000)).toBe("less than a minute");
    expect(spokenWait(125 * 60000)).toBe("2 hours 5 minutes");
  });
});

describe("turned-off lists", () => {
  it("label the tab count 'off'", () => {
    expect(countLabel({ turned_off: "Pull requests are turned off", total: 0, items: [] })).toBe("off");
  });
});
