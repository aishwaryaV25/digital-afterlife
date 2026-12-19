import { expect, test } from "vitest";

import { kindOf, readRows, readText } from "./preview";

test("shows pictures, sound, film, documents and text, and nothing it would have to run", () => {
  expect(["image/png", "audio/x-wav", "video/mp4", "application/pdf", "text/csv"].map(kindOf)).toEqual([
    "image",
    "audio",
    "video",
    "pdf",
    "table",
  ]);
  expect(["text/html", "application/json; charset=utf-8", "application/ld+json", "text/x-python"].map(kindOf)).toEqual(
    Array(4).fill("text"),
  );
  expect(["application/zip", "application/octet-stream", "", "image/tiff"].map(kindOf)).toEqual(Array(4).fill(null));
});

test("reads old text that is not UTF-8", () => {
  expect(readText(Uint8Array.of(99, 97, 102, 0xe9))).toEqual({ text: "café", cut: false });
  expect(readText(new TextEncoder().encode("café")).text).toBe("café");
});

test("cuts long text at the end of a line", () => {
  const { text, cut } = readText(new TextEncoder().encode("0123456789\n".repeat(30_000)));
  expect(cut).toBe(true);
  expect(text.endsWith("9\n")).toBe(true);
  expect(text.length).toBeLessThanOrEqual(200_001);
});

test("reads tables with quotes, line breaks and other separators", () => {
  expect(readRows('a,b\r\n"x, ""y""","two\nlines"\r\n', 10).rows).toEqual([
    ["a", "b"],
    ['x, "y"', "two\nlines"],
  ]);
  expect(readRows("a;b\n1,5;2", 10).rows).toEqual([
    ["a", "b"],
    ["1,5", "2"],
  ]);
  expect(readRows("a\tb\n1\t", 10).rows).toEqual([
    ["a", "b"],
    ["1", ""],
  ]);
  expect(readRows("a\nb\nc", 2)).toEqual({ rows: [["a"], ["b"]], cut: true });
  expect(readRows("", 2).rows).toEqual([]);
});
