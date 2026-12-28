import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./help";

/** One from the middle, by its number. Other tests add entries meanwhile, which moves all of them down. */
async function someEntry(page: Page): Promise<Locator> {
  const number = await page.locator(".ledger .seq").nth(20).innerText();
  return page.locator(".ledger li").filter({ has: page.locator(".seq").getByText(number, { exact: true }) });
}

test("the browser checks the ledger for itself", async ({ page }) => {
  await page.goto("/ledger");
  await expect(page.getByText("This browser checked the signatures")).toBeVisible();
  const entry = await someEntry(page);
  await entry.locator("summary").click();
  await entry.getByRole("button", { name: /Prove it is in the history/ }).click();
  await expect(entry).toContainText("Part of the history");
  await page.getByRole("button", { name: "Compare with the computers" }).click();
  await expect(page.getByText(/entries match what 5 computers hold/)).toBeVisible();
});

test("it raises the alarm when the past is not what it remembers", async ({ page }) => {
  await page.goto("/ledger");
  await expect(page.getByText("This browser checked the signatures")).toBeVisible();
  // The browser now remembers a different past than the vault shows, as if the vault had rewritten it. Done on
  // another page, because this one checks each new entry, and could write down the true past a moment later.
  await page.goto("/keep");
  await page.evaluate(() => {
    const memory = JSON.parse(localStorage.getItem("afterlife.trust")!);
    localStorage.setItem("afterlife.trust", JSON.stringify({ ...memory, root: "0".repeat(64) }));
  });
  await page.goto("/ledger");
  await expect(page.getByRole("heading", { name: "This history does not check out" })).toBeVisible();
  // An entry can be proved to belong to this history. That must not look like good news.
  const entry = await someEntry(page);
  await entry.locator("summary").click();
  await entry.getByRole("button", { name: /Prove it is in the history/ }).click();
  await expect(entry).toContainText("belonging to it proves nothing");
  await page.getByRole("button", { name: "Forget the old history" }).click();
  await expect(page.getByText("This browser checked the signatures")).toBeVisible();
});
