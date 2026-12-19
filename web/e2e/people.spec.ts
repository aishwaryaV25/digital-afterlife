import { expect, preserve, test } from "./help";

test("a new person sees only what is shared with them, until they are suspended", async ({ page, browser }) => {
  const name = "Priya Raman";
  const path = await preserve(page, "shared.txt", "For both of us", "A shared note");
  await page.goto("/people");
  await page.getByRole("button", { name: "Add someone" }).click();
  await page.getByLabel("Name").fill(name);
  await page.getByRole("radio", { name: /Reader/ }).check();
  await page.getByRole("button", { name: "Add", exact: true }).click();
  const key = await page.getByLabel("Access key").inputValue();
  expect(key).toMatch(/^dap_/);
  await page.getByRole("button", { name: "I have saved it" }).click();

  const other = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const theirs = await other.newPage();
  await theirs.goto("/sign-in");
  await theirs.getByLabel("Access key").fill(key);
  await theirs.getByRole("button", { name: "Sign in" }).click();
  await expect(theirs.getByRole("heading", { name: "Nothing is kept here yet" })).toBeVisible();
  await expect(theirs.getByRole("button", { name: "Preserve a file" })).toHaveCount(0);
  await expect(theirs.getByRole("link", { name: "People" })).toHaveCount(0);

  await page.goto(`${path}?tab=sharing`);
  await page.getByLabel("Share with").selectOption({ label: name });
  await page.getByRole("button", { name: "Share", exact: true }).click();
  await expect(page.getByRole("button", { name: `Stop sharing with ${name}` })).toBeVisible();
  // Their page is told, without reloading.
  await theirs.getByRole("link", { name: "A shared note" }).click();
  await expect(theirs.getByRole("button", { name: "Withdraw" })).toHaveCount(0);
  await theirs.goto("/ledger");
  await expect(theirs.getByText("Sealed, about something you cannot see").first()).toBeVisible();

  await page.goto("/people");
  await page.getByRole("button", { name: `Suspend ${name}` }).click();
  await expect(page.getByRole("button", { name: `Restore ${name}` })).toBeVisible();
  await theirs.goto("/");
  await expect(theirs).toHaveURL(/welcome/);
  await other.close();
});

test("a tab notices that someone else has signed in next to it", async ({ page, browser }) => {
  const headers = { origin: "http://localhost:8500" };
  const added = await page.request.post("/api/people", { headers, data: { name: "Second tab", role: "reader" } });
  const { key } = await added.json();
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  expect((await context.request.post("/api/session/demo", { headers })).ok()).toBe(true);
  const tab = await context.newPage();
  await tab.goto("/nodes");
  await expect(tab.getByRole("button", { name: /Demo curator/ })).toBeVisible();

  // What another tab does when its user signs out and the next person signs in.
  await context.request.delete("/api/session", { headers });
  await context.request.post("/api/session", { headers, data: { key } });
  // The page may have noticed by itself and be loading again, and then this fails. What it shows is what counts.
  await tab.evaluate(() => window.dispatchEvent(new Event("focus"))).catch(() => undefined);
  await expect(tab.getByRole("button", { name: /Second tab/ })).toBeVisible();
  await expect(tab.getByRole("button", { name: /Demo curator/ })).toHaveCount(0);
  await context.close();
});
