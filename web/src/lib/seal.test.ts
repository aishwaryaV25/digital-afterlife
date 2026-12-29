import { writeFileSync } from "node:fs";
import { afterEach, expect, test, vi } from "vitest";

import { canOpen, isSealed, seal, unlockedName, unseal } from "./seal";
import vectors from "./seal.vectors.json";
import { type Card, read } from "./slip39";

const text = (value: string) => new TextEncoder().encode(value) as Uint8Array<ArrayBuffer>;
const cards = (words: readonly string[]) => words.map((one) => read(one) as Card);

afterEach(() => vi.unstubAllGlobals());

test("a locked file opens with enough of its own cards only", async () => {
  const sealed = await seal("letter.txt", text("Dear Eve"), 5, 3);
  expect(sealed.name).toBe("letter.txt.age");
  expect(unlockedName(sealed.name)).toBe("letter.txt");
  expect(isSealed(sealed.locked)).toBe(true);
  expect(new TextDecoder().decode(sealed.locked)).not.toContain("Dear");
  expect(await unseal(sealed.locked, cards(sealed.cards.slice(1, 4)))).toEqual(text("Dear Eve"));
  expect(await unseal(sealed.locked, cards(sealed.cards.slice(0, 2)))).toBeNull();
  const other = await seal("letter.txt", text("Dear Eve"), 5, 3);
  expect(await unseal(sealed.locked, cards(other.cards))).toBeNull();
  sealed.locked[sealed.locked.length - 1]! ^= 1;
  expect(await unseal(sealed.locked, cards(sealed.cards))).toBeNull();
});

test("opens a file that other programs locked", async () => {
  const locked = Uint8Array.from(atob(vectors.locked), (character) => character.charCodeAt(0));
  expect(isSealed(locked)).toBe(true);
  expect(await unseal(locked, cards(vectors.cards))).toEqual(text(vectors.text));
});

test("a browser that is too old is not mistaken for wrong cards", async () => {
  expect(await canOpen()).toBe(true);
  vi.stubGlobal("TransformStream", undefined);
  expect(await canOpen()).toBe(false);
});

test("an ordinary file is not taken for a locked one", () => {
  expect(isSealed(text("age-encryption.org/v1\n-> X25519 abc"))).toBe(false);
  expect(isSealed(text(""))).toBe(false);
});

// For trying the way back: AFTERLIFE_SEALED=some/folder npx vitest run src/lib/seal.test.ts
// Then `shamir recover` with three of the cards gives the passphrase, and `age --decrypt letter.txt.age` asks for it.
test.runIf(process.env.AFTERLIFE_SEALED)("writes a locked file for other programs to open", async () => {
  const sealed = await seal("letter.txt", text("Dear Eve, this was opened without the website.\n"), 5, 3);
  writeFileSync(`${process.env.AFTERLIFE_SEALED}/${sealed.name}`, sealed.locked);
  writeFileSync(`${process.env.AFTERLIFE_SEALED}/cards.txt`, `${sealed.cards.join("\n")}\n`);
});
