import { readFileSync } from "node:fs";

import type { Browser, Page } from "@playwright/test";

import { accessible, expect, preserve, test } from "./help";

test("letting time pass shows what a plan would do, and changes nothing", async ({ page }) => {
  await page.goto("/pass-on");
  const time = page.getByRole("region", { name: "What would happen" });
  await expect(time.getByRole("status")).toContainText("The envelopes stay closed");
  await accessible(page);
  await time.getByRole("button", { name: "Play" }).click();
  await expect(time.getByRole("status")).not.toContainText("You signed in today");
  await time.getByRole("slider").fill("1.5"); // It plays on otherwise, and this could come too late.
  await expect(time.getByRole("status")).toContainText("You have not signed in for 6 months");
  await time.getByRole("button", { name: "Pretend that I sign in" }).click();
  await expect(time.getByRole("status")).toContainText("so it stopped");

  await time.getByRole("slider").press("End");
  await expect(time.getByRole("status")).toHaveText("Your files are with the people you chose.");
  await expect(time.getByRole("listitem").filter({ hasText: "Maya Okafor" })).toContainText("Can open it");
  await time.getByRole("button", { name: "Start again" }).click();
  await time.getByRole("button", { name: "Pretend that 2 people say I am gone" }).click();
  await expect(time.getByRole("status")).toContainText("Your people say that you are gone. Files open in 30 days");
  await expect(page.getByText("Your plan is on.")).toBeVisible();
});

/** People of their own, so that nothing here depends on the plan of the demo. Each can open windows of theirs. */
async function newcomers(page: Page, browser: Browser, ...roles: ("admin" | "archivist" | "reader")[]) {
  const baseURL = test.info().project.use.baseURL!;
  return Promise.all(
    roles.map(async (role, index) => {
      const name = `${["Olga", "Hugo", "Vera"][index]} ${test.info().workerIndex}-${Date.now() % 100000}`;
      const made = await page.request.post("/api/people", { data: { name, role }, headers: { origin: new URL(baseURL).origin } });
      expect(made.status()).toBe(201);
      const { key } = (await made.json()) as { key: string };
      const enter = async () => {
        const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, baseURL });
        const tab = await context.newPage();
        await tab.goto("/sign-in");
        await tab.getByRole("button", { name: "Use an access key" }).click();
        await tab.getByLabel("Access key").fill(key);
        await tab.getByRole("button", { name: "Sign in" }).click();
        await expect(tab.getByRole("navigation", { name: "Main" })).toBeVisible();
        return tab;
      };
      return { name, enter };
    }),
  );
}

test("a plan is made for a file, comes true, and is stopped in time", async ({ page, browser }) => {
  test.slow();
  // An admin, because only they can let days pass in a demo.
  const [olga, hugo] = await newcomers(page, browser, "admin", "reader");
  const [owner, heir] = [olga!.name, hugo!.name];
  const mine = await olga!.enter();
  const path = await preserve(mine, "letter.txt", `For Hugo ${owner}`, `Letter from ${owner}`);
  await mine.getByRole("tab", { name: "Sharing" }).click();
  await mine.getByRole("link", { name: "Choose who gets it one day" }).click();
  await mine.getByLabel("Who, gift 1").selectOption(heir);
  await mine.getByLabel("If I have not signed in for").selectOption("1 month");
  await mine.getByLabel("Wait for").selectOption("1 month");
  await mine.getByRole("checkbox", { name: heir }).check();
  await mine.getByRole("button", { name: "Turn it on" }).click();
  await expect(mine.getByText("Your plan is on.", { exact: false })).toBeVisible();

  const theirs = await hugo!.enter();
  await theirs.getByRole("link", { name: "Pass on" }).click();
  await theirs.getByRole("button", { name: "Say that they are gone" }).click();
  await theirs.getByRole("button", { name: "Yes, say so" }).click();
  await expect(theirs.getByText("Their files go to their people on")).toBeVisible();
  await accessible(theirs);

  // The owner is right there, on another page, and is asked at once.
  await mine.getByRole("link", { name: "Files" }).click();
  await expect(mine.getByRole("alert").filter({ hasText: "1 person says that you are gone" })).toBeVisible();
  await mine.getByRole("button", { name: "I am still here" }).click();
  await expect(mine.getByRole("alert").filter({ hasText: "Are you there?" })).toBeHidden();
  await expect(theirs.getByText("They trust you to say so if they are gone.")).toBeVisible();

  await mine.getByRole("link", { name: "Pass on" }).click();
  const pass = mine.getByRole("button", { name: "Test: let 30 days really pass" });
  await pass.click();
  await expect(mine.getByRole("alert").filter({ hasText: "Are you there?" })).toBeVisible();
  await theirs.goto(path);
  await expect(theirs.getByRole("heading", { level: 1, name: "This file is not here" })).toBeVisible();
  await pass.click();
  await expect(mine.getByText("Your files went to your people on")).toBeVisible();
  await theirs.goto(path);
  await expect(theirs.getByRole("heading", { level: 1, name: `Letter from ${owner}` })).toBeVisible();
  await mine.context().close();
  await theirs.context().close();
});

