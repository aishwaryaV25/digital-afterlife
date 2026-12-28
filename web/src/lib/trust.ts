/**
 * What this browser remembers about a vault, so that the vault cannot quietly tell it a different story later.
 */

import type { Trust } from "../api";
import { COSIGNATURE, type Checkpoint, parseCheckpoint, parseKey, SIGNATURE, signedBy, verifyConsistency } from "./proof";

const PLACE = "afterlife.trust";

interface Memory {
  vaultKey: string;
  nodeKeys: string[];
  size: number;
  root: string;
}

export type Judgement =
  | { verdict: "none" }
  | { verdict: "first" | "same" | "grown"; checkpoint: Checkpoint; signers: string[]; seen: number }
  | { verdict: "bad"; reason: string; canForget: boolean };

export function recall(): Memory | null {
  try {
    const found = JSON.parse(localStorage.getItem(PLACE) ?? "null") as Partial<Memory> | null;
    const { vaultKey, nodeKeys, size, root } = found ?? {};
    if (typeof vaultKey !== "string" || !Array.isArray(nodeKeys)) return null;
    return typeof size === "number" && typeof root === "string" ? { vaultKey, nodeKeys, size, root } : null;
  } catch {
    return null;
  }
}

function remember(memory: Memory): void {
  try {
    localStorage.setItem(PLACE, JSON.stringify(memory));
  } catch {
    // Storage is blocked. Each visit is then a first visit, and the page says so.
  }
}

export function forget(): void {
  try {
    localStorage.removeItem(PLACE);
  } catch {
    // Nothing was stored.
  }
}

/** The names of the nodes among these that cosigned the checkpoint. One key under two names counts once. */
function cosigners(checkpoint: Checkpoint, keys: string[]): string[] {
  const signed = new Map<string, string>();
  for (const key of keys.map(parseKey)) {
    if (key.kind === COSIGNATURE && signedBy(checkpoint, key)) signed.set(String(key.bytes), key.name);
  }
  return [...signed.values()];
}

const most = (keys: string[]) => Math.floor(keys.length / 2) + 1;

/**
 * Check the newest checkpoint against the keys and the history seen before.
 *
 * Nodes come and go, so the list of them may change between visits. The vault cannot use that to bring in witnesses
 * of its own making: most of the nodes known from the last visit must have signed too.
 *
 * @param prove fetches evidence that the remembered history is the beginning of the one shown now
 */
export async function judge(
  trust: Trust,
  prove: (since: number) => Promise<{ proof: string[]; checkpoint: string }>,
): Promise<Judgement> {
  const bad = (reason: string, canForget = false): Judgement => ({ verdict: "bad", reason, canForget });
  const known = recall();
  if (known && known.vaultKey !== trust.vault_key) {
    return bad("The vault now signs with a different key than on your last visit.", true);
  }
  const vault = parseKey(trust.vault_key);
  const names = [...new Set([...(known?.nodeKeys ?? []), ...trust.node_keys])].map((key) => parseKey(key).name);
  const twice = names.find((name, index) => names.indexOf(name) !== index);
  if (twice) return bad(`${twice} now signs with a different key than on your last visit.`, true);
  if (!trust.checkpoint) {
    return known ? bad("The vault no longer shows any signed history, though it did before.", true) : { verdict: "none" };
  }

  let checkpoint = parseCheckpoint(trust.checkpoint);
  let proof: string[] = [];
  if (known && known.size !== checkpoint.size) {
    if (known.size > checkpoint.size) {
      return bad(`The history had ${known.size} entries when you last looked, and now has ${checkpoint.size}.`, true);
    }
    // The history may have grown since the checkpoint was fetched. The proof comes with the one it fits.
    const answer = await prove(known.size);
    checkpoint = parseCheckpoint(answer.checkpoint);
    proof = answer.proof;
  }
  if (vault.kind !== SIGNATURE || checkpoint.origin !== `${vault.name}/ledger` || !signedBy(checkpoint, vault)) {
    return bad("The vault's signature on this history is not valid.");
  }
  const signers = cosigners(checkpoint, trust.node_keys);
  const needed = Math.max(trust.quorum, most(trust.node_keys));
  if (signers.length < needed) {
    return bad(`Only ${signers.length} computers signed this history, and ${needed} are needed.`);
  }
  if (known && cosigners(checkpoint, known.nodeKeys).length < most(known.nodeKeys)) {
    return bad("Most of the computers that signed on your last visit have not signed this history.", true);
  }
  if (known && !verifyConsistency(known, checkpoint, proof)) {
    return bad("The history you saw before has been changed. It is not the beginning of the one shown now.", true);
  }
  remember({ vaultKey: trust.vault_key, nodeKeys: trust.node_keys, size: checkpoint.size, root: checkpoint.root });
  const verdict = !known ? "first" : known.size === checkpoint.size ? "same" : "grown";
  return { verdict, checkpoint, signers, seen: known?.size ?? 0 };
}
