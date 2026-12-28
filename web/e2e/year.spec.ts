import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

import type { Page } from "@playwright/test";

import { accessible, expect, test } from "./help";

test.use({
  storageState: { cookies: [], origins: [] },
  permissions: ["microphone"],
  launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] },
});

test.beforeEach(({ page }) => page.clock.setFixedTime(new Date("2026-12-28T10:00:00")));

const dot = (page: Page, name: string) => page.getByRole("button", { name: new RegExp(`^${name},`) });

test("a day lights up more with words, a photo and a voice, and is still there tomorrow", async ({ page }) => {
  const sent: string[] = [];
  page.on("request", (request) => request.method() !== "GET" && sent.push(request.url()));
  await page.goto("/welcome");
  await page.getByRole("region", { name: "Start with something small, today" }).getByRole("link", { name: /Light up your year/ }).click();
  const day = page.getByRole("region", { name: "Today" });
  const today = dot(page, "December 28, 2026");
  await expect(today).toHaveAccessibleName("December 28, 2026, nothing yet");
  await expect(dot(page, "December 29, 2026")).toBeDisabled();
  await day.getByRole("textbox").fill("Rain on the roof.");
  await expect(today).toHaveClass(/one/);
  await day.getByLabel("Add a photo").setInputFiles("public/demo.jpg");
  await expect(today).toHaveClass(/two/);
  await day.getByRole("button", { name: "Record a voice" }).click();
  await expect(day.getByRole("button", { name: /Stop, 0:0[1-9]/ })).toBeVisible();
  await day.getByRole("button", { name: /Stop/ }).click();
  await expect(today).toHaveAccessibleName("December 28, 2026, words, a photo, a voice");
  await expect.poll(() => day.locator("audio").evaluate((sound: HTMLAudioElement) => sound.duration)).toBeGreaterThan(0.5);

  await page.clock.setFixedTime(new Date("2026-12-29T10:00:00"));
  await page.reload();
  await expect(today).toHaveClass(/three/);
  await expect(page.getByRole("region", { name: "Today" }).getByRole("textbox")).toHaveValue("");
  await today.click();
  await expect(page.getByRole("region", { name: "December 28, 2026" }).getByRole("textbox")).toHaveValue("Rain on the roof.");
  expect(sent).toEqual([]);
});

test("on a phone, tapping a dot shows its day", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/year");
  const heading = page.locator("#day-title");
  await dot(page, "January 5, 2026").click();
  await expect(heading).toHaveText("January 5, 2026");
  await expect(heading).toBeInViewport();
  await page.evaluate(() => scrollTo(0, 0));
  await page.getByRole("button", { name: "Write about today" }).click();
  await expect(heading).toHaveText("Today");
  await expect(heading).toBeInViewport();
});

test("a year becomes a film to save, a sky and a picture", async ({ page }, info) => {
  test.slow();
  await page.goto("/year");
  // Without a day of one's own there is an example, which says so.
  await page.getByRole("button", { name: "Watch an example year" }).click();
  const sample = page.getByRole("dialog", { name: "An example of a film" });
  await expect(sample).toContainText("An example with invented days.");
  await accessible(page);
  await page.keyboard.press("Escape");
  await expect(sample).toHaveCount(0);

  const day = page.getByRole("region", { name: "Today" });
  await day.getByRole("textbox").fill("Rain on the roof.");
  await day.getByLabel("Add a photo").setInputFiles("public/demo.jpg");
  await dot(page, "March 3, 2026").click();
  await page.getByRole("region", { name: "March 3, 2026" }).getByRole("textbox").fill("The first swim.");

  await page.getByRole("button", { name: "See it as a sky" }).click();
  const sky = page.getByRole("dialog", { name: "The sky of 2026" });
  await sky.getByRole("button", { name: "Later" }).click();
  await expect(sky.getByRole("status")).toContainText("The first swim.");
  await sky.getByRole("button", { name: "Later" }).click();
  await expect(sky.getByRole("status")).toContainText("Rain on the roof.");
  await accessible(page);
  await sky.getByRole("button", { name: "Open this day" }).click();
  await expect(page.locator("#day-title")).toHaveText("Today");

  const picture = page.waitForEvent("download");
  await page.getByRole("button", { name: "Share the dots" }).click();
  expect((await picture).suggestedFilename()).toBe("My year 2026.png");

  await page.getByRole("button", { name: "Play my year" }).click();
  const film = page.getByRole("dialog", { name: "The film of 2026" });
  await expect(film.getByText("March 3, 2026. The first swim.")).toBeAttached({ timeout: 20_000 });
  await expect(film.getByText("December 28, 2026. Rain on the roof.")).toBeAttached({ timeout: 20_000 });
  const save = film.getByRole("link", { name: "Save the film" });
  await expect(save).toBeVisible({ timeout: 30_000 });
  const download = page.waitForEvent("download");
  await save.click();
  expect((await download).suggestedFilename()).toMatch(/^My year 2026\.(mp4|webm)$/);
  const saved = info.outputPath("film");
  await (await download).saveAs(saved);
  expect(readFileSync(saved).length).toBeGreaterThan(50_000);
  // It is a film that plays, and as large as it was drawn.
  const size = await save.evaluate(async (link: HTMLAnchorElement) => {
    const video = document.createElement("video");
    video.src = link.href;
    await new Promise((resolve, reject) => {
      video.onloadeddata = resolve;
      video.onerror = () => reject(video.error!);
    });
    return [video.videoWidth, video.videoHeight];
  });
  expect(size).toEqual([720, 1280]);
});

