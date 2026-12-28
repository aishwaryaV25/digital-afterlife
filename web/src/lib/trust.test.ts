import * as ed25519 from "@noble/ed25519";
import { sha256 } from "@noble/hashes/sha2.js";
import { concatBytes, hexToBytes, utf8ToBytes } from "@noble/hashes/utils.js";
import { beforeEach, expect, test } from "vitest";

import vectors from "./proof.vectors.json";
import { forget, judge, recall } from "./trust";

const trust = {
  checkpoint: vectors.checkpoint,
  quorum: 1,
  vault_key: vectors.vault_key,
  node_keys: [vectors.node_key],
};
const proofFrom = (since: number) => async () => ({
  proof: (vectors.consistency as [number, number, string[]][]).find(([old, now]) => old === since && now === 21)![2],
  checkpoint: vectors.checkpoint,
});
const never = () => Promise.reject(new Error("no proof should be needed"));

const base64 = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes));

/** A signer of either kind, made from a small number. */
function signer(name: string, number: number, kind: number) {
  const secret = sha256(Uint8Array.of(number));
  const raw = concatBytes(Uint8Array.of(kind), ed25519.getPublicKey(secret));
  const id = sha256(concatBytes(utf8ToBytes(`${name}\n`), raw)).slice(0, 4);
  const key = `${name}+${Array.from(id, (byte) => byte.toString(16).padStart(2, "0")).join("")}+${base64(raw)}`;
  const sign = (body: string) => {
    const time = new Uint8Array(kind === 4 ? 8 : 0);
    const message = kind === 4 ? `cosignature/v1\ntime 0\n${body}` : body;
    return `\u2014 ${name} ${base64(concatBytes(id, time, ed25519.sign(utf8ToBytes(message), secret)))}\n`;
  };
  return { key, sign };
}

/** A vault whose newest history is signed by some of its nodes. */
function vaultWith(nodes: ReturnType<typeof signer>[], signing = nodes, origin = "vault.test/ledger") {
  const vault = signer("vault.test", 99, 1);
  const body = `${origin}\n21\n${base64(hexToBytes(vectors.roots[21]!))}\n`;
  const checkpoint = `${body}\n${[vault, ...signing].map((one) => one.sign(body)).join("")}`;
  return { checkpoint, quorum: 1, vault_key: vault.key, node_keys: nodes.map((node) => node.key) };
}

const node = (number: number, name = `node-${number}`, kind = 4) => signer(name, number, kind);

function saw(size: number, changes: object = {}): void {
  const memory = { vaultKey: trust.vault_key, nodeKeys: trust.node_keys, size, root: vectors.roots[size], ...changes };
  localStorage.setItem("afterlife.trust", JSON.stringify(memory));
}

beforeEach(() => {
  const kept = new Map<string, string>();
  globalThis.localStorage = {
    getItem: (key: string) => kept.get(key) ?? null,
    setItem: (key: string, value: string) => void kept.set(key, value),
    removeItem: (key: string) => void kept.delete(key),
  } as Storage;
});

test("remembers what it saw, and recognises it again", async () => {
  expect(await judge(trust, never)).toMatchObject({ verdict: "first", signers: ["node-1"] });
  expect(recall()).toMatchObject({ size: 21, root: vectors.roots[21] });
  expect(await judge(trust, never)).toMatchObject({ verdict: "same" });
});

test("accepts a history that only grew", async () => {
  saw(8);
  expect(await judge(trust, proofFrom(8))).toMatchObject({ verdict: "grown", seen: 8 });
  expect(recall()?.size).toBe(21);
});

test("notices a changed past, and does not forget what it knew", async () => {
  const root = vectors.roots[7];
  saw(8, { root });
  expect(await judge(trust, proofFrom(8))).toMatchObject({ verdict: "bad", reason: expect.stringContaining("changed") });
  expect(recall()).toMatchObject({ size: 8, root });
  saw(21, { root });
  expect((await judge(trust, never)).verdict).toBe("bad");
});

test("notices a history that got shorter or vanished", async () => {
  saw(21, { size: 22 });
  expect((await judge(trust, never)).verdict).toBe("bad");
  expect((await judge({ ...trust, checkpoint: null }, never)).verdict).toBe("bad");
  forget();
  expect((await judge({ ...trust, checkpoint: null }, never)).verdict).toBe("none");
});

test("notices a replaced key, for the vault or for a node", async () => {
  saw(21, { vaultKey: vectors.other_key });
  expect(await judge(trust, never)).toMatchObject({ reason: expect.stringContaining("vault now signs") });
  saw(21, { nodeKeys: [vectors.other_key] });
  expect(await judge(trust, never)).toMatchObject({ reason: expect.stringContaining("node-1 now signs") });
});

test("a vault cannot lower the number of signatures it needs", async () => {
  const nodes = [1, 2, 3, 4, 5].map((number) => node(number));
  expect((await judge(vaultWith(nodes, nodes.slice(0, 3)), never)).verdict).toBe("first");
  forget();
  expect(await judge(vaultWith(nodes, nodes.slice(0, 2)), never)).toMatchObject({
    reason: expect.stringContaining("Only 2 computers signed this history, and 3"),
  });
});

test("a vault cannot replace its witnesses with new ones of its own", async () => {
  const nodes = [1, 2, 3].map((number) => node(number));
  const invented = [11, 12, 13, 14, 15].map((number) => node(number));
  await judge(vaultWith(nodes), never);
  expect(await judge(vaultWith([...nodes, ...invented], [nodes[0]!, ...invented]), never)).toMatchObject({
    verdict: "bad",
    reason: expect.stringContaining("Most of the computers"),
  });
  expect(recall()?.nodeKeys).toHaveLength(3);
});

test("nodes can be added and retired while most of the known ones agree", async () => {
  const nodes = [1, 2, 3, 4, 5, 6].map((number) => node(number));
  await judge(vaultWith(nodes.slice(0, 3)), never);
  expect((await judge(vaultWith(nodes.slice(0, 4)), never)).verdict).toBe("same");
  expect((await judge(vaultWith(nodes.slice(1, 4)), never)).verdict).toBe("same");
  expect(recall()?.nodeKeys).toEqual(nodes.slice(1, 4).map((one) => one.key));
});

test("counts each witness once, and only witnesses", async () => {
  const twice = vaultWith([node(1), node(1, "node-2"), node(3)], [node(1), node(1, "node-2")]);
  expect(await judge(twice, never)).toMatchObject({ reason: expect.stringContaining("Only 1") });
  const wrongKind = [node(1, "node-1", 1), node(2, "node-2", 1)];
  expect(await judge(vaultWith(wrongKind), never)).toMatchObject({ reason: expect.stringContaining("Only 0") });
});

test("accepts only the ledger of this vault", async () => {
  const other = vaultWith([node(1)], [node(1)], "another.test/ledger");
  expect(await judge(other, never)).toMatchObject({ reason: expect.stringContaining("not valid") });
});

test("needs enough nodes to have signed", async () => {
  expect(await judge({ ...trust, quorum: 2 }, never)).toMatchObject({ reason: expect.stringContaining("Only 1") });
  expect(recall()).toBeNull();
});
