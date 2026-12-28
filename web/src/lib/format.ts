/** Turning values into words people read. */

import type { Health, State } from "../api";

const whole = new Intl.NumberFormat("en");
const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const day = new Intl.DateTimeFormat("en", { dateStyle: "medium" });
const moment = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "medium" });

export const count = (value: number) => whole.format(value);

export const many = (value: number, one: string, more = `${one}s`) => `${count(value)} ${value === 1 ? one : more}`;

export function bytes(value: number): string {
  if (value < 1024) return many(value, "byte");
  const units = ["KB", "MB", "GB", "TB", "PB"];
  const step = Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length);
  const amount = value / 1024 ** step;
  return `${amount >= 100 ? Math.round(amount) : amount.toFixed(1)} ${units[step - 1]}`;
}

export function ago(stamp: string, now = Date.now()): string {
  const seconds = Math.round((Date.parse(stamp) - now) / 1000);
  if (Math.abs(seconds) < 5) return "just now";
  for (const [unit, size] of [
    ["day", 86_400],
    ["hour", 3600],
    ["minute", 60],
  ] as const) {
    if (Math.abs(seconds) >= size) return relative.format(Math.trunc(seconds / size), unit);
  }
  return relative.format(seconds, "second");
}

export const date = (stamp: string) => day.format(new Date(stamp));
export const dateTime = (stamp: string) => moment.format(new Date(stamp));

export function duration(ms: number): string {
  if (ms < 1) return "under 1 ms";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  return many(Math.round(ms / 60_000), "minute");
}

export function every(seconds: number): string {
  return seconds < 120 ? many(Math.round(seconds), "second") : many(Math.round(seconds / 60), "minute");
}

export const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The start of a fingerprint, enough to tell two apart at a glance. */
export const short = (digest: string) => digest.slice(0, 12);

export const TONE: Record<State, "good" | "warn" | "bad" | "off"> = {
  safe: "good",
  weakened: "warn",
  unreadable: "bad",
  withdrawn: "off",
};

export function healthText({ state, good, k, n }: Health): string {
  if (state === "withdrawn") return "Withdrawn";
  const pieces = k === 1 ? "copies" : "pieces";
  return `${good} of ${n} ${pieces}${state === "unreadable" ? ", not readable" : ""}`;
}

/** "a", "a and b", "a, b and c". */
export function list(items: string[]): string {
  return new Intl.ListFormat("en-GB", { type: "conjunction" }).format(items);
}

const NUMBERED = /^node-(\d+)$/;

/** "node-3" is what it is called in the settings. People hear "computer 3". Names with a meaning stay. */
export const computer = (name: string) => name.replace(NUMBERED, "computer $1");

/** "computers 1, 3 and 5", or whatever they are called. */
export function computers(names: string[]): string {
  const numbers = names.map((name) => NUMBERED.exec(name)?.[1]);
  return names.length > 1 && numbers.every((number) => number !== undefined) ? `computers ${list(numbers)}` : list(names.map(computer));
}

const PLAIN: [RegExp, string][] = [
  [/portable network graphics/i, "PNG picture"],
  [/jpeg|exchangeable image/i, "JPEG picture"],
  [/graphics interchange/i, "GIF picture"],
  [/portable document format|acrobat pdf/i, "PDF document"],
  [/plain text/i, "Text"],
  [/comma separated/i, "Table (CSV)"],
  [/waveform audio/i, "Sound (WAV)"],
  [/macromedia flash|shockwave/i, "Flash animation"],
  [/^zip format/i, "Zip archive"],
  [/hypertext markup/i, "Web page"],
];

/** What people call a format. The registry's own name is among the technical details. */
export function plainFormat(name: string | null | undefined): string {
  return PLAIN.find(([pattern]) => name && pattern.test(name))?.[1] ?? name ?? "";
}
