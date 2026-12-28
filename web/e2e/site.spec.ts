import { execFileSync } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

import type { Page } from "@playwright/test";

import { python } from "../playwright.config";
import { accessible, expect, test } from "./help";

const NOBODY = { storageState: { cookies: [], origins: [] } };

test.describe("a visitor", () => {
  test.use(NOBODY);

  test("sees what the site is, and can open the demonstration from there", async ({ page }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/welcome$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("even when computers break");
    await page.getByRole("link", { name: "How it works" }).click();
    await expect(page.getByRole("heading", { name: "One file becomes three" })).toBeInViewport();
    await page.getByRole("button", { name: "Look inside the demo" }).first().click();
    await expect(page.getByRole("button", { name: "Add files", exact: true })).toBeVisible();
    await page.goto("/welcome");
    await expect(page.getByRole("link", { name: "Go to the files" }).first()).toBeVisible();
  });

  test("who signed out in another tab does not see the files flash by", async ({ page, baseURL }) => {
    await page.goto("/welcome");
    await page.getByRole("button", { name: "Look inside the demo" }).first().click();
    await expect(page.getByRole("link", { name: "Harbour website, opening animation" })).toBeVisible();
    await page.goBack();
    const back = page.getByRole("link", { name: "Go to the files" }).first();
    await expect(back).toBeVisible();
    await page.request.delete("/api/session", { headers: { origin: baseURL! } });
    await page.evaluate(() => {
      const seen = window as unknown as { files: boolean };
      seen.files = false;
      new MutationObserver(() => {
        seen.files ||= document.body.innerText.includes("Harbour website");
      }).observe(document.body, { childList: true, subtree: true });
    });
    await back.click();
    await expect(page.getByRole("button", { name: "Look inside the demo" }).first()).toBeVisible();
    // Still the same page, so it is not just that the observer is gone.
    expect(await page.evaluate(() => (window as unknown as { files?: boolean }).files)).toBe(false);
  });

  test("destroys computers with a file of their own, which stays on their device", async ({ page }) => {
    await page.goto("/welcome");
    await page.getByRole("link", { name: "Try it with your own file" }).first().click();
    const sent: string[] = [];
    page.on("request", (request) => request.method() !== "GET" && sent.push(request.url()));
    const words = "Grandmother's recipes, all of them.";
    await page.locator("input[type=file]").setInputFiles({ name: "recipes.txt", mimeType: "text/plain", buffer: Buffer.from(words) });
    const outcome = page.locator(".outcome");
    for (const computer of [1, 3]) await page.getByRole("button", { name: `Destroy computer ${computer}` }).click();
    await expect(outcome).toContainText("Your file survived");
    await expect(outcome).toContainText(words);
    await expect(outcome).toContainText("Exactly the same as your original");
    await accessible(page);
    await fits(page);
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: "Download the rebuilt file" }).click();
    expect((await download).suggestedFilename()).toBe("recipes.txt");

    await page.getByRole("button", { name: "Destroy computer 5" }).click();
    await expect(outcome).toContainText("Your file is gone");
    await expect(outcome).not.toContainText(words);
    await page.getByRole("button", { name: "Bring back computer 1" }).click();
    await expect(outcome).toContainText(words);
    expect(sent).toEqual([]);
  });

  for (const computer of ["with a graphics card", "without a graphics card", "with a browser that cannot draw in 3D"]) {
    test(`destroys computers on the front page, ${computer}`, async ({ page }) => {
      if (computer === "with a graphics card") {
        // These tests run without one, so the page is told that there is. Asked for less motion, it draws only
        // what changes, which the processor can do in time.
        await page.emulateMedia({ reducedMotion: "reduce" });
        await page.addInitScript(() => {
          const ask = WebGL2RenderingContext.prototype.getParameter;
          WebGL2RenderingContext.prototype.getParameter = function (name: number) {
            return name === 0x9246 ? "A graphics card" : (ask.call(this, name) as unknown);
          };
        });
      }
      if (computer === "with a browser that cannot draw in 3D") {
        await page.addInitScript(() => {
          HTMLCanvasElement.prototype.getContext = () => null;
        });
      }
      await page.goto("/welcome");
      const five = page.locator(".five");
      await expect(page.locator(".story canvas")).toHaveCount(computer === "with a graphics card" ? 1 : 0);
      const says = five.getByRole("status");
      // Some messages are short. All are written down, because a slow computer would look too late.
      await says.evaluate((status) => {
        const said: string[] = [];
        new MutationObserver(() => said.push(status.textContent)).observe(status, { childList: true, characterData: true, subtree: true });
        Object.assign(window, { said });
      });
      await five.getByRole("button", { name: "Destroy computer 1" }).click();
      await expect(says).toContainText("three good copies again");
      expect(await page.evaluate(() => (window as unknown as { said: string[] }).said)).toEqual([
        "Two good copies are left. A new one is being made.",
        "The picture is safe. A new copy is on its way to computer 2.",
        "The picture is safe, with three good copies again.",
      ]);
      await expect(five.getByRole("button", { name: "Destroy computer 2" })).toContainText("Has a copy");

      // Faster than anything could be repaired.
      await five.getByRole("list").evaluate((list) => {
        for (const at of [1, 2, 4]) list.querySelectorAll("button")[at]!.click();
      });
      await expect(says).toContainText("The picture is gone");
      await accessible(page);
      await five.getByRole("button", { name: "Start again" }).click();
      await expect(says).toContainText("Destroy one");
    });
  }

  test("saves the pieces of a file, and brings it back from three of them", async ({ page }, info) => {
    await page.goto("/welcome");
    await page.getByText("Important papers").click();
    await expect(page.getByText("Take a clear photo of each page")).toBeVisible();
    await page.getByRole("link", { name: "Keep one file now" }).click();
    const sent: string[] = [];
    page.on("request", (request) => request.method() !== "GET" && sent.push(request.url()));
    const keep = page.getByRole("region", { name: "Keep a file" });
    const back = page.getByRole("region", { name: "Bring a file back" });
    const words = "Grandmother's recipes, all of them.";
    await keep.locator("input").setInputFiles({ name: "recipes.txt", mimeType: "text/plain", buffer: Buffer.from(words) });
    const saved: string[] = [];
    for (const place of ["A USB stick", "Someone in your family", "A friend in another town"]) {
      const download = page.waitForEvent("download");
      await keep.getByRole("link", { name: `Save ${place}` }).click();
      const path = info.outputPath((await download).suggestedFilename());
      await (await download).saveAs(path);
      saved.push(path);
    }
    await expect(keep.getByRole("link", { name: "Saved Someone in your family" })).toBeVisible();

    const damaged = readFileSync(saved[0]!);
    damaged[damaged.length - 1]! ^= 1;
    await back.locator("input").setInputFiles([
      { name: "damaged", mimeType: "", buffer: damaged },
      { name: "holiday.txt", mimeType: "", buffer: Buffer.from("Something else") },
    ]);
    await expect(back).toContainText("damaged is damaged, so it is not used");
    await expect(back).toContainText("holiday.txt is not one of the pieces");
    await back.locator("input").setInputFiles(saved.slice(0, 2));
    await expect(back.getByRole("status")).toHaveText("Pieces you have: 2, 4. Still needed: 1.");
    await back.locator("input").setInputFiles(saved[2]!);
    await expect(back.getByRole("status")).toHaveText("recipes.txt is back.");
    await expect(back).toContainText(words);
    await expect(back).toContainText("Exactly the same as your original");
    await accessible(page);
    await fits(page);
    expect(sent).toEqual([]);

    // And without the website.
    const program = await page.request.get("/bring-back.py");
    writeFileSync(info.outputPath("bring-back.py"), await program.body());
    execFileSync(python, ["bring-back.py", ...saved], { cwd: info.outputDir });
    expect(readFileSync(info.outputPath("recipes.txt"), "utf8")).toBe(words);
  });

  test("reads the page in their own language, found by where they live", async ({ page }, info) => {
    await page.goto("/keep");
    await page.getByRole("button", { name: "Language: English" }).click();
    const search = page.getByRole("searchbox", { name: "Your country, state or language" });
    await expect(search).toBeFocused();
    await search.fill("greece");
    await expect(page.locator(".languages-list")).toContainText("Not here yet: Greek");
    await accessible(page);
    await search.fill("kerala");
    await page.getByRole("button", { name: "മലയാളം" }).click();
    await expect(page.locator(".keep")).toHaveAttribute("lang", "ml");
    await expect(page).toHaveURL(/lang=ml/);
    // It is remembered without the address too.
    await page.goto("/keep");
    await expect(page.locator(".keep")).toHaveAttribute("lang", "ml");

    // A whole round in a language that is written from right to left, and changed on the way.
    await page.goto("/keep?lang=ar");
    await expect(page.locator(".keep")).toHaveAttribute("dir", "rtl");
    const [first, second] = [page.locator(".keep input[type=file]").first(), page.locator(".keep input[type=file]").nth(1)];
    await first.setInputFiles({ name: "letter.txt", mimeType: "text/plain", buffer: Buffer.from("مرحبا") });
    const saved: string[] = [];
    for (const index of [0, 2, 3]) {
      const download = page.waitForEvent("download");
      await page.locator(".parcels a").nth(index).click();
      const path = info.outputPath(`piece-${index}`);
      await (await download).saveAs(path);
      saved.push(path);
    }
    await second.setInputFiles(saved.slice(0, 2));
    await page.locator(".languages > button").click();
    await page.getByRole("button", { name: "Deutsch" }).click();
    await expect(page.locator("#return-title ~ .verdict")).toHaveText("Vorhandene Teile: 1, 3. Noch nötig: 1.");
    await second.setInputFiles(saved[2]!);
    await expect(page.locator(".rebuilt")).toContainText("Genau gleich wie das Original");
    await expect(page.locator(".rebuilt pre")).toHaveText("مرحبا");
    await page.getByRole("link", { name: "Zuerst die Datei verschlüsseln (auf Englisch)" }).click();
    await expect(page).toHaveURL(/\/seal$/);
  });

  test("fits a narrow phone in every language", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 800 });
    for (const lang of readdirSync("src/lang").map((name) => name.replace(".json", ""))) {
      await page.goto(`/keep?lang=${lang}`);
      await expect(page.locator(`.keep[lang="${lang}"]`)).toBeVisible();
      await page.locator(".keep input[type=file]").first().setInputFiles({ name: "a.txt", mimeType: "text/plain", buffer: Buffer.from("a") });
      await expect(page.locator(".parcels li")).toHaveCount(5);
      expect(await spills(page), lang).toEqual([]);
    }
  });

  for (const lang of ["ar", "ml", "zh"]) {
    test(`the page in ${lang}: accessible, and fits every width`, async ({ page }) => {
      await page.goto(`/keep?lang=${lang}`);
      await page.locator(".keep input[type=file]").first().setInputFiles({ name: "a.txt", mimeType: "text/plain", buffer: Buffer.from("a") });
      await expect(page.locator(".parcels li")).toHaveCount(5);
      await page.locator(".languages > button").click();
      await accessible(page);
      await fits(page);
    });
  }

  test("answers four questions and is told the one thing to do first", async ({ page }) => {
    await page.goto("/welcome");
    const part = page.getByRole("region", { name: "How safe are your files right now?" });
    const says = part.getByRole("status");
    const answer = (question: RegExp, name: string) => part.getByRole("group", { name: question }).getByRole("radio", { name }).check({ force: true });
    await answer(/two places/, "Yes");
    await expect(says).toHaveText("3 to go.");
    await answer(/outside your home/, "Yes");
    await answer(/last year/, "No");
    await answer(/somebody else/, "No");
    await expect(says).toContainText("2 of 4. Here is what to do first.");
    await expect(says.getByRole("link", { name: "Check your copy" })).toBeVisible();
    await answer(/last year/, "Yes");
    await answer(/somebody else/, "Yes");
    await expect(says).toContainText("All four.");
    // The dots must say the same as the number beside them.
    for (const [number, all, lost] of [["1 in 74", 74, 1], ["38 of 100", 100, 38]] as const) {
      const fact = page.locator(".facts-list > li").filter({ hasText: number });
      await expect(fact.locator(".dots span")).toHaveCount(all);
      await expect(fact.locator(".dots .lost")).toHaveCount(lost);
    }
  });

  test("checks a folder, and later sees what is missing or damaged", async ({ page }, info) => {
    const folder = (name: string, files: Record<string, string>) => {
      mkdirSync(info.outputPath(name, "sub"), { recursive: true });
      for (const [file, words] of Object.entries(files)) writeFileSync(info.outputPath(name, file), words);
      return info.outputPath(name);
    };
    await page.goto("/welcome");
    await page.getByRole("region", { name: "Start with something small, today" }).getByRole("link", { name: /Check a folder/ }).click();
    const sent: string[] = [];
    page.on("request", (request) => request.method() !== "GET" && sent.push(request.url()));
    const start = page.getByLabel(/Choose (a|another) folder/);
    const original = folder("photos", { "a.jpg": "one", "b.jpg": "two", "c.jpg": "three", "sub/d.jpg": "four", "again.jpg": "one" });
    await start.setInputFiles(original);
    await expect(page.getByRole("region", { name: "What is in photos" })).toContainText("5 files, 18 bytes.");
    await expect(page.getByText("1 file there more than once")).toBeVisible();
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: "Save the list for next time" }).click();
    expect((await download).suggestedFilename()).toMatch(/^file-list-\d{4}-\d\d-\d\d\.txt$/);
    const list = info.outputPath("list.txt");
    await (await download).saveAs(list);

    await start.setInputFiles(folder("stick", { "a.jpg": "one", "b.jpg": "twX", "sub/d.jpg": "four", "again.jpg": "one", "new.jpg": "" }));
    const compare = page.getByRole("region", { name: "Compare it" });
    await compare.getByLabel("Choose a saved list").setInputFiles({ name: "x.txt", mimeType: "text/plain", buffer: Buffer.from("no") });
    await expect(page.getByRole("alert")).toContainText("x.txt is not a list that was saved here");
    await compare.getByLabel("Choose a saved list").setInputFiles(list);
    await expect(compare).toContainText("Not everything from list.txt is here as it was.");
    for (const [title, name] of [["1 file missing", "c.jpg"], ["1 file changed", "b.jpg"], ["1 file new", "new.jpg"]] as const) {
      await compare.getByText(title).click();
      await expect(compare.getByText(name, { exact: true })).toBeVisible();
    }
    await expect(compare).toContainText("3 files exactly the same");
    await accessible(page);
    await fits(page);

    await start.setInputFiles(folder("full copy", { "a.jpg": "one", "b.jpg": "two", "c.jpg": "three", "sub/d.jpg": "four", "again.jpg": "one" }));
    await compare.getByLabel("Choose the original folder").setInputFiles(original);
    await expect(compare).toContainText("Everything from photos is here and unchanged.");
    expect(sent).toEqual([]);
  });

  test("makes a page with photos and a story, which opens by itself", async ({ page, context }, info) => {
    await page.goto("/memory");
    await page.getByLabel("What is it about?").fill("Nani’s <b>kitchen</b>");
    await expect(page.getByRole("link", { name: "Save the page" })).toHaveCount(0);
    await page.getByLabel("The story").fill("She cooked for eleven people.\n\nEvery day. <script>document.title = 'bad'</script>");
    await page.getByLabel("Add photos").setInputFiles(["public/demo.jpg", "public/icon.svg"]);
    await expect(page.getByRole("alert")).toContainText("icon.svg is not a photo that every browser can show");
    await page.getByLabel("Words for photo 1").fill("The stove");
    await accessible(page);
    await fits(page);
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: "Save the page" }).click();
    const saved = info.outputPath("memory.html");
    await (await download).saveAs(saved);

    const alone = await context.newPage();
    await alone.goto(pathToFileURL(saved).href);
    await expect(alone).toHaveTitle("Nani’s <b>kitchen</b>");
    await expect(alone.getByRole("heading")).toHaveText("Nani’s <b>kitchen</b>");
    await expect(alone.getByText("Every day.")).toBeVisible();
    expect(await alone.getByRole("img", { name: "The stove" }).evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(100);
  });

  test("writes a sheet for the family, with only the lines that say something", async ({ page, context }, info) => {
    await page.goto("/plan");
    await page.getByLabel("Whose things are these?").fill("Asha");
    await page.getByRole("group", { name: "Line 1" }).getByLabel("Where it is").fill("Blue folder");
    await page.getByRole("button", { name: "Add a line" }).click();
    const last = page.getByRole("group", { name: "Line 6" });
    await last.getByLabel("What").fill("Garden shed");
    await last.getByLabel("Who can help").fill("Ravi");
    await accessible(page);
    await fits(page);
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: "Save the sheet" }).click();
    expect((await download).suggestedFilename()).toBe("Where everything is Asha.html");
    const saved = info.outputPath("sheet.html");
    await (await download).saveAs(saved);
    const alone = await context.newPage();
    await alone.goto(pathToFileURL(saved).href);
    await expect(alone.getByRole("row")).toHaveText([/What.*Where it is.*Who can help/, "House and property papersBlue folder", "Garden shedRavi"]);
  });

  test("compares the ways to keep a file by switching computers off", async ({ page }) => {
    await page.goto("/welcome");
    const part = page.getByRole("region", { name: "How much can break?" });
    const says = part.getByRole("status");
    const press = (name: string) => part.getByRole("button", { name }).click();
    await press("Switch off computer 1");
    await press("Switch off computer 3");
    await expect(says).toHaveText("The photo still opens. 1 of 3 copies is left.");
    await part.getByRole("radio", { name: /Five pieces/ }).check();
    await expect(says).toHaveText("The photo still opens. 3 of 5 pieces are left, and 3 are enough.");
    await press("Switch off computer 5");
    await expect(says).toHaveText("The photo is gone. Only 2 of 5 pieces are left, and it takes 3.");
    await accessible(page);
    await part.getByRole("radio", { name: /Three copies/ }).check();
    await expect(says).toHaveText("The photo is gone. No copy of it is left.");
    await part.getByRole("radio", { name: /Five copies/ }).check();
    await expect(says).toHaveText("The photo still opens. 2 of 5 copies are left.");
    await press("Switch on computer 5");
    await expect(says).toHaveText("The photo still opens. 3 of 5 copies are left.");
  });

  test("can watch the video, also after it was refused at first", async ({ page }) => {
    let refuse = true;
    await page.route("**/demo.mp4", (route) => (refuse ? route.fulfill({ status: 403, body: "no" }) : route.continue()));
    await page.goto("/welcome");
    await page.getByRole("button", { name: "Play the video" }).click();
    await expect(page.getByRole("alert")).toContainText("The video did not load");
    refuse = false;
    // The browser without patented formats, which the automatic checks use, cannot play it.
    if (!(await page.evaluate(() => document.createElement("video").canPlayType('video/mp4; codecs="avc1.42E01E"')))) return;
    await page.getByRole("button", { name: "Try again" }).click();
    const video = page.locator("video");
    // It starts by itself, can jump, and gets to the end.
    await expect.poll(() => video.evaluate((film: HTMLVideoElement) => film.currentTime)).toBeGreaterThan(0.5);
    const lasts = await video.evaluate(async (film: HTMLVideoElement) => {
      const ended = new Promise((resolve) => film.addEventListener("ended", resolve, { once: true }));
      film.currentTime = film.duration - 2;
      await ended;
      return film.duration;
    });
    expect(lasts).toBeGreaterThan(20);
  });

  for (const [name, path, ready] of [
    ["the home page", "/welcome", ".story"],
    ["asking for an account", "/join", "#join-name"],
    ["signing in", "/sign-in", ".demo-door"],
    ["who can do what", "/roles", ".table"],
    ["a password link that is not complete", "/new-password", "h1"],
    ["trying it", "/try", ".file-button"],
    ["keeping a file", "/keep", "#save-title"],
    ["checking a folder", "/check", "#check-know"],
    ["saving a memory", "/memory", "#memory-know"],
    ["a sheet for the family", "/plan", "#plan-know"],
    ["a year of dots", "/year", "#day-title"],
  ] as const) {
    test(`${name}: accessible in light and dark, and fits every width`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
      await page.goto(path);
      await expect(page.locator(ready)).toBeVisible();
      await accessible(page);
      await page.emulateMedia({ colorScheme: "dark" });
      await accessible(page);
      await fits(page);
    });
  }
});

