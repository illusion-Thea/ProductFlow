import { describe, expect, it } from "vitest";

import { getHelpDocs, getHelpNavGroups } from "./HelpPage";

describe("Chinese help documents", () => {
  it("preserves the Chinese overview and navigation", () => {
    expect(getHelpDocs()[0].title).toBe("ProductFlow 文档概览");
    expect(getHelpNavGroups()[0].title).toBe("入门");
  });

  it("keeps navigation and section links resolvable after removing translations", () => {
    const pages = getHelpDocs();
    const slugs = pages.map((page) => page.slug);
    expect(new Set(slugs).size).toBe(pages.length);
    for (const group of getHelpNavGroups()) {
      for (const slug of group.pages) expect(slugs).toContain(slug);
    }
    for (const page of pages) {
      expect(page.sections.length).toBeGreaterThan(0);
      expect(new Set(page.sections.map((section) => section.id)).size).toBe(page.sections.length);
    }
  });
});
