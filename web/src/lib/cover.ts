/** What the front of a file shows in the gallery, made from its real content. */

import { readRows } from "./preview";

export type Front = "picture" | "sound" | "table" | "words" | "stripes";

const LIMIT = { picture: 1.5 * 1024 ** 2, sound: 1.5 * 1024 ** 2, table: 512 * 1024, words: 64 * 1024 };

/** By its plain name. Larger files are not fetched only to decorate a list, and show their fingerprint instead. */
export function frontOf(kind: string, size: number): Front {
  const front = kind.endsWith("picture") ? "picture" : kind === "Sound (WAV)" ? "sound" : kind.startsWith("Table") ? "table" : kind === "Text" ? "words" : null;
  return front && size > 0 && size <= LIMIT[front] ? front : "stripes";
}

/** How loud each part of an uncompressed WAV file is, from 0 to 1. Null if it is something else. */
export function loudness(file: Uint8Array, parts: number): number[] | null {
  const view = new DataView(file.buffer, file.byteOffset, file.byteLength);
  const name = (at: number) => String.fromCharCode(...file.subarray(at, at + 4));
  if (file.length < 44 || name(0) !== "RIFF" || name(8) !== "WAVE") return null;
  let bits = 0;
  for (let at = 12; at + 8 <= file.length; ) {
    const size = view.getUint32(at + 4, true);
    const body = at + 8;
    if (name(at) === "fmt " && body + 16 <= file.length) {
      if (view.getUint16(body, true) !== 1) return null;
      bits = view.getUint16(body + 14, true);
    } else if (name(at) === "data") {
      const wide = bits === 16 ? 2 : bits === 8 ? 1 : 0;
      const samples = wide ? Math.floor((Math.min(body + size, file.length) - body) / wide) : 0;
      if (samples < parts) return null;
      const peaks = Array.from({ length: parts }, (_, part) => {
        let peak = 0;
        for (let sample = Math.floor((part * samples) / parts); sample < Math.floor(((part + 1) * samples) / parts); sample++) {
          const value = wide === 2 ? view.getInt16(body + sample * 2, true) / 32768 : (file[body + sample]! - 128) / 128;
          peak = Math.max(peak, Math.abs(value));
        }
        return peak;
      });
      const most = Math.max(...peaks);
      return most > 0 ? peaks.map((peak) => peak / most) : null;
    }
    at = body + size + (size % 2);
  }
  return null;
}

/** The last column of numbers in a table as a line from 0 to 1. Null if there is none. */
export function trend(text: string, points: number): number[] | null {
  const [head, ...rows] = readRows(text, 20_000).rows;
  if (!head || rows.length < 3) return null;
  for (let column = head.length - 1; column >= 0; column--) {
    const values = rows.map((row) => (row[column]?.trim() ? Number(row[column]) : Number.NaN)).filter(Number.isFinite);
    if (values.length < rows.length * 0.8) continue;
    const some = Math.min(points, values.length);
    const means = Array.from({ length: some }, (_, part) => {
      const slice = values.slice(Math.floor((part * values.length) / some), Math.floor(((part + 1) * values.length) / some));
      return slice.reduce((sum, value) => sum + value, 0) / slice.length;
    });
    const [low, high] = [Math.min(...means), Math.max(...means)];
    if (high > low) return means.map((mean) => (mean - low) / (high - low));
  }
  return null;
}
