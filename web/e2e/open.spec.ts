import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { pathToFileURL } from "node:url";

import type { Browser, BrowserContextOptions, Page, TestInfo } from "@playwright/test";

import { accessible, expect, test } from "./help";

const nobody = { storageState: { cookies: [], origins: [] } };

const LETTER = "Dear family,\n\nThe keys to the boat are behind the blue tin.\nLook after each other.\n";

/** Locks a file for three people, of whom two are needed, and keeps what they would keep. */
async function lock(page: Page, info: TestInfo, name = "letter.txt", content = Buffer.from(LETTER)) {
  await page.goto("/seal");
  await page.locator(".seal-part").first().locator("input[type=file]").setInputFiles({ name, mimeType: "", buffer: content });
  await page.getByLabel("How many people get a card?").selectOption("3");
  await page.getByLabel("How many of them must come together?").selectOption("2");
  await page.getByRole("button", { name: "Lock it" }).click();
  const saved: string[] = [];
  for (const link of ["Save the locked file", "Save the opening page"]) {
    const saving = page.waitForEvent("download");
    await page.getByRole("link", { name: link }).click();
    const download = await saving;
    saved.push(info.outputPath(download.suggestedFilename()));
    await download.saveAs(saved.at(-1)!);
  }
  const papers = page.locator(".paper-cards article");
  await expect(papers.first()).toContainText("open the page “open-locked-file.html”");
  await expect(papers.first()).toContainText("only if you are sure who runs that website");
  await expect(papers.first()).toContainText(`age --decrypt -o opened locked.age. Then rename “opened” to “${name}”.`);
  const cards = await papers.locator("ol").evaluateAll((lists) => lists.map((list) => [...list.children].map((word) => word.textContent).join(" ")));
  await page.getByLabel(/I have the locked file/).check();
  return { locked: saved[0]!, opener: saved[1]!, cards };
}

/** Another computer, where only the saved page is open. */
async function elsewhere(browser: Browser, address: string, options: BrowserContextOptions = {}) {
  const page = await (await browser.newContext({ ...nobody, ...options })).newPage();
  const asked: string[] = [];
  const problems: string[] = [];
  page.on("request", (request) => /^(file|blob|data):/.test(request.url()) || asked.push(request.url()));
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => message.type() === "error" && problems.push(message.text()));
  await page.goto(address);
  return { page, asked, problems };
}

async function enter(page: Page, cards: readonly string[]) {
  for (const card of cards) {
    await page.getByLabel(/The 20 words of/).fill(card);
    await page.getByRole("button", { name: "Add this card" }).click();
  }
}

test("a locked file opens without internet and without this website", async ({ page, browser }, info) => {
  const { locked, opener, cards } = await lock(page, info);
  const alone = await elsewhere(browser, pathToFileURL(opener).href, { offline: true });
  const there = alone.page;
  await expect(there.getByText("Choose the locked file")).toBeVisible();
  await expect(there.getByText("This page does not work here yet.")).toBeHidden();
  await expect(there.getByText("Other programs can open the file too")).toBeHidden();
  await accessible(there);

  const choose = there.locator("input[type=file]");
  await choose.setInputFiles({ name: "holiday.txt", mimeType: "text/plain", buffer: Buffer.from("not locked") });
  await expect(there.getByRole("alert")).toContainText("This is not a file that was locked with cards");
  await choose.setInputFiles(locked);
  await enter(there, cards.slice(1));
  await expect(there.getByText("behind the blue tin")).toBeVisible();
  await accessible(there);
  const saving = there.waitForEvent("download");
  await there.getByRole("link", { name: "Save letter.txt" }).click();
  expect(readFileSync(await (await saving).path(), "utf8")).toBe(LETTER);
  expect(alone.asked).toEqual([]);
  expect(alone.problems).toEqual([]);
  await there.context().close();
});