test("a window with an old plan notices, and never guesses what was meant", async ({ page, browser }) => {
  test.slow();
  const [olga, hugo, vera] = await newcomers(page, browser, "archivist", "reader", "reader");
  const first = await olga!.enter();
  await first.goto("/pass-on");
  await first.getByLabel("Who, gift 1").selectOption(hugo!.name);
  await first.getByRole("button", { name: "Turn it on" }).click();
  await expect(first.getByText("Your plan is on.", { exact: false })).toBeVisible();

  const second = await first.context().newPage();
  await second.goto("/pass-on");
  await expect(second.getByLabel("Who, gift 1")).toHaveValue(/.+/);
  await second.getByLabel("Wait for").selectOption("3 months");

  // Nothing was entered in the first window since it saved, so it can simply follow.
  await second.getByRole("button", { name: "Save changes" }).click();
  await expect(first.getByLabel("Wait for")).toHaveValue("90");

  // Now something was, and it must neither be lost nor win.
  await first.getByLabel("Who, gift 1").selectOption(vera!.name);
  await second.getByLabel("Wait for").selectOption("1 month");
  await second.getByRole("button", { name: "Save changes" }).click();
  await expect(first.getByText("Your plan has changed since you began")).toBeVisible();
  await expect(first.getByRole("button", { name: "Save changes" })).toBeDisabled();
  await expect(first.getByLabel("Who, gift 1").locator("option:checked")).toHaveText(vera!.name);
  await first.getByRole("button", { name: "Show me the new one" }).click();
  await expect(first.getByLabel("Who, gift 1").locator("option:checked")).toHaveText(hugo!.name);
  await expect(first.getByLabel("Wait for")).toHaveValue("30");

  // Neither does a question that was asked about the old one.
  await first.getByRole("button", { name: "Remove the plan" }).click();
  const question = first.getByRole("alertdialog", { name: "Remove your plan?" });
  await expect(question).toBeVisible();
  await second.getByLabel("Wait for").selectOption("3 months");
  await second.getByRole("button", { name: "Save changes" }).click();
  await expect(second.getByText("Saved. Your plan is on").first()).toBeVisible();
  await question.getByRole("button", { name: "Remove it" }).click();
  await expect(first.getByText("Your plan was changed in another window.", { exact: false }).first()).toBeVisible();
  await expect(first.getByText("Your plan is on.", { exact: false })).toBeVisible();

  // A file that cannot be looked up, or is not hers, must not turn into a gift of everything.
  await second.route("**/api/assets/aaaa-bbbb-cccc-dddd", (route) => route.fulfill({ status: 500, json: { detail: "Out of order" } }));
  await second.goto("/pass-on?file=aaaa-bbbb-cccc-dddd");
  await expect(second.getByRole("alert").filter({ hasText: "Out of order" })).toBeVisible();
  await expect(second.getByLabel("Who, gift 1")).toHaveCount(0);
  await second.unroute("**/api/assets/aaaa-bbbb-cccc-dddd");
  await second.goto("/pass-on?file=aaaa-bbbb-cccc-dddd");
  await expect(second.getByText("You cannot pass this file on.")).toBeVisible();
  await expect(second.getByLabel("Who, gift 1")).toHaveCount(0);
  await accessible(second);
  await second.getByRole("link", { name: "Go on without this file" }).click();
  await expect(second.getByLabel("Who, gift 1")).toBeVisible();
  await first.context().close();
});

test("a file that takes long to read does not push away the cards of another one", async ({ page }) => {
  await page.addInitScript(() => {
    const read = File.prototype.arrayBuffer;
    File.prototype.arrayBuffer = async function (this: File) {
      if (this.name === "slow.txt") await new Promise((go) => ((window as { go?: unknown }).go = go));
      return read.call(this);
    };
  });
  await page.goto("/seal");
  await page.getByRole("button", { name: "Use a sample letter" }).click();
  const slow = { name: "slow.txt", mimeType: "text/plain", buffer: Buffer.from("slow") };
  await page.locator(".seal-part").first().locator("input[type=file]").setInputFiles(slow);
  await page.getByRole("button", { name: "Lock it" }).click();
  await expect(page.getByText("It is locked.")).toBeVisible();
  await page.evaluate(() => (window as unknown as { go: () => void }).go());
  await page.waitForTimeout(300);
  await expect(page.getByText("It is locked.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Save the locked file" })).toHaveAttribute("download", "letter.txt.age");
  await page.getByLabel(/I have the locked file/).check();
});

