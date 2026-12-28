import { expect, test } from "vitest";

import { compare, doubles, isOld, readFolder, readList, writeList } from "./folder";

const file = (path: string, words: string) =>
  Object.defineProperty(new File([words], path.split("/").at(-1)!), "webkitRelativePath", { value: path });
const ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";

test("a folder becomes a list that sha256sum understands, and the list can be read again", async () => {
  const folder = await readFolder([file("My photos/b.txt", "abc"), file("My photos/sub/a\\b\nc.txt", ""), file("My photos/.DS_Store", "x")]);
  expect(folder).toMatchObject({ name: "My photos", size: 3, empty: ["sub/a\\b\nc.txt"], unread: [] });
  const text = writeList(folder.entries);
  expect(text.split("\n")[0]).toBe(`${ABC}  b.txt`);
  expect(text.split("\n")[1]).toMatch(/^\\[0-9a-f]{64} {2}sub\/a\\\\b\\nc\.txt$/);
  expect(readList(text)).toEqual(folder.entries);
  expect(readList(`\uFEFF${ABC} *b.txt\r\n`)).toEqual([{ path: "b.txt", sha256: ABC }]);
});

test("something that is not such a list is refused, also when only one line is wrong", () => {
  for (const text of ["", "hello", `${ABC}  b.txt\nhello`, ABC]) expect(readList(text)).toBeNull();
});

test("a file that cannot be read is said to be so, and not to be missing", async () => {
  const broken = Object.assign(file("x/bad.jpg", "a"), { arrayBuffer: () => Promise.reject(new Error("no")) });
  const folder = await readFolder([broken, file("x/good.jpg", "b")]);
  expect(folder.unread).toEqual(["bad.jpg"]);
  const before = [{ path: "bad.jpg", sha256: "1" }, { path: "gone.jpg", sha256: "2" }];
  expect(compare(before, folder.entries, folder.unread).missing).toEqual(["gone.jpg"]);
});

test("a comparison tells changed, missing, moved and new files apart", () => {
  const before = [["same", "1"], ["edited", "2"], ["gone", "3"], ["old name", "4"], ["twice", "5"], ["twice too", "5"]];
  const now = [["same", "1"], ["edited", "9"], ["new name", "4"], ["fresh", "8"], ["one of two", "5"]];
  const entries = (list: string[][]) => list.map(([path, sha256]) => ({ path: path!, sha256: sha256! }));
  expect(compare(entries(before), entries(now))).toEqual({
    same: 1,
    changed: ["edited"],
    missing: ["gone", "twice too"],
    moved: [{ from: "old name", to: "new name" }, { from: "twice", to: "one of two" }],
    added: ["fresh"],
  });
});

test("doubles are found by what is in them, and empty files are not doubles", async () => {
  const folder = await readFolder([file("x/a", "same"), file("x/b", "same"), file("x/c", ""), file("x/d", ""), file("x/e", "other")]);
  expect(doubles(folder)).toEqual([["a", "b"]]);
  expect(isOld("letters/1994.WPD")).toBe(true);
  expect(isOld("letters/2024.pdf")).toBe(false);
});