/** What sticks out on the right or on the left, where Arabic text grows. */
function spills(page: Page) {
  return page.evaluate(() => {
    const edge = document.documentElement.clientWidth + 1;
    return [...document.querySelectorAll("#root *:not(.hidden)")]
      .filter((element) => element.getBoundingClientRect().right > edge || element.getBoundingClientRect().left < -1)
      .map((element) => `${element.tagName}.${element.className}`);
  });
}

async function fits(page: Page) {
  for (const width of [320, 375, 768, 1024, 1920]) {
    await page.setViewportSize({ width, height: 800 });
    // Until it is drawn again, some sizes are still those of the last width.
    await page.evaluate(() => new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(drawn))));
    expect(await spills(page), `at ${width}`).toEqual([]);
  }
}

test("a visitor asks for an account, an admin approves, and the key starts to work", async ({ page, browser }) => {
  const outside = await browser.newContext(NOBODY);
  const visitor = await outside.newPage();
  const name = `Visitor ${Date.now()}`;
  let code = "";

  async function ask(as: string) {
    await visitor.goto("/join");
    await visitor.getByRole("button", { name: "Send request" }).click();
    await expect(visitor.getByRole("alert")).toContainText("Enter your name");
    await visitor.getByLabel("Your name").fill(as);
    await visitor.getByLabel(/Message to the admin/).fill("I look after the <b>harbour</b> archive");
    await visitor.getByRole("button", { name: "Send request" }).click();
    const key = await visitor.getByLabel("Your access key").inputValue();
    expect(key).toMatch(/^dap_/);
    code = await visitor.locator("strong.mono").innerText();
    return key;
  }
  async function signIn(key: string) {
    await visitor.goto("/sign-in");
    await visitor.getByRole("button", { name: "Use an access key" }).click();
    await visitor.getByLabel("Access key", { exact: true }).fill(key);
    await visitor.getByRole("button", { name: "Sign in" }).click();
  }

  // The admin is already looking at the page, and is told without reloading.
  await page.goto("/people");
  await expect(page.locator(".table")).toBeVisible();
  const key = await ask(name);
  await signIn(key);
  await expect(visitor.getByRole("alert")).toContainText("not approved");

  const waiting = page.locator(".waiting li").filter({ hasText: name });
  await expect(waiting).toContainText("<b>harbour</b>");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await accessible(page);
  await expect(waiting).toContainText(code);
  await page.getByRole("button", { name: `Approve ${name}` }).click();
  await expect(page.getByRole("dialog")).toContainText(code);
  await accessible(page);
  await page.getByRole("radio", { name: /Archivist/ }).check();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(waiting).toHaveCount(0);
  await expect(page.locator(".table")).toContainText(name);

  await signIn(key);
  await expect(visitor.getByRole("button", { name: "Add files", exact: true })).toBeVisible();
  await visitor.getByRole("button", { name }).click();
  await visitor.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(visitor).toHaveURL(/sign-in/);

  const refused = await ask(`${name} again`);
  await page.getByRole("button", { name: `Decline ${name} again` }).click();
  await page.getByRole("button", { name: "Decline", exact: true }).click();
  await expect(page.locator(".waiting li").filter({ hasText: name })).toHaveCount(0);
  await signIn(refused);
  await expect(visitor.getByRole("alert")).toContainText("not recognised");
  await outside.close();
});

test("the demonstration says where to start, until someone has seen enough", async ({ page }) => {
  await page.goto("/");
  const guide = page.getByRole("region", { name: /New here/ });
  await guide.getByRole("link", { name: "Break a computer" }).click();
  await expect(page).toHaveURL(/\/map$/);
  await page.goBack();
  await guide.getByRole("link", { name: "Open a file" }).click();
  await expect(page.getByRole("tab", { name: "Preview" })).toHaveAttribute("aria-selected", "true");
  await page.goBack();
  await guide.getByRole("button", { name: "Hide this" }).click();
  await expect(guide).toBeHidden();
  await page.reload();
  await expect(page.locator(".gallery")).toBeVisible();
  await expect(guide).toBeHidden();
  await page.getByRole("link", { name: /Digital Afterlife/ }).click();
  await expect(page).toHaveURL(/\/welcome$/);
});
