import { bytesToHex, hexToBytes } from "@noble/hashes/utils.js";
import { expect, test } from "vitest";

import { type Card, combine, read, split } from "./slip39";
import vectors from "./slip39.vectors.json";
import { WORDS } from "./words";

const card = (text: string): Card => {
  const result = read(text);
  if ("problem" in result) throw new Error(result.problem);
  return result;
};
const opened = (words: readonly string[]) => {
  const secret = combine(words.map(card));
  return secret && bytesToHex(secret);
};

/** Every way to choose this many of them. */
function* some<T>(items: readonly T[], count: number): Generator<T[]> {
  if (count === 0) yield [];
  else for (const [index, item] of items.entries()) for (const rest of some(items.slice(index + 1), count - 1)) yield [item, ...rest];
}

test("opens what the reference program of the standard made, with any cards that are enough", { timeout: 30_000 }, () => {
  for (const { secret, needed, cards } of vectors.sets) {
    const choices = [...some(cards, needed)];
    for (const chosen of [choices[0]!, choices[choices.length >> 1]!, choices.at(-1)!.toReversed()]) {
      expect(opened(chosen)).toBe(secret);
    }
    if (needed > 1) expect(opened(cards.slice(0, needed - 1))).toBeNull();
  }
});

test("any three of five give the secret back, and no two do", { timeout: 30_000 }, () => {
  const secret = "00ff" + "5a".repeat(14);
  const cards = split(hexToBytes(secret), 5, 3);
  expect(new Set(cards).size).toBe(5);
  for (const chosen of some(cards, 3)) expect(opened(chosen)).toBe(secret);
  for (const chosen of some(cards, 2)) expect(opened(chosen)).toBeNull();
  expect(opened([cards[0]!, cards[0]!, cards[1]!])).toBeNull();
  expect(opened(cards)).toBe(secret);
});

test("cards of two files are not mixed up", () => {
  const [one, other] = [split(new Uint8Array(16), 3, 2), split(new Uint8Array(16), 3, 2)];
  expect(opened([one[0]!, other[1]!])).toBeNull();
});

test("a card can be typed as people type, with numbers, capitals or the first four letters only", () => {
  const [words] = split(new Uint8Array(16).fill(7), 3, 2) as [string];
  const list = words.split(" ");
  expect(read(list.map((word, index) => `${index + 1}. ${word.toUpperCase()}`).join("\n"))).toEqual(card(words));
  expect(read(list.map((word) => word.slice(0, 4)).join(", "))).toEqual(card(words));
});

test("says what is wrong with a card, and finds any wrong or swapped word", () => {
  const [words] = vectors.sets[2]!.cards as [string];
  const list = words.split(" ");
  expect(read(words.replace(list[4]!, "banana"))).toEqual({ problem: "words", unknown: ["banana"] });
  expect(read(list.slice(1).join(" "))).toEqual({ problem: "length", found: 19 });
  expect(read("")).toEqual({ problem: "length", found: 0 });
  expect(read(vectors.of_33_words)).toMatchObject({ problem: "length" });
  expect(read(vectors.from_two_groups)).toEqual({ problem: "groups" });
  for (let place = 0; place < list.length; place++) {
    const wrong = [...list];
    wrong[place] = WORDS[(WORDS.indexOf(wrong[place]!) + 1 + place * 31) % 1024]!;
    expect(read(wrong.join(" "))).toEqual({ problem: "typo" });
    const swapped = [...list];
    [swapped[place], swapped[(place + 1) % 20]] = [swapped[(place + 1) % 20]!, swapped[place]!];
    if (swapped.join() !== list.join()) expect(read(swapped.join(" "))).toEqual({ problem: "typo" });
  }
});

test("refuses numbers that make no sense", () => {
  for (const [cards, needed] of [
    [3, 1],
    [2, 3],
    [17, 2],
  ] as const) {
    expect(() => split(new Uint8Array(16), cards, needed)).toThrow(RangeError);
  }
  expect(() => split(new Uint8Array(15), 3, 2)).toThrow(RangeError);
});
