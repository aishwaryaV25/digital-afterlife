import { readdirSync, readFileSync } from "node:fs";
import { expect, test } from "vitest";

import { allPlaces, ENGLISH, fill, find, LANGUAGES, pick, size } from "./languages";

const holes = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

test("every language has every sentence, with the same values in it", () => {
  const files = readdirSync("src/lang").map((name) => name.replace(".json", ""));
  expect(files.sort()).toEqual(Object.keys(LANGUAGES).sort());
  for (const code of files) {
    const words = JSON.parse(readFileSync(`src/lang/${code}.json`, "utf8")) as Record<string, string>;
    expect(Object.keys(words), code).toEqual(Object.keys(ENGLISH));
    for (const [key, text] of Object.entries(ENGLISH)) {
      expect(holes(words[key]!), `${code} ${key}`).toEqual(holes(text));
      if (code !== "en") expect(words[key], `${code} ${key}`).not.toBe("");
    }
  }
});

test("all of India's states and all members of the United Nations are found, each once", () => {
  const names = allPlaces().map(({ name }) => name);
  expect(new Set(names).size).toBe(names.length);
  expect(names.filter((name) => name.endsWith(", India"))).toHaveLength(36);
  // 193 members, and Vatican City, Palestine, Kosovo, Taiwan, Hong Kong, Macao and Puerto Rico.
  expect(names.filter((name) => !name.endsWith(", India"))).toHaveLength(200);
  // A code the browser does not know would be shown as it is.
  expect(names.filter((name) => /^[A-Z]{2}$/.test(name))).toEqual([]);
  expect(allPlaces().flatMap(({ missing }) => missing).filter((name) => /^[a-z]{2,3}$/.test(name))).toEqual([]);
});

test("a place finds its languages, and says which are missing", () => {
  expect(find("kerala").places[0]).toMatchObject({ name: "Kerala, India", here: ["ml", "ta"], missing: [] });
  expect(find("Deutschland").places[0]!.name).toBe("Germany");
  expect(find("भारत").places[0]!.name).toBe("India");
  expect(find("turkiye").places[0]!.here).toEqual(["tr"]);
  expect(find("Greece").places[0]).toMatchObject({ here: [], missing: ["Greek"] });
  expect(find("greek").places.map(({ name }) => name)).toEqual(["Cyprus", "Greece"]);
  expect(find("tamil").languages).toEqual(["ta"]);
  expect(find("தமிழ்").languages).toEqual(["ta"]);
  expect(find("nowhere at all")).toEqual({ languages: [], places: [] });
  expect(find(" ").languages).toHaveLength(34);
});

test("the browser's own language is used if the page has it", () => {
  expect(pick(["el-GR", "pt-BR", "en"])).toBe("pt");
  expect(pick([null, "tl-PH"])).toBe("fil");
  expect(pick(["constructor", "el"])).toBe("en");
});

test("values go into a sentence, and a Latin name keeps its direction in Arabic", () => {
  expect(fill("{name} is back.", { name: "a $& b.txt" })).toBe("a $& b.txt is back.");
  expect(fill("عاد {name}.", { name: "a.txt" }, "ar")).toBe("عاد \u2068a.txt\u2069.");
  expect(size(100 * 1024 ** 2, "en")).toBe("100 MB");
  expect(size(1536, "de")).toBe("1,5 kB");
  expect(size(35, "bn")).toContain("35");
});
