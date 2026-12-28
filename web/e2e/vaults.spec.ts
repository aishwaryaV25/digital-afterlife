import { accessible, expect, test } from "./help";

const at = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const vault = (name: string, more: object = {}) => ({
  name,
  started_at: at(90),
  seen_at: at(0),
  leads: false,
  answering: true,
  here: false,
  ...more,
});

// The demonstration has one vault. What several of them answer is tested in test_sharing.py.
test("the Nodes page shows which vaults run the archive, and which one went silent", async ({ page }) => {
  let answer = [vault("vault-1", { leads: true, here: true }), vault("vault-2"), vault("vault-3")];
  await page.route("**/api/vaults", (route) => route.fulfill({ json: answer }));
  await page.goto("/nodes");
  const section = page.getByRole("region", { name: "Who runs this archive" });
  await expect(section.getByRole("row", { name: /vault-1/ })).toContainText("Leads");
  await expect(section.getByRole("row", { name: /vault-1/ })).toContainText("Answered you just now");
  await expect(section.getByRole("row", { name: /vault-2/ })).toContainText("Ready to take over");
  await accessible(page);

  answer = [
    vault("vault-1", { leads: true, answering: false, seen_at: at(1) }),
    vault("vault-2", { here: true }),
    vault("vault-3"),
  ];
  await page.reload();
  const silent = page.getByRole("region", { name: "vault-1 is silent" });
  await expect(silent.getByRole("row", { name: /vault-1/ })).toContainText("None for now");
});

test("a single vault is not worth a table", async ({ page }) => {
  await page.goto("/nodes");
  await expect(page.locator(".nodes")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Who runs this archive" })).toHaveCount(0);
});

test("an upload is repeated by itself if its vault goes away", async ({ page }) => {
  const attempts: (string | undefined)[] = [];
  await page.route("**/api/assets", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    attempts.push(route.request().headers()["idempotency-key"]);
    if (attempts.length > 1) return route.fallback();
    // It was stored, but the vault stopped before it could say so, and the balancer answers instead.
    await route.fetch();
    return route.fulfill({ status: 502, body: "" });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Add files", exact: true }).click();
  const dialog = page.locator(".dialog");
  const file = { name: "handed-over.txt", mimeType: "text/plain", buffer: Buffer.from("handed over") };
  await dialog.locator("input[type=file]").setInputFiles(file);
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page).toHaveURL(/\/asset\//, { timeout: 30_000 });
  expect(attempts).toHaveLength(2);
  expect(attempts[0]).toBeTruthy();
  expect(attempts[1]).toBe(attempts[0]);
  expect((await (await page.request.get("/api/assets?q=handed-over.txt")).json()).total).toBe(1);
});
