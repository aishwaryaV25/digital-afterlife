import { expect, test } from "vitest";

import { yearPage } from "./paper";
import { QUESTIONS } from "./questions";
import { type Day, fromText, holds, isDate, join, level, months, move, rows, sameDay, weekday } from "./year";
import { wav } from "./voice";

const day = (date: string, more: Partial<Day> = {}): Day => ({ date, question: "", words: "x", changed: 0, ...more });

test("a year has all its days, also a leap year", () => {
  expect(months(2026).flat()).toHaveLength(365);
  expect(months(2028).flat()).toHaveLength(366);
  expect(months(2028)[1]!.at(-1)).toBe("2028-02-29");
  expect(weekday("2026-12-28")).toBe(0);
  expect(move("2026-12-31", 1)).toBe("2027-01-01");
  expect(["2026-02-29", "2026-1-1", "x", "2026-13-01"].map(isDate)).toEqual([false, false, false, false]);
});

test("days in a row go on over the new year, and today may still be empty", () => {
  const filled = ["2026-12-30", "2026-12-31", "2027-01-01", "2026-05-01"];
  expect(rows(filled, "2027-01-02")).toEqual({ longest: 3, current: 3 });
  expect(rows(filled, "2027-01-01")).toEqual({ longest: 3, current: 3 });
  expect(rows(filled, "2027-01-03")).toEqual({ longest: 3, current: 0 });
  expect(rows([], "2027-01-03")).toEqual({ longest: 0, current: 0 });
});

test("a day shines more, the more it holds", () => {
  const photo = new Blob(["p"]);
  expect([undefined, day("a", { words: " " }), day("a"), day("a", { photo }), day("a", { photo, voice: photo })].map(level)).toEqual([0, 0, 1, 2, 3]);
  expect(holds(day("a", { photo }))).toBe("words, a photo");
});

test("the same day comes back from other years", () => {
  const all = [day("2024-12-28"), day("2025-12-28"), day("2026-12-28"), day("2025-12-27")];
  expect(sameDay(all, "2026-12-28").map(({ date }) => date)).toEqual(["2025-12-28", "2024-12-28"]);
});

test("a memory joins the day without replacing what is there", () => {
  const old = new Blob(["old"]);
  const joined = join(day("2026-01-01", { question: "Q", photo: old }), { date: "2026-01-01", question: "", words: "more", photo: new Blob(["new"]) });
  expect(joined).toMatchObject({ question: "Q", words: "x\n\nmore" });
  expect(joined.photo).toBe(old);
});

test("a book runs nothing, whatever somebody wrote", () => {
  const html = yearPage(2026, [day("2026-12-28", { words: `"><script>alert(1)</script>` }) as never], "today");
  expect(html).not.toContain("<script");
  expect(html).toContain('href="#d2026-12-28"');
  expect(html.match(/<circle/g)).toHaveLength(365);
});

test("only photos and sounds from a book are taken back", async () => {
  expect(fromText("data:text/html;base64,AAAA")).toBeUndefined();
  expect(fromText("https://example.org/a.jpg")).toBeUndefined();
  expect(await fromText("data:audio/wav;base64,aGk=")!.text()).toBe("hi");
});

test("a recording is a plain WAV file", async () => {
  const file = new DataView(await wav(new Float32Array([0, 1, -2])).arrayBuffer());
  expect(file.byteLength).toBe(50);
  expect(file.getUint32(24, true)).toBe(16_000);
  expect([44, 46, 48].map((place) => file.getInt16(place, true))).toEqual([0, 32_767, -32_767]);
});

test("no question is there twice", () => expect(new Set(QUESTIONS).size).toBe(QUESTIONS.length));
