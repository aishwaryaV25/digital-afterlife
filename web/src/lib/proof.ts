/**
 * Checks the ledger in the browser: hashes, Merkle proofs (RFC 9162) and checkpoint signatures (C2SP).
 *
 * This code arrives from the same vault it checks. It catches a vault that changes its story between visits,
 * not one that serves dishonest code. Capsules carry a separate verifier for that.
 */

import * as ed25519 from "@noble/ed25519";
import { sha256, sha512 } from "@noble/hashes/sha2.js";
import { bytesToHex, concatBytes, hexToBytes, utf8ToBytes } from "@noble/hashes/utils.js";

ed25519.hashes.sha512 = sha512;

type Bytes = Uint8Array<ArrayBuffer>;

export const SIGNATURE = 1;
export const COSIGNATURE = 4;
const HASH = /^[0-9a-f]{64}$/;

export interface Checkpoint {
  origin: string;
  size: number;
  root: string;
  body: string;
  signatures: { name: string; blob: Bytes }[];
}

export interface Key {
  name: string;
  kind: number;
  id: string;
  bytes: Bytes;
}

function fromBase64(text: string): Bytes {
  const decoded = atob(text);
  // Browsers forgive spaces and missing padding. Here every value has exactly one spelling.
  if (btoa(decoded) !== text) throw new Error("This value is not in the expected form.");
  return Uint8Array.from(decoded, (character) => character.charCodeAt(0));
}

export function parseCheckpoint(text: string): Checkpoint {
  const split = text.indexOf("\n\n");
  const [origin, digits, encoded, ...rest] = text.slice(0, split).split("\n");
  const size = /^(0|[1-9]\d{0,15})$/.test(digits ?? "") ? Number(digits) : Number.NaN;
  const root = fromBase64(encoded ?? "");
  if (split < 0 || !origin || rest.length || !Number.isSafeInteger(size) || root.length !== 32 || !text.endsWith("\n")) {
    throw new Error("This checkpoint is not in the expected form.");
  }
  const signatures = text
    .slice(split + 2, -1)
    .split("\n")
    .map((line) => {
      const [dash, name, blob, ...more] = line.split(" ");
      if (dash !== "\u2014" || !name || !blob || more.length) {
        throw new Error("This signature is not in the expected form.");
      }
      return { name, blob: fromBase64(blob) };
    });
  return {
    origin,
    size,
    root: bytesToHex(root),
    body: text.slice(0, split + 1),
    signatures,
  };
}

export function parseKey(text: string): Key {
  const [, name, id, encoded] = /^([^+]+)\+([0-9a-f]{8})\+(.+)$/.exec(text.trim()) ?? [];
  if (!name || !id || !encoded) throw new Error("This key is not in the expected form.");
  const raw = fromBase64(encoded);
  const expected = bytesToHex(sha256(concatBytes(utf8ToBytes(`${name}\n`), raw))).slice(0, 8);
  if (raw.length !== 33 || expected !== id) throw new Error(`The key for ${name} is damaged.`);
  return { name, id, kind: raw[0] ?? 0, bytes: raw.slice(1) };
}

/** True if this key signed (or, for a node, cosigned) the checkpoint. */
export function signedBy(checkpoint: Checkpoint, key: Key): boolean {
  return checkpoint.signatures.some(({ name, blob }) => {
    if (name !== key.name || bytesToHex(blob.slice(0, 4)) !== key.id) return false;
    let message = checkpoint.body;
    let signature = blob.slice(4);
    if (key.kind === COSIGNATURE) {
      if (signature.length !== 72) return false;
      const time = new DataView(signature.buffer, signature.byteOffset).getBigUint64(0);
      message = `cosignature/v1\ntime ${time}\n${message}`;
      signature = signature.slice(8);
    } else if (key.kind !== SIGNATURE) return false;
    try {
      return ed25519.verify(signature, utf8ToBytes(message), key.bytes, { zip215: false });
    } catch {
      return false;
    }
  });
}

export function leafHash(entry: string): string {
  return bytesToHex(sha256(concatBytes(Uint8Array.of(0), utf8ToBytes(entry))));
}

function nodeHash(left: string, right: string): string {
  return bytesToHex(sha256(concatBytes(Uint8Array.of(1), hexToBytes(left), hexToBytes(right))));
}

/** RFC 9162 section 2.1.3.2. */
export function verifyInclusion(leaf: string, index: number, size: number, proof: string[], root: string): boolean {
  if (!Number.isSafeInteger(index) || !Number.isSafeInteger(size) || index < 0 || index >= size) return false;
  if (![leaf, root, ...proof].every((hash) => HASH.test(hash))) return false;
  let first = index;
  let last = size - 1;
  let result = leaf;
  for (const sibling of proof) {
    if (last === 0) return false;
    if (first % 2 || first === last) {
      result = nodeHash(sibling, result);
      while (first % 2 === 0 && first !== 0) {
        first = Math.floor(first / 2);
        last = Math.floor(last / 2);
      }
    } else result = nodeHash(result, sibling);
    first = Math.floor(first / 2);
    last = Math.floor(last / 2);
  }
  return last === 0 && result === root;
}

/** RFC 9162 section 2.1.4.2: the older tree is a prefix of the newer one. */
export function verifyConsistency(
  older: { size: number; root: string },
  newer: { size: number; root: string },
  proof: string[],
): boolean {
  if (![older.size, newer.size].every((size) => Number.isSafeInteger(size) && size >= 0)) return false;
  if (older.size > newer.size || !proof.every((hash) => HASH.test(hash))) return false;
  if (older.size === newer.size) return proof.length === 0 && older.root === newer.root;
  if (older.size === 0) return proof.length === 0;
  const path = Number.isInteger(Math.log2(older.size)) ? [older.root, ...proof] : [...proof];
  let first = older.size - 1;
  let last = newer.size - 1;
  while (first % 2) {
    first = Math.floor(first / 2);
    last = Math.floor(last / 2);
  }
  const start = path.shift();
  if (start === undefined) return false;
  let before = start;
  let after = start;
  for (const item of path) {
    if (last === 0) return false;
    if (first % 2 || first === last) {
      before = nodeHash(item, before);
      after = nodeHash(item, after);
      while (first % 2 === 0 && first !== 0) {
        first = Math.floor(first / 2);
        last = Math.floor(last / 2);
      }
    } else after = nodeHash(after, item);
    first = Math.floor(first / 2);
    last = Math.floor(last / 2);
  }
  return last === 0 && before === older.root && after === newer.root;
}

/** Fingerprint a file piece by piece, so a large one never has to fit in memory. */
export async function fingerprint(file: Blob, onProgress?: (share: number) => void): Promise<string> {
  const hash = sha256.create();
  const step = 4 << 20;
  for (let offset = 0; offset < file.size; offset += step) {
    hash.update(new Uint8Array(await file.slice(offset, offset + step).arrayBuffer()));
    onProgress?.(Math.min(1, (offset + step) / file.size));
  }
  return bytesToHex(hash.digest());
}