test("whatever its name and content, a file comes out as it went in", async ({ page, browser }, info) => {
  // Every byte there is. "constructor" means something to JavaScript.
  const content = Buffer.from(Array.from({ length: 70_000 }, (_, index) => (index * 7) & 255));
  const { locked, opener, cards } = await lock(page, info, "notes.constructor", content);
  const { page: there, problems } = await elsewhere(browser, pathToFileURL(opener).href, { offline: true });
  await there.locator("input[type=file]").setInputFiles(locked);
  await enter(there, cards.slice(0, 2));
  const saving = there.waitForEvent("download");
  await there.getByRole("link", { name: "Save notes.constructor" }).click();
  expect(readFileSync(await (await saving).path()).equals(content)).toBe(true);
  expect(problems).toEqual([]);
  await there.context().close();
});

test("the opening page refuses itself every connection", async ({ page, browser }, info) => {
  const { opener } = await lock(page, info);
  // Someone who would like to be told. The browser reports what it refused as if it had asked, so only this one knows.
  const heard: string[] = [];
  const listener = createServer((request, response) => {
    heard.push(request.url!);
    response.setHeader("access-control-allow-origin", "*").end();
  });
  await new Promise<void>((ready) => listener.listen(0, "127.0.0.1", ready));
  const address = `http://127.0.0.1:${(listener.address() as AddressInfo).port}`;
  await fetch(`${address}/it-listens`);
  const { page: there } = await elsewhere(browser, pathToFileURL(opener).href);
  await expect(there.getByText("Choose the locked file")).toBeVisible();
  const refused = await there.evaluate(async (address) => {
    const found: string[] = [];
    document.addEventListener("securitypolicyviolation", ({ effectiveDirective }) => found.push(effectiveDirective));
    await fetch(`${address}/words`).catch(() => {});
    new Image().src = `${address}/picture`;
    const script = document.createElement("script");
    script.textContent = "document.title = 'taken over'";
    document.body.append(script);
    await new Promise((done) => setTimeout(done, 300));
    return found;
  }, address);
  expect(refused.map((rule) => rule.replace(/-elem$/, "")).toSorted()).toEqual(["connect-src", "img-src", "script-src"]);
  await expect(there).toHaveTitle("Open a locked file");
  expect(heard).toEqual(["/it-listens"]);
  await there.context().close();
  listener.close();
});

test("where the opening page cannot work, it says what to do", async ({ page, browser, baseURL }, info) => {
  const { locked, opener, cards } = await lock(page, info);
  // A preview without scripts, as on many phones, and the website itself, whose rules do not let the page run.
  for (const [address, options] of [
    [pathToFileURL(opener).href, { javaScriptEnabled: false }],
    [`${baseURL}/open-locked-file.html`, {}],
  ] as const) {
    const { page: there } = await elsewhere(browser, address, options);
    await expect(there.getByText("This page does not work here yet.")).toBeVisible();
    await expect(there.getByText("Install the Python package shamir-mnemonic")).toBeVisible();
    if (address.startsWith("http")) {
      const saving = there.waitForEvent("download");
      await there.getByRole("link", { name: "Save the page on your computer" }).click();
      expect(readFileSync(await (await saving).path()).equals(readFileSync(opener))).toBe(true);
    }
    await there.context().close();
  }

  // A browser from before 2022 lacks something that opening needs. It must not blame the cards.
  const { page: old } = await elsewhere(browser, pathToFileURL(opener).href);
  await old.locator("input[type=file]").setInputFiles(locked);
  await old.evaluate(() => Reflect.deleteProperty(window, "TransformStream"));
  await enter(old, cards.slice(0, 2));
  await expect(old.getByRole("alert")).toContainText("This browser cannot open locked files");
  await old.addInitScript(() => Reflect.deleteProperty(window, "TransformStream"));
  await old.reload();
  await expect(old.getByText("This page does not work here yet.")).toBeVisible();
  await expect(old.getByText("Try a newer browser")).toBeVisible();
  await expect(old.getByText("Install the Python package shamir-mnemonic")).toBeVisible();
  await old.context().close();

  // One where opening begins and never ends.
  const { page: stuck } = await elsewhere(browser, pathToFileURL(opener).href);
  await stuck.addInitScript(() => {
    window.TransformStream = function () {
      return { readable: new ReadableStream(), writable: new WritableStream() };
    } as unknown as typeof TransformStream;
  });
  await stuck.reload();
  await expect(stuck.getByText("This page does not work here yet.")).toBeVisible();
  await stuck.context().close();
});
