/**
 * What is in a folder, as a list of fingerprints, and what changed since. The list is written like that of the program
 * sha256sum, so it can also be checked without this website: sha256sum -c file-list.txt
 */

import { fingerprint } from "./proof";

export interface Entry {
  path: string;
  sha256: string;
}

export interface Folder {
  name: string;
  entries: Entry[];
  size: number;
  empty: string[];
  /** Files the browser was not allowed to read, or that are broken on the disk. */
  unread: string[];
}

export interface Difference {
  same: number;
  changed: string[];
  missing: string[];
  moved: { from: string; to: string }[];
  added: string[];
}

/** Computers make these by themselves. They change all the time and nobody misses them. */
const LITTER = /(^|\/)(\.DS_Store|Thumbs\.db|desktop\.ini|\._[^/]*)$/i;

/** Types that few programs of today still open. */
const OLD = /\.(swf|fla|wps|wpd|wri|rm|ram|ra|pcx|pct|pict|mdb|dbf|wk1|wk3|wks|cdr|pub|pm6|pmd|sxw|sdw|lwp|hlp)$/i;
export const isOld = (path: string) => OLD.test(path);

/** Without the name of the folder itself, because the copy on the USB stick may have another one. */
function pathOf(file: File): string {
  return file.webkitRelativePath ? file.webkitRelativePath.split("/").slice(1).join("/") : file.name;
}

const QUICK = 32 << 20;

/** The browser's own way is much faster, but needs the whole file in memory. */
async function hash(file: File): Promise<string> {
  if (file.size > QUICK || !globalThis.crypto?.subtle) return fingerprint(file);
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

export async function readFolder(files: readonly File[], onProgress?: (done: number, all: number) => void): Promise<Folder> {
  const wanted = files.filter((file) => !LITTER.test(pathOf(file)));
  const folder: Folder = {
    name: files[0]?.webkitRelativePath.split("/")[0] || "files",
    entries: [],
    size: 0,
    empty: [],
    unread: [],
  };
  for (const [done, file] of wanted.entries()) {
    onProgress?.(done, wanted.length);
    const path = pathOf(file);
    try {
      folder.entries.push({ path, sha256: await hash(file) });
      folder.size += file.size;
      if (file.size === 0) folder.empty.push(path);
    } catch {
      folder.unread.push(path);
    }
  }
  folder.entries.sort((a, b) => (a.path < b.path ? -1 : 1));
  return folder;
}

const LINE = /^(\\?)([0-9a-f]{64}) [ *](.+)$/;

/** A name with a line break in it would look like two files, so sha256sum marks such lines. */
export const writeList = (entries: readonly Entry[]) =>
  entries
    .map(({ path, sha256 }) => {
      const safe = path.replaceAll("\\", "\\\\").replaceAll("\n", "\\n");
      return `${safe === path ? "" : "\\"}${sha256}  ${safe}\n`;
    })
    .join("");

/** Null if this is not such a list. A list that is only half good would report files as missing. */
export function readList(text: string): Entry[] | null {
  const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/).filter(Boolean);
  const entries = lines.map((line) => {
    const [, marked, sha256, path] = LINE.exec(line) ?? [];
    if (!sha256 || !path) return null;
    return { sha256, path: marked ? path.replace(/\\(n|\\)/g, (_, what: string) => (what === "n" ? "\n" : "\\")) : path };
  });
  return entries.length > 0 && entries.every((entry) => entry !== null) ? entries : null;
}

export function compare(before: readonly Entry[], now: readonly Entry[], unread: readonly string[] = []): Difference {
  const then = new Map(before.map(({ path, sha256 }) => [path, sha256]));
  const today = new Map(now.map(({ path, sha256 }) => [path, sha256]));
  const result: Difference = { same: 0, changed: [], missing: [], moved: [], added: [] };
  const added = new Map<string, string[]>();
  for (const { path, sha256 } of now) {
    if (!then.has(path)) added.set(sha256, [...(added.get(sha256) ?? []), path]);
    else if (then.get(path) === sha256) result.same += 1;
    else result.changed.push(path);
  }
  for (const { path, sha256 } of before) {
    if (today.has(path) || unread.includes(path)) continue;
    const to = added.get(sha256)?.shift();
    if (to === undefined) result.missing.push(path);
    else result.moved.push({ from: path, to });
  }
  result.added = [...added.values()].flat().sort();
  return result;
}

/** Files with the same content, whatever they are called. Empty ones are all alike and do not count. */
export function doubles({ entries, empty }: Folder): string[][] {
  const found = new Map<string, string[]>();
  const nothing = new Set(empty);
  for (const { path, sha256 } of entries) {
    if (!nothing.has(path)) found.set(sha256, [...(found.get(sha256) ?? []), path]);
  }
  return [...found.values()].filter((paths) => paths.length > 1);
}