test("a book holds the whole year, opens by itself and brings everything back", async ({ page, context }, info) => {
  test.slow();
  await page.goto("/year");
  await page.getByRole("region", { name: "Today" }).getByRole("textbox").fill('She said "no" & <b>meant</b> it.\n\nThen we ate.');
  await page.getByLabel("Add a photo").setInputFiles("public/demo.jpg");
  await expect(page.getByAltText("Your photo of December 28, 2026")).toBeVisible();
  // The arrow keys walk through the days.
  await dot(page, "December 28, 2026").focus();
  await page.keyboard.press("ArrowUp");
  await expect(dot(page, "December 27, 2026")).toBeFocused();
  await page.getByRole("region", { name: "December 27, 2026" }).getByRole("textbox").fill("The day before.");
  await expect(page.locator(".year-top dd")).toHaveText(["2", "2", "2"]);
  const book = page.getByRole("region", { name: "Your year as a book" });
  await expect(book.getByRole("status")).toHaveText("2 days are not in a saved book yet.");
  await accessible(page);
  const download = page.waitForEvent("download");
  await book.getByRole("button", { name: "Save the book of 2026" }).click();
  expect((await download).suggestedFilename()).toBe("My year 2026.html");
  const saved = info.outputPath("book.html");
  await (await download).saveAs(saved);
  await expect(book.getByRole("status")).toHaveText("Every day is in the book you saved last.");
  expect(readFileSync(saved, "utf8")).not.toContain("<script");

  const alone = await context.newPage();
  await alone.goto(pathToFileURL(saved).href);
  await expect(alone.getByRole("heading", { level: 2 })).toHaveText(["December 27, 2026", "December 28, 2026"]);
  await expect(alone.getByText('She said "no" & <b>meant</b> it.')).toBeVisible();
  await expect(alone.locator("svg a")).toHaveCount(2);
  expect(await alone.locator("img").evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(100);
  await accessible(alone);
  await alone.close();

  await page.getByRole("button", { name: "Delete everything here" }).click();
  await page.getByRole("button", { name: "Yes, delete 2 days for ever" }).click();
  await expect(page.locator(".year-top dd")).toHaveText(["0", "0", "0"]);
  await page.reload();
  await page.getByRole("region", { name: "Today" }).getByRole("textbox").fill("Something new.");
  const back = page.getByRole("region", { name: "Bring a book back" });
  await back.getByLabel("Choose a saved book").setInputFiles({ name: "x.html", mimeType: "text/html", buffer: Buffer.from("<p>no") });
  await expect(page.getByRole("alert")).toHaveText("x.html is not a book that was saved here.");
  await back.getByLabel("Choose a saved book").setInputFiles(saved);
  await expect(back.getByRole("status")).toHaveText("1 day came back. 1 day had something already and stayed as before.");
  await expect(page.getByRole("region", { name: "Today" }).getByRole("textbox")).toHaveValue("Something new.");
  await expect(page.getByRole("alert")).toHaveCount(0);

  await page.getByRole("button", { name: "Yes, delete" }).or(page.getByRole("button", { name: "Delete everything here" })).click();
  await page.getByRole("button", { name: /Yes, delete/ }).click();
  await back.getByLabel("Choose a saved book").setInputFiles(saved);
  await expect(page.getByRole("region", { name: "Today" }).getByRole("textbox")).toHaveValue('She said "no" & <b>meant</b> it.\n\nThen we ate.');
  await expect(page.getByAltText("Your photo of December 28, 2026")).toBeVisible();
});

test("the same day comes back from another year, and a memory page lights up today", async ({ page }) => {
  await page.goto("/year");
  await page.getByRole("button", { name: "The year before" }).click();
  await dot(page, "December 28, 2025").click();
  await page.getByRole("region", { name: "December 28, 2025" }).getByRole("textbox").fill("We were at the sea.");
  await page.getByRole("button", { name: "The year after" }).click();
  await page.getByRole("button", { name: "2025 We were at the sea." }).click();
  await expect(page.getByRole("heading", { name: "December 28, 2025" })).toBeVisible();

  await page.goto("/memory");
  await page.getByLabel("What is it about?").fill("Nani’s kitchen");
  await page.getByLabel("Add photos").setInputFiles("public/demo.jpg");
  await page.getByRole("button", { name: "Light up today with it" }).click();
  await page.getByRole("link", { name: "See your year" }).click();
  await expect(dot(page, "December 28, 2026")).toHaveAccessibleName("December 28, 2026, words, a photo");
  await expect(page.getByRole("region", { name: "Today" }).getByRole("textbox")).toHaveValue("Nani’s kitchen");
});
