import { expect, test } from "vitest";

import { fingerprint, leafHash, parseCheckpoint, parseKey, signedBy, verifyConsistency, verifyInclusion } from "./proof";
import vectors from "./proof.vectors.json";

const entries = vectors.entries;
const roots = vectors.roots;
const flip = (hex: string) => (hex.startsWith("0") ? "1" : "0") + hex.slice(1);

test("accepts every inclusion proof the vault makes, and nothing near it", () => {
  for (const [size, index, proof] of vectors.inclusion as [number, number, string[]][]) {
    const leaf = leafHash(entries[index]!);
    const root = roots[size]!;
    expect(verifyInclusion(leaf, index, size, proof, root)).toBe(true);
    expect(verifyInclusion(flip(leaf), index, size, proof, root)).toBe(false);
    expect(verifyInclusion(leaf, index, size, proof, flip(root))).toBe(false);
    expect(verifyInclusion(leaf, index, size, [...proof, root], root)).toBe(false);
    expect(verifyInclusion(leaf, size, size, proof, root)).toBe(false);
    if (proof.length) expect(verifyInclusion(leaf, index, size, proof.slice(1), root)).toBe(false);
  }
});

test("accepts every consistency proof the vault makes, and no rewritten history", () => {
  for (const [old, now, proof] of vectors.consistency as [number, number, string[]][]) {
    const older = { size: old, root: roots[old]! };
    const newer = { size: now, root: roots[now]! };
    expect(verifyConsistency(older, newer, proof)).toBe(true);
    expect(verifyConsistency(older, { ...newer, root: flip(newer.root) }, proof)).toBe(old === 0 && now > 0);
    if (old) expect(verifyConsistency({ ...older, root: flip(older.root) }, newer, proof)).toBe(false);
    if (old < now) expect(verifyConsistency(newer, older, proof)).toBe(false);
  }
});

test("checks the vault's signature and a node's cosignature", () => {
  const checkpoint = parseCheckpoint(vectors.checkpoint);
  expect(checkpoint.size).toBe(entries.length);
  expect(checkpoint.root).toBe(roots.at(-1));
  const vault = parseKey(vectors.vault_key);
  const node = parseKey(vectors.node_key);
  expect(signedBy(checkpoint, vault)).toBe(true);
  expect(signedBy(checkpoint, node)).toBe(true);
  expect(signedBy(checkpoint, parseKey(vectors.other_key))).toBe(false);

  const altered = parseCheckpoint(vectors.checkpoint.replace("\n21\n", "\n22\n"));
  expect(signedBy(altered, vault)).toBe(false);
  expect(signedBy(altered, node)).toBe(false);
});

test("refuses malformed keys and checkpoints", () => {
  expect(() => parseKey("vault.test")).toThrow();
  expect(() => parseKey(vectors.vault_key.replace("vault.test", "vault.tesT"))).toThrow(/damaged/);
  const good = vectors.checkpoint;
  const bad = [
    "",
    "a\n1\n\n",
    "a\n01\nAAAA\n\n",
    good.replace("\u2014", "-"),
    good.replace(/\n$/, " and more\n"),
    good.replace(/\n$/, ""),
    `${good}\n`,
    good.replace("\n21\n", "\n9999999999999999\n"),
    good.replace(/\n21\n\S+/, "\n21\nAAAA"),
    good.replace("=\n", "\n"),
  ];
  for (const text of bad) {
    expect(text).not.toBe(good);
    expect(() => parseCheckpoint(text)).toThrow();
  }
});

test("refuses proofs made of anything but whole numbers and hashes", () => {
  const [size, index, proof] = (vectors.inclusion as [number, number, string[]][]).find(([, , path]) => path.length > 1)!;
  const leaf = leafHash(entries[index]!);
  expect(verifyInclusion(leaf, index, size, proof, roots[size]!)).toBe(true);
  expect(verifyInclusion(leaf, index + 0.5, size, proof, roots[size]!)).toBe(false);
  expect(verifyInclusion(leaf, index, size, [`${proof[0]!}00`, ...proof.slice(1)], roots[size]!)).toBe(false);
  expect(verifyInclusion(leaf, index, size, [proof[0]!.toUpperCase(), ...proof.slice(1)], roots[size]!)).toBe(false);
});

test("fingerprints a file in pieces", async () => {
  expect(await fingerprint(new Blob(["abc"]))).toBe(
    "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
  );
});
