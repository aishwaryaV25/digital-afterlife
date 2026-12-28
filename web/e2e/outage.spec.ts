import { expect, test } from "./help";

test("files stay readable while nodes are down, and the nodes catch up afterwards", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Keeper's log, January 1911" }).click();
  const path = new URL(page.url()).pathname;
  await page.getByRole("tab", { name: "Copies" }).click();
  await expect(page.locator(".copy")).toHaveCount(3);
  const homes = await page.locator(".copy strong").allTextContents();

  for (const node of homes.slice(0, 2)) {
    await page.goto("/nodes");
    await page.getByRole("button", { name: `Take offline ${node.toLowerCase()}` }).click();
    await expect(page.getByRole("button", { name: `Bring back ${node.toLowerCase()}` })).toBeVisible();
    await expect(page.getByText(`${node} is offline`)).toBeVisible();
  }
  await expect(page.getByRole("heading", { level: 1 })).toContainText("are not answering");
  await page.goto(`${path}?tab=copies`);
  await expect(page.locator(".lane.unreachable")).toHaveCount(2);
  await expect(page.getByText("The file can still be read in full.")).toBeVisible();
  const content = await page.request.get(`/api${path.replace("asset", "assets")}/versions/3/content`);
  expect(content.headers()["x-served-from"]).toBe(homes[2]!.replace("Computer ", "node-"));
  expect(await content.text()).toContain("Wind");

  await page.goto("/nodes");
  for (const node of homes.slice(0, 2)) await page.getByRole("button", { name: `Bring back ${node.toLowerCase()}` }).click();
  await expect(page.getByRole("heading", { name: "All 5 computers are working" })).toBeVisible();
  await page.getByRole("button", { name: "Check every copy now" }).click();
  await expect(page.getByText(/Read back \d+ copies/)).toBeVisible();
});
