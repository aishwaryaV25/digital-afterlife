import { expect, test } from "./help";

test("the browser checks the ledger for itself", async ({ page }) => {
  await page.goto("/ledger");
  await expect(page.getByText("This browser checked the signatures")).toBeVisible();
  const entry = page.locator(".ledger li").last();
  await entry.locator("summary").click();
  await entry.getByRole("button", { name: /Prove it is in the history/ }).click();
  await expect(entry).toContainText("Part of the history");
  await page.getByRole("button", { name: "Compare with the nodes" }).click();
  await expect(page.getByText(/entries match what 5 nodes hold/)).toBeVisible();
});

test("it raises the alarm when the past is not what it remembers", async ({ page }) => {
  await page.goto("/ledger");
  await expect(page.getByText("This browser checked the signatures")).toBeVisible();
  // The browser now remembers a different past than the vault shows, as if the vault had rewritten it.
  await page.evaluate(() => {
    const memory = JSON.parse(localStorage.getItem("afterlife.trust")!);
    localStorage.setItem("afterlife.trust", JSON.stringify({ ...memory, root: "0".repeat(64) }));
  });
  await page.reload();
  await expect(page.getByRole("heading", { name: "This history does not check out" })).toBeVisible();
  // An entry can be proved to belong to this history. That must not look like good news.
  const entry = page.locator(".ledger li").last();
  await entry.locator("summary").click();
  await entry.getByRole("button", { name: /Prove it is in the history/ }).click();
  await expect(entry).toContainText("belonging to it proves nothing");
  await page.getByRole("button", { name: "Forget the old history" }).click();
  await expect(page.getByText("This browser checked the signatures")).toBeVisible();
});
