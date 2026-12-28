/**
 * A piece of a file, as a file of its own. It starts with a line for people and a line for programs, so that whoever
 * finds it in twenty years can see what it is. The bytes follow.
 */

import { cut, ENOUGH, join, PIECES } from "./pieces";
import { fingerprint } from "./proof";

export interface Piece {
  name: string;
  type: string;
  size: number;
  /** Fingerprint of the whole file. Pieces with the same one belong together. */
  file: string;
  piece: number;
  bytes: Uint8Array<ArrayBuffer>;
}

export const MOST = 100 << 20;
const END = 10;
const HOME = "https://github.com/aishwaryaV25/digital-afterlife";

/** Browsers may run a web page or an SVG that comes from here, so those are only ever saved. */
export const harmless = (type: string) =>
  /^(image\/(png|jpeg|gif|webp|avif|bmp)|text\/plain)$/.test(type) ? type : "application/octet-stream";

export async function pack(name: string, type: string, content: Uint8Array<ArrayBuffer>): Promise<File[]> {
  const file = await fingerprint(new Blob([content]));
  return Promise.all(
    cut(content).map(async (part, index) => {
      const piece = index + 1;
      const bytes = part as Uint8Array<ArrayBuffer>;
      const about = { name, type, size: content.length, file, piece, of: PIECES, enough: ENOUGH, sha256: await fingerprint(new Blob([bytes])) };
      const top = `Piece ${piece} of ${PIECES} of a file. Any ${ENOUGH} of them bring it back. How: ${HOME}\n${JSON.stringify(about)}\n`;
      return new File([top, bytes], `${name}.piece-${piece}.afterlife`, { type: "application/octet-stream" });
    }),
  );
}

export type Opened = { piece: Piece } | { problem: "not a piece" | "damaged"; name: string };

export async function open(saved: File): Promise<Opened> {
  const all = new Uint8Array(await saved.arrayBuffer());
  const wrong = { problem: "not a piece", name: saved.name } as const;
  const first = all.indexOf(END);
  const second = all.indexOf(END, first + 1);
  if (first < 0 || second < 0 || !new TextDecoder().decode(all.subarray(0, Math.min(first, 9))).startsWith("Piece ")) return wrong;
  let about: Record<string, unknown>;
  try {
    about = JSON.parse(new TextDecoder().decode(all.subarray(first + 1, second))) as Record<string, unknown>;
  } catch {
    return { problem: "damaged", name: saved.name };
  }
  const { name, type, size, file, piece, sha256 } = about;
  const bytes = all.slice(second + 1);
  const known =
    typeof name === "string" &&
    typeof type === "string" &&
    typeof file === "string" &&
    Number.isInteger(size) &&
    Number.isInteger(piece) &&
    Number(piece) >= 1 &&
    Number(piece) <= PIECES &&
    bytes.length === Math.ceil(Number(size) / ENOUGH) &&
    sha256 === (await fingerprint(new Blob([bytes])));
  if (!known) return { problem: "damaged", name: saved.name };
  return { piece: { name, type, size: Number(size), file, piece: Number(piece), bytes } };
}

/** The whole file, or null if there are too few pieces, or they do not give back what was once cut up. */
export async function restore(pieces: readonly Piece[]): Promise<Uint8Array<ArrayBuffer> | null> {
  const places = Array.from({ length: PIECES }, (_, index) => pieces.find(({ piece }) => piece === index + 1)?.bytes ?? null);
  const whole = pieces[0] ? join(places, pieces[0].size) : null;
  return whole && (await fingerprint(new Blob([whole]))) === pieces[0]!.file ? whole : null;
}