test("a file is locked, printed, kept, and opened with cards", async ({ page }) => {
  test.slow();
  await page.goto("/seal");
  await accessible(page);
  await page.getByRole("button", { name: "Use a sample letter" }).click();
  await page.getByLabel("How many people get a card?").selectOption("3");
  await page.getByLabel("How many of them must come together?").selectOption("2");
  await page.getByText("Write names on the cards").click();
  await page.getByLabel("Name on card 1").fill("Anna");
  await page.getByRole("button", { name: "Lock it" }).click();
  await expect(page.getByText("It is locked.")).toBeVisible();

  const table = page.locator(".card-table");
  await table.getByRole("button", { name: "Anna" }).click();
  await expect(table.getByRole("status")).toContainText("Still locked");
  await table.getByRole("button", { name: "Card 3" }).click();
  await expect(table.getByRole("status")).toHaveText("Open.");
  await expect(page.getByText("behind the blue tin")).toBeVisible();
  await accessible(page);

  // Leaving or choosing another file would lose the cards, so the page asks. Staying keeps them.
  page.once("dialog", (dialog) => void dialog.dismiss());
  await page.getByRole("link", { name: "How it works" }).click();
  await expect(page).toHaveURL(/\/seal$/);
  const another = { name: "another.txt", mimeType: "text/plain", buffer: Buffer.from("something else") };
  page.once("dialog", (dialog) => void dialog.dismiss());
  await page.locator("section", { hasText: "It is locked." }).locator("input[type=file]").setInputFiles(another);
  await expect(page.getByText("It is locked.")).toBeVisible();

  const saving = page.waitForEvent("download");
  await page.getByRole("link", { name: "Save the locked file" }).click();
  const locked = readFileSync(await (await saving).path());
  expect(locked.toString("latin1")).toMatch(/^age-encryption\.org\/v1\n-> scrypt /);

  await page.emulateMedia({ media: "print" });
  const papers = page.locator(".paper-cards article");
  await expect(papers).toHaveCount(3);
  await expect(papers.first()).toContainText("Card 1 of 3 for Anna");
  await expect(page.getByRole("button", { name: "Print the 3 cards" })).toBeHidden();
  // A sheet for each person, and none that is empty.
  expect((await page.pdf({ preferCSSPageSize: true })).toString("latin1")).toMatch(/\/Count 3\b/);
  const cards = await papers.locator("ol").evaluateAll((lists) => lists.map((list) => [...list.children].map((word) => word.textContent).join(" ")));
  await page.emulateMedia({ media: "screen" });

  await page.getByRole("button", { name: "Keep the locked file in the archive" }).click();
  const kept = page.getByRole("link", { name: "Kept in the archive. Look at it" });
  const asset = await kept.getAttribute("href", { timeout: 30_000 });

  await page.getByLabel("I have the locked file, and all 3 cards on paper").check();

  // Someone else, later, with nothing but what was printed.
  await page.goto("/seal");
  await page.locator("section", { hasText: "Open a locked file" }).locator("input[type=file]").setInputFiles({ name: "letter.txt.age", mimeType: "", buffer: locked });
  const words = page.getByLabel(/The 20 words of/);
  const add = page.getByRole("button", { name: "Add this card" });
  await words.fill(cards[1]!.replace(/^\w+/, "banana"));
  await add.click();
  await expect(page.getByRole("alert")).toContainText("“banana” is not a word");
  await words.fill(cards[1]!);
  await add.click();
  await expect(page.getByText("1 card of 2. Still locked.")).toBeVisible();
  await words.fill(cards[1]!);
  await add.click();
  await expect(page.getByRole("alert")).toContainText("entered card 2 already");
  await words.fill(cards[2]!.toUpperCase());
  await add.click();
  await expect(page.getByText("behind the blue tin")).toBeVisible();

  // A file that looks the same from outside is not open just because the last one was.
  const damaged = Buffer.from(locked);
  damaged[damaged.length - 1]! ^= 1;
  await page.locator("section", { hasText: "Open a locked file" }).locator("input[type=file]").setInputFiles({ name: "letter.txt.age", mimeType: "", buffer: damaged });
  await expect(page.getByText("behind the blue tin")).toBeHidden();
  for (const card of cards.slice(1)) {
    await words.fill(card);
    await add.click();
  }
  await expect(page.getByRole("alert")).toContainText("or this copy is damaged");

  await page.goto(`${asset}?tab=open`);
  for (const card of cards.slice(0, 2)) {
    await page.getByLabel(/The 20 words of/).fill(card);
    await page.getByRole("button", { name: "Add this card" }).click();
  }
  await expect(page.getByText("behind the blue tin")).toBeVisible();
  await accessible(page);
});
