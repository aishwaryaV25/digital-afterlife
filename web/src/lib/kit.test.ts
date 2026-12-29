import { expect, test } from "vitest";

import { openKit, recipientOf } from "./kit";
import vectors from "./kit.vectors.json";
import older from "./kit.x25519.vectors.json";

const bytes = (text: string) => Uint8Array.from(atob(text), (character) => character.charCodeAt(0));

test.each([
  ["of today", vectors],
  ["from before quantum computers were thought of", older],
])("opens a kit %s that the vault made, with a key typed from paper", async (_, vectors) => {
  const typed = vectors.secret.toLowerCase().replace(/(.{6})/g, "$1 ");
  expect(await recipientOf(typed)).toBe(vectors.recipient);
  expect(await openKit(bytes(vectors.kit), typed)).toEqual({
    vault: "vault.example.org",
    people: 3,
    made_at: "2026-12-18T12:00:00.000Z",
  });
});

test("says what is wrong with a key or a kit", async () => {
  for (const wrong of ["", "AGE-SECRET-KEY-1", "AGE-SECRET-KEY-PQ-1", vectors.secret.slice(0, -1), `${vectors.secret.slice(0, -2)}QQ`]) {
    await expect(recipientOf(wrong)).rejects.toThrow("not a complete recovery key");
  }
  await expect(openKit(bytes(vectors.kit), vectors.other_secret)).rejects.toThrow("does not open the newest");
  await expect(openKit(bytes(vectors.forged), vectors.secret)).rejects.toThrow("did not make the kit");
  await expect(openKit(bytes(vectors.other_format), vectors.secret)).rejects.toThrow("did not make the kit");
  const spoilt = bytes(vectors.kit);
  spoilt[spoilt.length - 1]! ^= 1;
  await expect(openKit(spoilt, vectors.secret)).rejects.toThrow("does not open");
});
