/**
 * Splits a secret into cards of 20 words, so that any few of them give it back and fewer say nothing about it. This is
 * SLIP-39, a published standard (github.com/satoshilabs/slips/blob/master/slip-0039.md), with one group of people. So
 * the cards also work in other programs, long after this one. slip39.test.ts compares it with the reference program.
 */

import { hmac } from "@noble/hashes/hmac.js";
import { pbkdf2 } from "@noble/hashes/pbkdf2.js";
import { sha256 } from "@noble/hashes/sha2.js";
import { concatBytes, utf8ToBytes } from "@noble/hashes/utils.js";

import { WORDS } from "./words";

export const MOST_CARDS = 16;
const SECRET = 16;
const LENGTH = 20;
/** Places on the curve that no card has: the secret itself, and a check that the right one came out. */
const AT_SECRET = 255;
const AT_DIGEST = 254;
const DIGEST = 4;
/** 10,000 rounds, times two to the power of this. The secret is random, so more would protect nothing. */
const EXPONENT = 1;

type Bytes = Uint8Array;

export interface Card {
  /** The same on all cards that belong together. */
  set: string;
  /** From 0. */
  index: number;
  needed: number;
  value: Bytes;
  identifier: number;
  extendable: boolean;
  exponent: number;
}

export type Problem =
  | { problem: "words"; unknown: string[] }
  | { problem: "length"; found: number }
  | { problem: "typo" }
  | { problem: "groups" };

// --- arithmetic with bytes, as in AES ---

const EXP = new Uint8Array(255);
const LOG = new Uint8Array(256);
for (let power = 0, value = 1; power < 255; power++) {
  EXP[power] = value;
  LOG[value] = power;
  value ^= (value << 1) ^ (value & 0x80 ? 0x11b : 0);
}

/** The curve through these points, at another place. */
function curveAt(place: number, points: readonly (readonly [number, Bytes])[]): Bytes {
  const known = points.find(([x]) => x === place);
  if (known) return known[1];
  const result = new Uint8Array(points[0]![1].length);
  for (const [x, value] of points) {
    let weight = 0;
    for (const [other] of points) {
      if (other !== x) weight += LOG[other ^ place]! - LOG[other ^ x]!;
    }
    weight = ((weight % 255) + 255) % 255;
    value.forEach((byte, index) => {
      if (byte) result[index]! ^= EXP[(LOG[byte]! + weight) % 255]!;
    });
  }
  return result;
}

const digestOf = (random: Bytes, secret: Bytes) => hmac(sha256, random, secret).subarray(0, DIGEST);

// --- the secret is scrambled before it is split ---

function scramble(secret: Bytes, { identifier, extendable, exponent }: Omit<Card, "set" | "index" | "needed" | "value">, back: boolean): Bytes {
  const salt = extendable ? new Uint8Array() : concatBytes(utf8ToBytes("shamir"), Uint8Array.of(identifier >> 8, identifier & 255));
  let left = secret.subarray(0, secret.length / 2);
  let right = secret.subarray(secret.length / 2);
  for (const round of back ? [3, 2, 1, 0] : [0, 1, 2, 3]) {
    // The standard allows a password of its own here. Nobody would remember it in twenty years, so there is none.
    const mask = pbkdf2(sha256, Uint8Array.of(round), concatBytes(salt, right), { c: 2500 << exponent, dkLen: right.length });
    [left, right] = [right, left.map((byte, index) => byte ^ mask[index]!)];
  }
  return concatBytes(right, left);
}

// --- words ---

const GENERATOR = [
  0xe0e040, 0x1c1c080, 0x3838100, 0x7070200, 0xe0e0009, 0x1c0c2412, 0x38086c24, 0x3090fc48, 0x21b1f890, 0x3f3f120,
];

/** Three words at the end of each card, which find up to three wrong words for certain. */
function checksum(numbers: readonly number[], extendable: boolean): number {
  let sum = 1;
  for (const number of [...utf8ToBytes(extendable ? "shamir_extendable" : "shamir"), ...numbers]) {
    const top = sum >> 20;
    sum = ((sum & 0xfffff) << 10) ^ number;
    GENERATOR.forEach((value, bit) => {
      if ((top >> bit) & 1) sum ^= value;
    });
  }
  return sum;
}

const inTens = (value: bigint, count: number) =>
  Array.from({ length: count }, (_, index) => Number((value >> BigInt(10 * (count - 1 - index))) & 1023n));
