/**
 * Locks a file so that only several people together can open it. The key is made here, split into cards, and never kept.
 *
 * The locked file is an ordinary age file (age-encryption.org) with a passphrase, and the passphrase is the secret on the
 * cards in hexadecimal. So `shamir recover` and `age --decrypt` open it too, without this project.
 */

import { bytesToHex } from "@noble/hashes/utils.js";
import { Decrypter, Encrypter } from "age-encryption";

import { type Card, combine, read, split } from "./slip39";

export const MOST = 50 << 20;
const HEADER = "age-encryption.org/v1\n-> scrypt ";
/**
 * How long each guess of the passphrase takes, as a power of two. This slows down guessing words that people choose.
 * Nobody can guess 128 random bits at any speed, so old phones need not suffer.
 */
const WORK = 12;

export interface Sealed {
  name: string;
  locked: Uint8Array<ArrayBuffer>;
  /** The words on each card. */
  cards: string[];
  needed: number;
}

/** Whether this is a file that cards could open. */
export const isSealed = (content: Uint8Array) => new TextDecoder().decode(content.subarray(0, HEADER.length)) === HEADER;

export const unlockedName = (name: string) => name.replace(/\.age$/i, "") || "file";

export async function seal(name: string, content: Uint8Array<ArrayBuffer>, cards: number, needed: number): Promise<Sealed> {
  const secret = crypto.getRandomValues(new Uint8Array(16));
  const age = new Encrypter();
  age.setPassphrase(bytesToHex(secret));
  age.setScryptWorkFactor(WORK);
  const locked = (await age.encrypt(content)) as Uint8Array<ArrayBuffer>;
  const words = split(secret, cards, needed);
  // A mistake here would only be noticed when nobody can help any more. So the cards have to prove themselves first.
  for (const some of [words.slice(0, needed), words.slice(-needed)]) {
    const opened = await unseal(locked, some.map(read).filter((card) => "set" in card));
    if (opened?.length !== content.length || opened.some((byte, index) => byte !== content[index])) {
      throw new Error("The cards did not open the file again, so they were thrown away. Try once more.");
    }
  }
  return { name: `${name}.age`, locked, cards: words, needed };
}

/** What is inside, or null if these are not the cards of this file, or if it is damaged. */
export async function unseal(locked: Uint8Array, cards: readonly Card[]): Promise<Uint8Array<ArrayBuffer> | null> {
  const secret = combine(cards);
  if (!secret) return null;
  const age = new Decrypter();
  age.addPassphrase(bytesToHex(secret));
  try {
    return (await age.decrypt(locked)) as Uint8Array<ArrayBuffer>;
  } catch {
    return null;
  }
}
