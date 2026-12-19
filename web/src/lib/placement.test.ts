import { expect, test } from "vitest";

import { type Placed, readable, weakest } from "./placement";

const asset = (title: string, k: number, nodes: string[], damaged: string[] = []): Placed => ({
  id: title,
  title,
  versions: [{ number: 1, k, pieces: nodes.map((node) => ({ node, intact: !damaged.includes(node) })) }],
});
const lost = (...nodes: string[]) => new Set(nodes);

test("copies are readable while one is left", () => {
  const copies = asset("copies", 1, ["a", "b", "c"]);
  expect(readable(copies, lost("a", "b"))).toBe(true);
  expect(readable(copies, lost("a", "b", "c"))).toBe(false);
});

test("coded pieces are readable while enough are left, and damaged ones do not count", () => {
  expect(readable(asset("coded", 3, ["a", "b", "c", "d", "e"]), lost("a", "b"))).toBe(true);
  expect(readable(asset("coded", 3, ["a", "b", "c", "d", "e"]), lost("a", "b", "c"))).toBe(false);
  expect(readable(asset("coded", 3, ["a", "b", "c", "d", "e"], ["e"]), lost("a", "b"))).toBe(false);
});

test("an older version that is lost makes the asset unreadable", () => {
  const two = asset("two", 1, ["a", "b"]);
  two.versions.push({ number: 0, k: 1, pieces: [{ node: "c", intact: true }] });
  expect(readable(two, lost("a"))).toBe(true);
  expect(readable(two, lost("c"))).toBe(false);
  expect(weakest([two], lost())).toEqual({ asset: two, nodes: ["c"] });
});

test("finds the smallest loss that would matter, and agrees with trying every combination", () => {
  const nodes = ["a", "b", "c", "d", "e"];
  const assets = [
    asset("five copies", 1, nodes),
    asset("three copies", 1, ["a", "c", "e"]),
    asset("coded", 3, nodes, ["b"]),
    asset("two pieces in one place", 2, ["a", "a", "d", "e"]),
  ];
  for (let already = 0; already < 32; already++) {
    const gone = lost(...nodes.filter((_, index) => already & (1 << index)));
    const standing = assets.filter((item) => readable(item, gone));
    let smallest = Number.POSITIVE_INFINITY;
    for (let more = 1; more < 32; more++) {
      const extra = nodes.filter((node, index) => more & (1 << index) && !gone.has(node));
      const after = new Set([...gone, ...extra]);
      if (standing.some((item) => !readable(item, after))) smallest = Math.min(smallest, extra.length);
    }
    const found = weakest(assets, gone);
    expect(found?.nodes.length ?? Number.POSITIVE_INFINITY).toBe(smallest);
    if (found) expect(readable(found.asset, new Set([...gone, ...found.nodes]))).toBe(false);
  }
});

test("there is no weakest file when there are none", () => {
  expect(weakest([], lost())).toBeNull();
});