const fromTens = (numbers: readonly number[]) => numbers.reduce((value, number) => (value << 10n) | BigInt(number), 0n);

function write({ identifier, extendable, exponent, index, needed, value }: Omit<Card, "set">): string {
  const about = (BigInt(identifier) << 5n) | (extendable ? 16n : 0n) | BigInt(exponent);
  // One group out of one, then this card and how many it takes.
  const place = (BigInt(index) << 4n) | BigInt(needed - 1);
  const content = value.reduce((all, byte) => (all << 8n) | BigInt(byte), 0n);
  const numbers = [...inTens(about, 2), ...inTens(place, 2), ...inTens(content, 13)];
  const sum = checksum([...numbers, 0, 0, 0], extendable) ^ 1;
  return [...numbers, sum >> 20, (sum >> 10) & 1023, sum & 1023].map((number) => WORDS[number]!).join(" ");
}

const PLACES = new Map(WORDS.map((word, index) => [word.slice(0, 4), index]));

/** Which word this is. The first four letters are enough, because no two words share them. */
function placeOf(typed: string): number | undefined {
  const place = PLACES.get(typed.slice(0, 4));
  return place !== undefined && WORDS[place]!.startsWith(typed) ? place : undefined;
}

/** Reads what someone typed from a card, with any case, numbering and punctuation. */
export function read(text: string): Card | Problem {
  const typed = text.toLowerCase().match(/[a-z]+/g) ?? [];
  const numbers = typed.map(placeOf);
  const unknown = typed.filter((_, index) => numbers[index] === undefined);
  if (unknown.length > 0) return { problem: "words", unknown };
  if (typed.length !== LENGTH) return { problem: "length", found: typed.length };
  const known = numbers as number[];
  const about = Number(fromTens(known.slice(0, 2)));
  const extendable = Boolean(about & 16);
  const place = Number(fromTens(known.slice(2, 4)));
  const content = fromTens(known.slice(4, 17));
  if (checksum(known, extendable) !== 1 || content >> 128n) return { problem: "typo" };
  if (place >> 8) return { problem: "groups" };
  const needed = (place & 15) + 1;
  return {
    set: `${about}-${needed}`,
    index: place >> 4,
    needed,
    value: Uint8Array.from({ length: SECRET }, (_, index) => Number((content >> BigInt(8 * (SECRET - 1 - index))) & 255n)),
    identifier: about >> 5,
    extendable,
    exponent: about & 15,
  };
}

export type Random = (length: number) => Bytes;
const fromBrowser: Random = (length) => crypto.getRandomValues(new Uint8Array(length));

/** The words on each card. Any `needed` of them give the secret back. */
export function split(secret: Bytes, cards: number, needed: number, random: Random = fromBrowser): string[] {
  if (secret.length !== SECRET || needed < 2 || needed > cards || cards > MOST_CARDS) throw new RangeError("This cannot be split.");
  const [high = 0, low = 0] = random(2);
  const about = { identifier: ((high & 127) << 8) | low, extendable: true, exponent: EXPONENT };
  const hidden = scramble(secret, about, false);
  const check = random(SECRET - DIGEST);
  const points: [number, Bytes][] = [
    ...Array.from({ length: needed - 2 }, (_, index): [number, Bytes] => [index, random(SECRET)]),
    [AT_DIGEST, concatBytes(digestOf(check, hidden), check)],
    [AT_SECRET, hidden],
  ];
  return Array.from({ length: cards }, (_, index) => write({ ...about, index, needed, value: curveAt(index, points) }));
}

/** The secret, or null if these cards do not belong together or are too few. */
export function combine(cards: readonly Card[]): Bytes | null {
  const [first] = cards;
  const points = [...new Map(cards.map((card) => [card.index, card.value]))];
  if (!first || cards.some(({ set }) => set !== first.set) || points.length < first.needed) return null;
  // One of one is the secret itself, without anything to check it against.
  const enough = points.slice(0, first.needed);
  const hidden = curveAt(AT_SECRET, first.needed === 1 ? [[AT_SECRET, enough[0]![1]]] : enough);
  if (first.needed > 1) {
    const check = curveAt(AT_DIGEST, enough);
    if (digestOf(check.subarray(DIGEST), hidden).some((byte, index) => byte !== check[index])) return null;
  }
  return scramble(hidden, first, true);
}
