/**
 * Opens a recovery kit in this browser, to find out whether a key on paper works before it is needed. The same checks as
 * in server/src/afterlife/vault/kit.py, with another implementation of age.
 */

import { hmac } from "@noble/hashes/hmac.js";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex, utf8ToBytes } from "@noble/hashes/utils.js";
import { Decrypter, identityToRecipient } from "age-encryption";

const FORMAT = "digital-afterlife-recovery-kit/1";

export interface Opened {
  vault: string;
  people: number;
  made_at: string;
}

/** People type it from paper, with any spacing and case. */
const cleaned = (typed: string) => typed.replace(/\s/g, "").toUpperCase();

/** The public half, which is how a vault knows a key that it has never seen. */
export async function recipientOf(typed: string): Promise<string> {
  try {
    return await identityToRecipient(cleaned(typed));
  } catch {
    throw new Error("This is not a complete recovery key. It starts with AGE-SECRET-KEY-1. Check each group of letters.");
  }
}

/** The caller has made sure with recipientOf that this is a key. */
export async function openKit(sealed: Uint8Array, typed: string): Promise<Opened> {
  const secret = cleaned(typed);
  const age = new Decrypter();
  age.addIdentity(secret);
  let text: string;
  try {
    text = await age.decrypt(sealed, "text");
  } catch {
    throw new Error("This key does not open the newest recovery kit. It may belong to a key that was replaced.");
  }
  const end = text.trimEnd().lastIndexOf("\n") + 1;
  const codeKey = hmac(sha256, utf8ToBytes(secret), utf8ToBytes(FORMAT));
  const body = JSON.parse(text.slice(0, end)) as { format: string; vault: string; made_at: string; people: unknown[] };
  if (bytesToHex(hmac(sha256, codeKey, utf8ToBytes(text.slice(0, end)))) !== text.slice(end).trim() || body.format !== FORMAT) {
    throw new Error("The key opens this kit, but the vault that made the key did not make the kit. Do not rely on it.");
  }
  return { vault: body.vault, people: body.people.length, made_at: body.made_at };
}
