/** Which files can be shown in the browser, and how. */

export type Kind = "image" | "audio" | "video" | "pdf" | "table" | "text";

export const MOST_BYTES = 50 << 20;
const MOST_TEXT = 200_000;

// Only what browsers draw without running anything. A web page or a script is shown as text.
const KINDS: Record<string, Kind> = {
  "application/pdf": "pdf",
  "text/csv": "table",
  "text/tab-separated-values": "table",
};
const PICTURES = /^image\/(png|jpeg|gif|webp|avif|bmp|svg\+xml)$/;
const SOUNDS = /^audio\/(mpeg|ogg|wav|x-wav|vnd\.wave|flac|x-flac|mp4|aac|webm)$/;
const FILMS = /^video\/(mp4|webm|ogg)$/;
const WORDS = /^(text\/.+|application\/(.+\+)?(json|xml|javascript|toml|yaml|x-sh|sql))$/;

export function kindOf(mediaType: string): Kind | null {
  const type = mediaType.split(";")[0]!.trim().toLowerCase();
  if (KINDS[type]) return KINDS[type];
  if (PICTURES.test(type)) return "image";
  if (SOUNDS.test(type)) return "audio";
  if (FILMS.test(type)) return "video";
  return WORDS.test(type) ? "text" : null;
}

/** The text in a file, cut off where nobody would read on. Old files are often not UTF-8. */
export function readText(bytes: Uint8Array): { text: string; cut: boolean } {
  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    text = new TextDecoder("windows-1252").decode(bytes);
  }
  if (text.length <= MOST_TEXT) return { text, cut: false };
  return { text: text.slice(0, text.lastIndexOf("\n", MOST_TEXT) + 1 || MOST_TEXT), cut: true };
}

/** Rows of a CSV or TSV file (RFC 4180). Quoted fields may hold separators and line breaks. */
export function readRows(text: string, most: number): { rows: string[][]; cut: boolean } {
  const first = text.slice(0, text.search(/\r?\n|$/));
  const separator = [",", ";", "\t"].sort((a, b) => first.split(b).length - first.split(a).length)[0]!;
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  for (let index = 0; index < text.length; index++) {
    const character = text[index]!;
    if (quoted) {
      if (character !== '"') field += character;
      else if (text[index + 1] === '"') {
        field += '"';
        index++;
      } else quoted = false;
    } else if (character === '"' && field === "") quoted = true;
    else if (character === separator) {
      row.push(field);
      field = "";
    } else if (character === "\n" || character === "\r") {
      if (character === "\r" && text[index + 1] === "\n") index++;
      rows.push([...row, field]);
      row = [];
      field = "";
      if (rows.length === most) return { rows, cut: index + 1 < text.length };
    } else field += character;
  }
  if (field || row.length) rows.push([...row, field]);
  return { rows, cut: false };
}
