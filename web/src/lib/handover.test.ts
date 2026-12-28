import { expect, test } from "vitest";

import { dayAt, daysUntil, moments, reminder, type Rules, span, stateOn } from "./handover";

const today = new Date("2027-01-01T23:30:00Z");
const rules: Rules = {
  silent_days: 90,
  grace_days: 14,
  gifts: [
    { person: "Eve", what: null, opens_on: null },
    { person: "Ben", what: "Letter", opens_on: "2027-01-11" },
  ],
};
const never = { seen: 0, said: null };

test("files open after the silence and the waiting time, as in the vault's own tests", () => {
  const on = (day: number) => stateOn(day, rules, never, today);
  expect(on(89)).toEqual({ state: "resting", left: 15, open: [false, true] });
  expect(on(90)).toEqual({ state: "started", left: 14, open: [false, true] });
  expect(on(103).state).toBe("started");
  expect(on(104)).toEqual({ state: "done", left: 0, open: [true, true] });
  expect(on(9).open).toEqual([false, false]);
  expect(on(10).open).toEqual([false, true]);
});

test("signing in begins the silence again, and trusted people start the waiting at once", () => {
  expect(stateOn(104, rules, { seen: 95, said: null }, today).state).toBe("resting");
  expect(stateOn(20, rules, { seen: 0, said: 20 }, today)).toMatchObject({ state: "started", left: 14 });
  expect(stateOn(34, rules, { seen: 0, said: 20 }, today).state).toBe("done");
});

test("the slider gives every stretch of time the same room", () => {
  const list = moments(rules, never, today);
  expect(list.map(({ kind, day }) => [kind, day])).toEqual([
    ["seen", 0],
    ["date", 10],
    ["waiting", 90],
    ["opened", 104],
  ]);
  expect([0, 0.5, 1, 2, 2.5, 3].map((place) => dayAt(place, list))).toEqual([0, 5, 10, 90, 97, 104]);
  expect([-0.1, 3.7].map((place) => dayAt(place, list))).toEqual([0, 104]);
  expect(moments(rules, { seen: 50, said: null }, today).map(({ day }) => day)).toEqual([50, 140, 154]);
});

test("days are counted by date and not by the hour", () => {
  expect(daysUntil("2027-01-02", today)).toBe(1);
  expect(daysUntil("2028-02-29", new Date("2028-02-28T01:00:00Z"))).toBe(1);
  expect([7, 30, 31, 365].map(span)).toEqual(["1 week", "1 month", "31 days", "1 year"]);
});

test("the calendar reminds often enough to miss one and still be in time", () => {
  const text = reminder(90, "https://vault.test/pass-on", today);
  expect(text).toContain("RRULE:FREQ=DAILY;INTERVAL=30\r\n");
  expect(text).toContain("DTSTART;VALUE=DATE:20270131\r\n");
  expect(text.split("\r\n").every((line) => line.length <= 75)).toBe(true);
});
