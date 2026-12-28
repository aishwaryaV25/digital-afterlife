import { accessible, expect, test } from "./help";

const LOG = "Keeper's log, January 1911";
const SOFTWARE = "Tide table program";

// Where each screen is, and what shows that it has loaded.
const SCREENS: [name: string, path: string, ready: string, asset?: string][] = [
  ["the files", "/", ".gallery"],
  ["an asset", "?tab=copies", ".copies", LOG],
  ["its history", "?tab=history", ".events", LOG],
  ["its versions", "?tab=versions", ".diff", LOG],
  ["its sharing", "?tab=sharing", ".tab-panel .people", LOG],
  ["its environment", "?tab=environment", ".tab-panel .table", SOFTWARE],
  ["its preview", "?tab=preview", ".tab-panel .command", LOG],
  ["the map", "/map", ".map"],
  ["the nodes", "/nodes", ".nodes"],
  ["the ledger", "/ledger", ".seal"],
  ["the measurements", "/measurements", ".plots"],
  ["the people", "/people", ".table"],
  ["a missing page", "/nowhere", "h1"],
];

for (const [name, path, ready, asset] of SCREENS) {
  test(`${name}: accessible in light and dark, and fits every width`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    if (asset) {
      await page.goto("/");
      await page.goto((await page.getByRole("link", { name: asset }).getAttribute("href")) + path);
    } else await page.goto(path);
    await expect(page.locator(ready).first()).toBeVisible();
    // What is folded away must fit as well.
    for (const summary of await page.locator(".more > summary").all()) await summary.click();
    await accessible(page);
    await page.emulateMedia({ colorScheme: "dark" });
    await accessible(page);
    for (const width of [320, 375, 768, 1024, 1920]) {
      await page.setViewportSize({ width, height: 800 });
      // Until it is drawn again, some sizes are still those of the last width.
      await page.evaluate(() => new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(drawn))));
      // Nothing may be cut off at the edge, except inside something that scrolls by itself.
      const spills = await page.evaluate(() => {
        const edge = document.documentElement.clientWidth + 1;
        const scrolls = (element: Element | null): boolean =>
          element !== null && (/auto|scroll/.test(getComputedStyle(element).overflowX) || scrolls(element.parentElement));
        return [...document.querySelectorAll("main *")]
          .filter((element) => element.getBoundingClientRect().right > edge && !scrolls(element.parentElement))
          .map((element) => `${element.tagName}.${element.className} ${element.textContent?.slice(0, 40)}`);
      });
      expect(spills, `at ${width}`).toEqual([]);
    }
  });
}

test("dialogs and menus are accessible", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await page.getByRole("button", { name: "Add files", exact: true }).click();
  await expect(page.locator(".dialog")).toBeVisible();
  await accessible(page);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /Demo curator/ }).click();
  await expect(page.getByRole("menu")).toBeVisible();
  // An open menu belongs to its button and not to a part of the page.
  await accessible(page, "region");
});

test("the keyboard reaches everything, and the theme is remembered", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".gallery")).toBeVisible();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Shift+Tab");
  await page.getByRole("link", { name: "Skip to content" }).focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Add files", exact: true })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator(".dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Add files", exact: true })).toBeFocused();

  await page.getByRole("button", { name: /Demo curator/ }).focus();
  await page.keyboard.press("Enter");
  await page.getByRole("menuitemradio", { name: /Dark/ }).focus();
  await page.keyboard.press("Enter");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("files show what is in them, or a list for those who prefer one", async ({ page }) => {
  await page.goto("/");
  // A cover is fetched when somebody scrolls near it.
  const cover = async (title: string) => {
    const place = page.locator(".file", { hasText: title }).locator(".cover");
    await place.scrollIntoViewIfNeeded();
    return place;
  };
  await expect((await cover("Lighthouse at dusk")).locator("img")).toBeVisible();
  await expect(await cover(LOG)).toContainText("LANTERN HARBOUR");
  await expect((await cover("Fog signal")).locator(".cover-sound i")).toHaveCount(56);
  await expect((await cover("Tide gauge readings")).locator("polyline")).toBeVisible();
  await expect((await cover(SOFTWARE)).locator(".bands")).toBeVisible();
  await accessible(page);

  await page.getByRole("button", { name: "List" }).click();
  await expect(page.getByRole("row", { name: /Lighthouse at dusk/ })).toContainText("PNG picture");
  await accessible(page);
  await page.reload();
  await expect(page.getByRole("button", { name: "List" })).toHaveAttribute("aria-pressed", "true");
});

test("the life of a file can be played again, step by step", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Lighthouse at dusk" }).click();
  await page.getByRole("tab", { name: "History" }).click();
  const time = page.getByRole("region", { name: "Time machine" });
  const moment = time.getByRole("slider");
  await expect(time).toContainText("was restored from");
  await moment.press("Home");
  await expect(time).toContainText("File added");
  await moment.press("ArrowRight");
  await moment.press("ArrowRight");
  await expect(time).toContainText("Test: one bit changed");
  await expect(time.getByRole("listitem").filter({ hasText: "Damaged" })).toHaveCount(1);
  await time.getByRole("button", { name: "Play its life" }).click();
  await expect(time).toContainText("was restored from");
  await expect(time.getByRole("button", { name: "Play its life" })).toBeVisible();
  await expect(time.getByRole("listitem").filter({ hasText: "Damaged" })).toHaveCount(0);
});
