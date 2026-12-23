import { expect, test } from "vitest";

import { cut, join, PIECES } from "./pieces";

const file = (size: number) => Uint8Array.from({ length: size }, (_, index) => (index * 197 + (index >> 3) * 31) & 255);

test("any three of the five pieces give back the same file, and two do not", () => {
  for (const size of [1, 2, 3, 4, 1000, 1001]) {
    const original = file(size);
    const pieces = cut(original);
    for (let kept = 0; kept < 1 << PIECES; kept++) {
      const left = pieces.map((piece, index) => (kept & (1 << index) ? piece : null));
      const count = left.filter(Boolean).length;
      expect(join(left, size)).toEqual(count >= 3 ? original : null);
    }
  }
});

test("a piece is a third of the file", () => {
  expect(cut(file(3000)).map((piece) => piece.length)).toEqual([1000, 1000, 1000, 1000, 1000]);
});
