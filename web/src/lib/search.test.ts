import { expect, test } from "vitest";

import { filtersFrom, inWords, today, toQuery } from "./search";

test("only what makes sense is taken from an address", () => {
  const good = { q: "goa beach", kind: "photo", by: "Sana", since: "2024-02-29", until: "2024-03-01", asked: "photos?" };
  expect(filtersFrom({ ...good, withdrawn: true, page: 3 })).toEqual(good);
  expect(filtersFrom({ q: 5, kind: "toString", by: " ", since: "2023-02-29", until: "0002-01-01" })).toEqual({});
  expect(filtersFrom({ since: "yesterday", until: "2024-13-01", asked: "x".repeat(300) })).toEqual({ asked: "x".repeat(200) });
});

test("days begin and end at midnight where the person is", () => {
  const query = toQuery({ since: "2026-11-01", until: "2026-11-30", asked: "photos from last month" });
  expect(query).toEqual({
    added_from: new Date(2026, 10, 1).toISOString(),
    added_before: new Date(2026, 11, 1).toISOString(),
  });
  expect(toQuery({ q: "goa", kind: "video", by: "Sana" })).toEqual({ q: "goa", kind: "video", by: "Sana" });
  expect(toQuery({})).toEqual({});
  expect(today(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05");
});

test("a search is said in words", () => {
  const said = (filters: Parameters<typeof inWords>[0]) => inWords(filters, "Nila");
  expect(said({})).toBe("All files");
  expect(said({ kind: "video", by: "Sana", since: "2026-11-01", until: "2026-11-30" })).toBe("Videos from Sana, added in November 2026");
  expect(said({ by: "Nila", since: "2025-01-01", until: "2025-12-31" })).toBe("Files from you, added in 2025");
  expect(said({ q: "goa beach", since: "2026-12-28", until: "2026-12-28" })).toBe("Files, added on 28 Dec 2026, with “goa” and “beach”");
  expect(said({ kind: "photo", until: "2019-12-31" })).toBe("Photos, added up to 31 Dec 2019");
  expect(said({ since: "2026-12-21", until: "2026-12-27" })).toBe("Files, added from 21 Dec 2026 to 27 Dec 2026");
  expect(said({ since: "2026-01-01" })).toBe("Files, added since 1 Jan 2026");
});
