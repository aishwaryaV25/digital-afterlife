/** What someone looks for: words they typed, or what their question was taken to mean. It is kept in the address. */

import { list } from "./format";

export const KINDS = { photo: "Photos", video: "Videos", sound: "Sound recordings", document: "Documents", table: "Tables" } as const;
export type Kind = keyof typeof KINDS;

export interface Filters {
  /** Words that all have to be there. */
  q?: string;
  kind?: Kind;
  by?: string;
  /** The first and the last day, as YYYY-MM-DD, where this person is. */
  since?: string;
  until?: string;
  /** The question that the rest was made from. */
  asked?: string;
}

const LONGEST = 200;

function dayOf(text: string): Date | null {
  const [, year, month, day] = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text)?.map(Number) ?? [];
  if (!year || year < 1970 || year > 9000) return null;
  const date = new Date(year, month! - 1, day);
  return date.getMonth() === month! - 1 && date.getDate() === day ? date : null;
}

/** Only what makes sense. Addresses come from anywhere, and forms are left half filled in. */
export function filtersFrom(raw: Record<string, unknown>): Filters {
  const text = (value: unknown) => (typeof value === "string" ? value.trim().slice(0, LONGEST) : "");
  const [q, by, asked, kind, since, until] = [raw.q, raw.by, raw.asked, raw.kind, raw.since, raw.until].map(text);
  return {
    ...(q && { q }),
    ...(kind && Object.hasOwn(KINDS, kind) && { kind: kind as Kind }),
    ...(by && { by }),
    ...(since && dayOf(since) && { since }),
    ...(until && dayOf(until) && { until }),
    ...(asked && { asked }),
  };
}

/** Today where this person is. */
export function today(now = new Date()): string {
  const two = (value: number) => String(value).padStart(2, "0");
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}

/** What the vault is asked for. It keeps moments, so days begin at midnight where this person is. */
export function toQuery({ q, kind, by, since, until }: Filters): Record<string, string> {
  const first = since && dayOf(since);
  const last = until && dayOf(until);
  if (last) last.setDate(last.getDate() + 1);
  return {
    ...(q && { q }),
    ...(kind && { kind }),
    ...(by && { by }),
    ...(first && { added_from: first.toISOString() }),
    ...(last && { added_before: last.toISOString() }),
  };
}

const month = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric" });
const day = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium" });

function days(since?: string, until?: string): string {
  const [first, last] = [since && dayOf(since), until && dayOf(until)];
  if (!first) return last ? `added up to ${day.format(last)}` : "";
  if (!last) return `added since ${day.format(first)}`;
  if (since === until) return `added on ${day.format(first)}`;
  const after = new Date(last.getFullYear(), last.getMonth(), last.getDate() + 1);
  if (first.getDate() === 1 && after.getDate() === 1) {
    if (first.getFullYear() === last.getFullYear() && first.getMonth() === last.getMonth()) return `added in ${month.format(first)}`;
    if (first.getMonth() === 0 && last.getMonth() === 11 && first.getFullYear() === last.getFullYear()) return `added in ${first.getFullYear()}`;
  }
  return `added from ${day.format(first)} to ${day.format(last)}`;
}

/** The search in words, so that a misunderstanding is seen at once. */
export function inWords({ q, kind, by, since, until }: Filters, me: string): string {
  const what = kind ? KINDS[kind] : q || by || since || until ? "Files" : "All files";
  return [
    by ? `${what} from ${by === me ? "you" : by}` : what,
    days(since, until),
    q && `with ${list(q.split(/\s+/).map((word) => `“${word}”`))}`,
  ]
    .filter(Boolean)
    .join(", ");
}
