import { SESSION } from "../playwright.config";
import { expect, test } from "./help";

test("the front door", async ({ page }) => {
  await page.goto("/ledger");
  await expect(page).toHaveURL(/sign-in\?next=%2Fledger/);
  await page.getByRole("button", { name: "Use an access key" }).click();
  await page.getByLabel("Access key", { exact: true }).fill("dap_not-a-key");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("not recognised");

  await page.getByRole("button", { name: "Look inside the demo" }).click();
  await expect(page, "it goes on to where the visitor was heading").toHaveURL(/\/ledger$/);
  await page.getByRole("link", { name: "Files" }).click();
  await expect(page.getByRole("link", { name: "Harbour website, opening animation" })).toBeVisible({ timeout: 30_000 });
  await page.context().storageState({ path: SESSION });
});
