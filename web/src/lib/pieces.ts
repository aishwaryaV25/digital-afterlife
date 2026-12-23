/**
 * Cuts a file into five pieces of which any three are enough, and puts it back together.
 *
 * Bytes are taken three at a time as the values of a curve at the places 0, 1 and 2. The pieces four and five hold
 * its values at 3 and 4. Any three values fix the curve. Arithmetic is in GF(256), so that a value fits in a byte.
 */

export const PIECES = 5;
export const ENOUGH = 3;

const EXP = new Uint8Array(510);
const LOG = new Uint8Array(256);
for (let power = 0, value = 1; power < 255; power++) {
  EXP[power] = EXP[power + 255] = value;
  LOG[value] = power;
  value = (value << 1) ^ (value & 0x80 ? 0x11d : 0);
}

const times = (a: number, b: number) => (a && b ? EXP[LOG[a]! + LOG[b]!]! : 0);
const over = (a: number, b: number) => (a ? EXP[LOG[a]! + 255 - LOG[b]!]! : 0);

/** How much each known place counts towards the value at another. */
function weights(known: number[], place: number): number[] {
  return known.map((one) =>
    known.reduce((product, other) => (other === one ? product : times(product, over(place ^ other, one ^ other))), 1),
  );
}

function valuesAt(place: number, known: number[], pieces: Uint8Array[]): Uint8Array {
  const result = new Uint8Array(pieces[0]!.length);
  weights(known, place).forEach((weight, index) => {
    const product = Uint8Array.from({ length: 256 }, (_, byte) => times(weight, byte));
    const piece = pieces[index]!;
    for (let at = 0; at < result.length; at++) result[at]! ^= product[piece[at]!]!;
  });
  return result;
}

export function cut(file: Uint8Array): Uint8Array[] {
  const length = Math.ceil(file.length / ENOUGH);
  const pieces = Array.from({ length: ENOUGH }, (_, index) => {
    const piece = new Uint8Array(length);
    piece.set(file.subarray(index * length, (index + 1) * length));
    return piece;
  });
  const known = pieces.map((_, index) => index);
  const extra = Array.from({ length: PIECES - ENOUGH }, (_, index) => valuesAt(ENOUGH + index, known, pieces));
  return [...pieces, ...extra];
}

/** Null if too few pieces are left. */
export function join(pieces: (Uint8Array | null)[], size: number): Uint8Array<ArrayBuffer> | null {
  const known = pieces.flatMap((piece, index) => (piece ? [index] : [])).slice(0, ENOUGH);
  if (known.length < ENOUGH) return null;
  const left = known.map((index) => pieces[index]!);
  const length = left[0]!.length;
  const file = new Uint8Array(length * ENOUGH);
  for (let index = 0; index < ENOUGH; index++) {
    file.set(pieces[index] ?? valuesAt(index, known, left), index * length);
  }
  return file.slice(0, size);
}
