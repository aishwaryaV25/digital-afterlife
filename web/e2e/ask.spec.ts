import { accessible, expect, preserve, test } from "./help";

test("a question finds files, shows how it was understood, and can be put right", async ({ page }) => {
  await preserve(page, "budget.csv", "item,cost\nboat,20\n", "Boat budget");
  await preserve(page, "boat.txt", "A letter about the boat", "Boat letter");
  await page.goto("/");
  const box = page.getByRole("searchbox");
  await box.fill("my spreadsheets about the boat from this month");
  await page.getByRole("button", { name: "Ask", exact: true }).click();

  const understood = page.getByRole("region", { name: "What is looked for" });
  await expect(understood).toContainText("Tables from you, added from");
  await expect(understood).toContainText("with “boat”");
  await expect(understood).toContainText("Simple rules for English read your question");
  await expect(page.locator(".file .title")).toHaveText(["Boat budget"]);
  await expect(box, "the question stays").toHaveValue("my spreadsheets about the boat from this month");

  await understood.getByText("Change it").click();
  await accessible(page);
  await understood.getByLabel("Kind").selectOption({ label: "Documents" });
  await understood.getByRole("button", { name: "Search" }).click();
  await expect(understood).toContainText("Documents from you");
  await expect(page.locator(".file .title")).toHaveText(["Boat letter"]);

  // It is all in the address, so it survives this.
  await page.reload();
  await expect(understood).toContainText("Documents from you");
  await expect(page.locator(".file .title")).toHaveText(["Boat letter"]);

  await box.fill("boat");
  await expect(understood, "typing looks for words again").toBeHidden();
  await expect(page.locator(".file")).toHaveCount(2);
});

test("an answer that comes too late is ignored", async ({ page }) => {
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route("**/api/ask", async (route) => {
    await held;
    await route.continue();
  });
  await page.goto("/");
  const box = page.getByRole("searchbox");
  await box.fill("sound recordings");
  await box.press("Enter");
  await expect(page.getByText("Reading your question")).toBeVisible();
  await box.fill("lighthouse");
  await expect(page.locator(".file .title")).toHaveText(["Lighthouse at dusk"]);
  const late = page.waitForResponse("**/api/ask");
  answer();
  await late;
  await page.waitForTimeout(500);
  await expect(box).toHaveValue("lighthouse");
  await expect(page.locator(".file .title")).toHaveText(["Lighthouse at dusk"]);
});
