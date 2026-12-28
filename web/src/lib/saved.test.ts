import { expect, test } from "vitest";

import { harmless, open, pack, type Piece, restore } from "./saved";

const words = new TextEncoder().encode("Grandmother's recipes\nall of them\n");

async function pieces(content = words) {
  const files = await pack("recipes.txt", "text/plain", content);
  return { files, read: (await Promise.all(files.map(open))).map((one) => ("piece" in one ? one.piece : null)) as Piece[] };
}

test("any three saved pieces bring the file back, and two do not", async () => {
  const { read } = await pieces();
  expect(await restore([read[4]!, read[0]!, read[3]!])).toEqual(words);
  expect(await restore([read[1]!, read[2]!])).toBeNull();
  expect(await restore([read[1]!, read[1]!, read[1]!])).toBeNull();
  expect(await restore([])).toBeNull();
});

test("a saved piece says in words what it is", async () => {
  const { files } = await pieces();
  expect(files[1]!.name).toBe("recipes.txt.piece-2.afterlife");
  expect(await files[1]!.text()).toMatch(/^Piece 2 of 5 of a file\. Any 3 of them bring it back\./);
});

test("a piece with one changed byte is not used", async () => {
  const { files } = await pieces();
  const bytes = new Uint8Array(await files[0]!.arrayBuffer());
  bytes[bytes.length - 1]! ^= 1;
  expect(await open(new File([bytes], "a"))).toEqual({ problem: "damaged", name: "a" });
  expect(await open(new File([bytes.slice(0, -3)], "b"))).toEqual({ problem: "damaged", name: "b" });
});

test("any other file is recognised as not a piece", async () => {
  for (const content of ["", "Hello", "Hello\nthere\nyou", "\n\n"]) {
    expect(await open(new File([content], "c"))).toEqual({ problem: "not a piece", name: "c" });
  }
});

test("a piece that lies about the whole file does not pass", async () => {
  const { read } = await pieces();
  expect(await restore(read.map((piece) => ({ ...piece, file: "0".repeat(64) })))).toBeNull();
});

test("only what cannot run anything is shown", () => {
  expect(harmless("image/png")).toBe("image/png");
  expect(harmless("text/html")).toBe("application/octet-stream");
  expect(harmless("image/svg+xml")).toBe("application/octet-stream");
});
