import { readFile } from "node:fs/promises";

import { expect, preserve, test } from "./help";

test("a file goes in, can be found, and comes out unchanged", async ({ page }) => {
  await preserve(page, "letter.txt", "Dear future reader", "Letter to the future");
  // What is inside comes first.
  await expect(page.locator(".tab-panel")).toContainText("Dear future reader");
  await page.getByRole("tab", { name: "Copies" }).click();
  await expect(page.getByText("Every copy matches the original.")).toBeVisible();
  await page.getByText("Technical details").click();
  await expect(page.getByText("Yes, on arrival")).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download", exact: true }).click();
  expect(await readFile(await (await download).path(), "utf8")).toBe("Dear future reader");

  await page.getByRole("link", { name: "All files" }).click();
  await page.getByRole("searchbox").fill("future letter");
  await expect(page).toHaveURL(/q=future/);
  await expect(page.locator(".file")).toHaveCount(1);
  await page.getByRole("searchbox").fill("nothing like this");
  await expect(page.getByText("No file matches")).toBeVisible();
});

test("damage is found and repaired, and both are on the record", async ({ page }) => {
  await preserve(page, "fragile.txt", "Handle with care", "Something fragile");
  await page.getByRole("tab", { name: "Copies" }).click();
  const rows = page.locator(".copy");
  const broken = rows.first();
  const node = (await broken.locator("strong").textContent())!.toLowerCase();
  await broken.getByRole("button", { name: /Practise damage/ }).click();
  await page.getByRole("menuitem", { name: "Change one bit" }).click();
  await expect(page.getByText(`One bit changed on ${node}`)).toBeVisible();
  await page.getByRole("button", { name: "Check every copy" }).click();
  await expect(broken).toContainText("Damaged");
  await expect(page.getByText(/did not match|does not match/)).toBeVisible();
  // Either the person repairs it, or the vault gets there first.
  const repair = page.getByRole("button", { name: "Repair now" });
  if (await repair.isVisible()) await repair.click({ timeout: 1000 }).catch(() => {});
  await expect(page.getByText("Every copy matches the original.")).toBeVisible({ timeout: 20_000 });

  await page.getByRole("tab", { name: "History" }).click();
  await expect(page.locator(".events").getByText(`The copy on ${node} no longer matches`)).toBeVisible();
  await expect(page.locator(".events").getByText(new RegExp(`The copy on ${node} was restored from computer \\d`))).toBeVisible();
});

test("a new version leaves the old one alone and shows what changed", async ({ page }) => {
  await preserve(page, "poem.txt", "Roses are red\nViolets are blue\n", "A poem");
  await page.getByRole("button", { name: "New version" }).click();
  const dialog = page.locator(".dialog");
  const buffer = Buffer.from("Roses are red\nViolets are violet\n");
  await dialog.locator("input[type=file]").setInputFiles({ name: "poem.txt", mimeType: "text/plain", buffer });
  await dialog.getByLabel("What changed").fill("Corrected a colour");
  await dialog.getByRole("button", { name: "Add this version" }).click();
  await expect(dialog).toBeHidden();

  await page.getByRole("tab", { name: "Versions" }).click();
  await expect(page.locator(".diff .removed")).toContainText("Violets are blue");
  await expect(page.locator(".diff .added")).toContainText("Violets are violet");
  await page.getByRole("link", { name: "Version 1", exact: true }).click();
  await expect(page.getByText("You are looking at version 1.")).toBeVisible();
  await page.getByRole("link", { name: "Go to the current version" }).click();
  await expect(page.getByText("You are looking at version 1.")).toBeHidden();
});

test("archived software is rebuilt and proves that it still runs", async ({ page }) => {
  // Making a fresh copy of Python can take a while on a busy computer.
  test.setTimeout(150_000);
  await page.goto("/");
  await page.getByRole("link", { name: "Tide table program" }).click();
  await page.getByRole("tab", { name: "Environment" }).click();
  await expect(page.getByRole("cell", { name: "tabulate" })).toBeVisible();
  await page.getByRole("button", { name: /Rebuild/ }).click();
  await expect(page.getByText("It still works, and printed exactly what it should")).toBeVisible({ timeout: 120_000 });
  await expect(page.locator(".steps li")).toHaveCount(8);
  await expect(page.locator(".attempt pre")).toContainText(/\d/);
});

test("a capsule and the other exports can be downloaded", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Tide table program" }).click();
  for (const [name, file] of [
    ["Everything, as one zip", /\.zip$/],
    ["Preservation manifest", /\.json$/],
    ["List of components", /\.json$/],
  ] as const) {
    await page.getByRole("button", { name: "Export" }).click();
    const download = page.waitForEvent("download");
    await page.getByRole("menuitem", { name }).click();
    expect((await download).suggestedFilename()).toMatch(file);
  }
  await page.getByRole("button", { name: "Export" }).click();
  const tab = page.waitForEvent("popup");
  await page.getByRole("menuitem", { name: "Report" }).click();
  await expect((await tab).getByRole("heading", { level: 1 })).toContainText("Tide table program");
});

test("withdrawing deletes the content and keeps the record", async ({ page }) => {
  const path = await preserve(page, "regret.txt", "Better forgotten", "A regret");
  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("alertdialog")).toBeHidden();
  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Delete for good" }).click();
  await expect(page.getByRole("heading", { name: "Deleted file" })).toBeVisible();
  await expect(page.locator(".events").getByText("File deleted from every computer")).toBeVisible();
  const gone = await page.request.get(`/api${path.replace("asset", "assets")}/versions/1/content`);
  expect(gone.status()).toBe(410);
});

test("an upload that cannot work says why", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Add files", exact: true }).click();
  const dialog = page.locator(".dialog");
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText("Choose a file first");
  await dialog
    .locator("input[type=file]")
    .setInputFiles({ name: "empty.txt", mimeType: "text/plain", buffer: Buffer.alloc(0) });
  await expect(dialog.getByRole("alert")).toContainText("This file is empty");
});
