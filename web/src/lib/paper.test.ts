import { expect, test } from "vitest";

import { fileName, memoryPage, planPage } from "./paper";

test("what people write stays text and cannot become a program", () => {
  const evil = `<script>alert("1")</script>`;
  const html = memoryPage(
    { title: evil, when: evil, who: evil, story: `${evil}\nsecond line\n\nnext part`, photos: [{ source: `data:x"onerror="1`, words: `"><b>` }] },
    "28 December 2026",
  );
  expect(html).not.toContain("<script");
  expect(html).not.toContain(`"onerror="`);
  expect(html).not.toContain("<b>");
  expect(html).toContain("second line</p>\n<p");
  expect(html).toContain("<br>second line");
  expect(planPage(evil, [{ what: evil, where: "a", who: "b" }], "today")).not.toContain("<script");
});

test("a page needs nothing from elsewhere", () => {
  const html = memoryPage({ title: "Us", when: "", who: "", story: "", photos: [] }, "today");
  expect(html).toContain("default-src 'none'");
  expect(html).not.toMatch(/https?:|<link|@import/);
  expect(html).not.toContain('<p class="facts"');
});

test("the file gets a name that every computer accepts", () => {
  expect(fileName('Nani: "1962" / Pune?', "memory")).toBe("Nani 1962 Pune.html");
  expect(fileName("நினைவுகள்", "memory")).toBe("நினைவுகள்.html");
  expect(fileName(" ..// ", "memory")).toBe("memory.html");
});
