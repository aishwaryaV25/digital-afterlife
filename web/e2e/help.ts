import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";

export { expect };

/** Every test also fails if the page logged an error, broke the content policy or threw. */
export const test = base.extend<{ quiet: undefined }>({
  quiet: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("pageerror", (error) => problems.push(error.message));
      page.on("console", (message) => {
        // A refusal is often what a test is about. The browser logs each one.
        if (message.type() === "error" && !message.text().startsWith("Failed to load resource")) {
          problems.push(message.text());
        }
      });
      await use(undefined);
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});

export async function preserve(page: Page, name: string, content: string, title: string): Promise<string> {
  await page.goto("/");
  await page.getByRole("button", { name: "Add files", exact: true }).click();
  const dialog = page.locator(".dialog");
  await dialog.locator("input[type=file]").setInputFiles({ name, mimeType: "text/plain", buffer: Buffer.from(content) });
  await dialog.getByLabel("Title").fill(title);
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  // Sending it, storing it on several nodes and opening its page takes a while on a busy computer.
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible({ timeout: 30_000 });
  return new URL(page.url()).pathname;
}

export async function accessible(page: Page, ...except: string[]): Promise<void> {
  // Colours are judged once everything has finished fading in. Asked again and again, because waiting for one animation
  // never ends if what it moves has left the page. What moves for ever, such as a placeholder, does not count.
  await page.waitForFunction(() =>
    document
      .getAnimations()
      .every(({ playState, effect }) => playState !== "running" || effect?.getComputedTiming().endTime === Infinity),
  );
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"])
    .disableRules(except)
    .analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => `${node.target} ${node.failureSummary}`)])).toEqual([]);
}
