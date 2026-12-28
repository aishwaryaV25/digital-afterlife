/**
 * What a plan to pass files on does as time goes by. The vault decides for real, in server/src/afterlife/vault/
 * handover.py. This is only there to show it beforehand, in whole days.
 */

import { many } from "./format";

export interface Rules {
  silent_days: number;
  grace_days: number;
  gifts: { person: string; what: string | null; opens_on: string | null }[];
}

export interface Course {
  /** The day on which the owner was last there. Days are counted from today. */
  seen: number;
  /** The day on which enough people said that the owner is gone, if they did. */
  said: number | null;
}

export interface Moment {
  day: number;
  kind: "seen" | "waiting" | "opened" | "date";
}

const DAY = 86_400_000;

/** From today until a date like 2040-05-01, both in UTC as in the vault. */
export const daysUntil = (date: string, today: Date) =>
  Math.round((Date.parse(date) - Date.parse(today.toISOString().slice(0, 10))) / DAY);

export const dayAfter = (today: Date, days: number) => new Date(today.getTime() + days * DAY);

const starts = ({ silent_days }: Rules, { seen, said }: Course) => Math.min(seen + silent_days, said ?? Number.POSITIVE_INFINITY);
const opens = (rules: Rules, course: Course) => starts(rules, course) + rules.grace_days;

/** Everything that happens from the last sign of life on, in order. */
export function moments(rules: Rules, course: Course, today: Date): Moment[] {
  const dates = new Set(rules.gifts.flatMap(({ opens_on }) => (opens_on ? [daysUntil(opens_on, today)] : [])));
  return [
    { day: course.seen, kind: "seen" as const },
    { day: starts(rules, course), kind: "waiting" as const },
    { day: opens(rules, course), kind: "opened" as const },
    ...[...dates].filter((day) => day > course.seen).map((day) => ({ day, kind: "date" as const })),
  ].sort((a, b) => a.day - b.day);
}

export function stateOn(day: number, rules: Rules, course: Course, today: Date) {
  const gone = day >= opens(rules, course);
  return {
    state: gone ? ("done" as const) : day >= starts(rules, course) ? ("started" as const) : ("resting" as const),
    left: Math.max(0, opens(rules, course) - day),
    open: rules.gifts.map(({ opens_on }) => (opens_on ? day >= daysUntil(opens_on, today) : gone)),
  };
}

/** Moments can be days or decades apart. On the slider they are all equally far apart, with the days between them. */
export function dayAt(slider: number, list: readonly Moment[]): number {
  const place = Math.min(Math.max(slider, 0), list.length - 1);
  const step = Math.floor(place);
  const from = list[step]!.day;
  const to = list[step + 1]?.day ?? from;
  return Math.round(from + (to - from) * (place - step));
}

const SPANS: Record<number, string> = {
  7: "1 week",
  14: "2 weeks",
  30: "1 month",
  60: "2 months",
  90: "3 months",
  180: "6 months",
  365: "1 year",
  730: "2 years",
  1825: "5 years",
};
export const SILENT = [30, 90, 180, 365, 730, 1825];
export const GRACE = [7, 14, 30, 60, 90, 180];

export const span = (days: number) => SPANS[days] ?? many(days, "day");

/** A file for any calendar, that says to sign in again well before the silence is over. */
export function reminder(silent: number, address: string, today: Date): string {
  const every = Math.max(7, Math.floor(silent / 3));
  const stamp = (date: Date) => date.toISOString().slice(0, 10).replaceAll("-", "");
  const first = dayAfter(today, every);
  return [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Digital Afterlife//Pass on//EN",
    "BEGIN:VEVENT",
    // The same each time, so that a newer one replaces it.
    "UID:pass-on@digital-afterlife",
    `DTSTAMP:${stamp(today)}T000000Z`,
    `DTSTART;VALUE=DATE:${stamp(first)}`,
    `DTEND;VALUE=DATE:${stamp(dayAfter(first, 1))}`,
    `RRULE:FREQ=DAILY;INTERVAL=${every}`,
    "SUMMARY:Sign in to Digital Afterlife",
    `DESCRIPTION:If you do not sign in for ${span(silent)}\\, your files are passed on.`,
    `URL:${address}`,
    "END:VEVENT",
    "END:VCALENDAR",
    "",
  ].join("\r\n");
}
