import { expect, test } from "vitest";

import { frontOf, loudness, trend } from "./cover";
import { computer, computers } from "./format";

function wav(samples: number[]): Uint8Array {
  const file = new Uint8Array(44 + samples.length * 2);
  const view = new DataView(file.buffer);
  const write = (at: number, text: string) => file.set(new TextEncoder().encode(text), at);
  write(0, "RIFF");
  write(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(34, 16, true);
  write(36, "data");
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((sample, index) => view.setInt16(44 + index * 2, sample, true));
  return file;
}

test("a sound shows how loud it is", () => {
  expect(loudness(wav([0, 100, -200, 0, 50, 0]), 3)).toEqual([0.5, 1, 0.25]);
});

test("silence, a short file and something else have no waveform", () => {
  expect(loudness(wav([0, 0, 0, 0]), 2)).toBeNull();
  expect(loudness(wav([5]), 2)).toBeNull();
  expect(loudness(new TextEncoder().encode("not a sound ".repeat(9)), 2)).toBeNull();
  expect(loudness(wav([1, 2, 3, 4]).subarray(0, 40), 2)).toBeNull();
});

test("a table shows its last column of numbers", () => {
  expect(trend("day,height,note\n1,2,a\n2,4,b\n3,3,c\n", 9)).toEqual([0, 1, 0.5]);
  expect(trend("name,colour\na,red\nb,blue\nc,green\n", 9)).toBeNull();
});

test("large files are not fetched for their cover", () => {
  expect(frontOf("PNG picture", 1000)).toBe("picture");
  expect(frontOf("PNG picture", 9_000_000)).toBe("stripes");
  expect(frontOf("Zip archive", 1000)).toBe("stripes");
});

test("numbered nodes are called computers, and others keep their name", () => {
  expect(computer("node-3")).toBe("computer 3");
  expect(computer("frankfurt")).toBe("frankfurt");
  expect(computers(["node-1", "node-3", "node-5"])).toBe("computers 1, 3 and 5");
  expect(computers(["node-2"])).toBe("computer 2");
  expect(computers(["node-1", "frankfurt"])).toBe("computer 1 and frankfurt");
});
