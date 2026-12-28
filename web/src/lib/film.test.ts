import { expect, test } from "vitest";

import { choose, example, lasts } from "./film";
import { chartPlaces, lines, look, starsOf } from "./sky";
import type { Day } from "./year";

const day = (date: string, words = "x"): Day => ({ date, question: "", words, changed: 0 });

test("a film tells the fullest days, spread over the year", () => {
  const days = Array.from({ length: 90 }, (_, at) => day(`2026-${String(1 + Math.floor(at / 28)).padStart(2, "0")}-${String(1 + (at % 28)).padStart(2, "0")}`));
  days[13] = { ...days[13]!, photo: new Blob(["p"]) };
  const told = choose(days);
  expect(told).toHaveLength(9);
  expect(told[1]).toBe(days[13]);
  expect(told.map(({ date }) => date)).toEqual(told.map(({ date }) => date).sort());
  expect(choose(days.slice(0, 3))).toHaveLength(3);
});

test("a day stays long enough to be read or heard, but not for ever", () => {
  expect(lasts("")).toBe(4);
  expect(lasts("x".repeat(1000))).toBe(8);
  expect(lasts("", 6)).toBe(7);
  expect(lasts("", 180)).toBe(12);
});

test("the example tells its own days and not the dots around them", () => {
  const { days, told } = example(2026);
  expect(told).toHaveLength(5);
  expect(told.every(({ words }) => words.length > 20)).toBe(true);
  expect(days.size).toBeGreaterThan(100);
});

test("lines fit, also in writing without spaces", () => {
  const fits = (line: string) => line.length <= 10;
  expect(lines("one two three four", fits, 5)).toEqual(["one two", "three four"]);
  expect(lines("one two three four five six", fits, 2)).toEqual(["one two", "three four…"]);
  expect(lines("今日は雨が降っていて家にいました", fits, 5).length).toBeGreaterThan(1);
});

test("every day has a star and a place in the chart", () => {
  const stars = starsOf(2028, new Map([["2028-02-29", day("2028-02-29")]]));
  const places = chartPlaces(2028, { x: 0, y: 0, width: 300, height: 400 });
  expect([stars.length, places.length]).toEqual([366, 366]);
  expect(stars.filter(({ level }) => level > 0).map(({ date }) => date)).toEqual(["2028-02-29"]);
  expect(places.every(({ x, y }) => x >= 0 && x <= 300 && y >= 0 && y <= 400)).toBe(true);
  expect(new Set(places.map(({ x, y }) => `${x.toFixed(1)},${y.toFixed(1)}`)).size).toBe(366);
});

test("the star the camera looks at is in the middle", () => {
  const star = { x: 0.4, y: 0.1, z: -0.3 };
  expect(look(star, { at: star, yaw: 1, pitch: 0.5, far: 1 }, 200, 100)).toEqual({ x: 100, y: 50, scale: 100 });
  expect(look({ x: 0, y: 0, z: -5 }, { at: { x: 0, y: 0, z: 0 }, yaw: 0, pitch: 0, far: 1 }, 200, 100).scale).toBe(0);
});
