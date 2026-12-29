import { accessible, expect, preserve, test } from "./help";

/** The smallest PDF that has pages with words on them. */
function pdf(...pages: string[]): Buffer {
  const font = 3 + pages.length * 2;
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    `<< /Type /Pages /Count ${pages.length} /Kids [${pages.map((_, index) => `${3 + index * 2} 0 R`).join(" ")}] >>`,
  ];
  pages.forEach((words, index) => {
    const drawing = `BT /F1 24 Tf 40 120 Td (${words}) Tj ET`;
    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Contents ${4 + index * 2} 0 R /Resources << /Font << /F1 ${font} 0 R >> >> >>`,
      `<< /Length ${drawing.length} >>\nstream\n${drawing}\nendstream`,
    );
  });
  objects.push("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");
  let text = "%PDF-1.4\n";
  const places = objects.map((object, index) => {
    const place = text.length;
    text += `${index + 1} 0 obj\n${object}\nendobj\n`;
    return `${String(place).padStart(10, "0")} 00000 n \n`;
  });
  const size = objects.length + 1;
  const start = text.length;
  text += `xref\n0 ${size}\n0000000000 65535 f \n${places.join("")}trailer << /Size ${size} /Root 1 0 R >>\nstartxref\n${start}\n%%EOF\n`;
  return Buffer.from(text, "latin1");
}

test("anything can be found and done from the keyboard", async ({ page }) => {
  await page.goto("/ledger");
  await expect(page.locator(".seal")).toBeVisible();
  await page.keyboard.press("Control+k");
  const find = page.getByRole("combobox", { name: "Search files, pages and actions" });
  await expect(find).toBeFocused();
  await accessible(page);
  await find.fill("keeper log");
  await expect(page.getByRole("option")).toHaveText([/Keeper's log/]);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: /Keeper's log/ })).toBeVisible();

  await page.keyboard.press("Control+k");
  await find.fill("colours dark");
  await page.keyboard.press("Enter");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  await page.getByRole("button", { name: "Find" }).click();
  await find.fill("no such thing at all");
  await expect(page.getByText("Nothing matches")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(find).toBeHidden();
  await expect(page.getByRole("button", { name: "Find" })).toBeFocused();
});

test("many files go in at once, and one that is already here is not added twice", async ({ page }) => {
  const files = ["one", "two", "three"].map((word) => ({
    name: `batch-${word}.txt`,
    mimeType: "text/plain",
    buffer: Buffer.from(`The ${word} of the batch`),
  }));
  await preserve(page, "earlier.txt", "The two of the batch", "It came before");
  await page.goto("/");
  await page.getByRole("button", { name: "Add files", exact: true }).click();
  await page.locator("input[type=file]").setInputFiles(files);
  await page.getByLabel("Where it came from").fill("A box in the attic");
  await page.getByRole("button", { name: "Add 3 files" }).click();
  // They go on while the person does something else.
  await page.getByRole("link", { name: "Computers", exact: true }).click();
  const tray = page.getByRole("region", { name: "Uploads" });
  await expect(tray.getByRole("heading")).toHaveText("2 files added", { timeout: 30_000 });
  await expect(tray).toContainText("Already here");
  await expect(tray.getByRole("link", { name: "It came before" })).toBeVisible();
  await accessible(page);
  await tray.getByRole("link", { name: "batch-one.txt" }).click();
  await expect(page.getByText("A box in the attic")).toBeVisible();
  await page.getByText("Technical details").click();
  await expect(page.getByText("Yes, on arrival")).toBeVisible();

  await tray.getByRole("button", { name: /Add anyway/ }).click();
  await expect(tray.getByRole("heading")).toHaveText("3 files added", { timeout: 30_000 });
  await tray.getByRole("button", { name: "Close uploads" }).click();
  await expect(tray).toBeHidden();
});

test("an upload that breaks off can be tried again without making a second asset", async ({ page }) => {
  const files = ["a", "b"].map((name) => ({ name: `broken-${name}.txt`, mimeType: "text/plain", buffer: Buffer.from(`broken ${name}`) }));
  let lost = 0;
  await page.route("**/api/assets", async (route) => {
    if (route.request().method() !== "POST" || lost > 0) return route.fallback();
    lost += 1;
    // The vault receives it, but its answer never arrives.
    await route.fetch();
    return route.abort();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Add files", exact: true }).click();
  await page.locator("input[type=file]").setInputFiles(files);
  await page.getByRole("button", { name: "Add 2 files" }).click();
  const tray = page.getByRole("region", { name: "Uploads" });
  await expect(tray).toContainText("The vault did not answer", { timeout: 30_000 });
  await tray.getByRole("button", { name: /Try again/ }).click();
  await expect(tray).toContainText("Already here", { timeout: 30_000 });
  for (const file of files) {
    const found = await page.request.get(`/api/assets?q=${file.name}`);
    expect((await found.json()).total).toBe(1);
  }
});

test("uploads do not outlive the person who began them", async ({ page, browser, baseURL }) => {
  const headers = { origin: baseURL! };
  const added = await page.request.post("/api/people", { headers, data: { name: "Next at this desk", role: "archivist" } });
  const { key } = await added.json();
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const desk = await context.newPage();
  await desk.goto("/sign-in");
  await desk.getByRole("button", { name: "Look inside the demo" }).click();
  // So slow that nothing arrives while the first person is here.
  await desk.route("**/api/assets", (route) => (route.request().method() === "POST" ? undefined : route.fallback()));
  await desk.getByRole("button", { name: "Add files", exact: true }).click();
  const files = ["a", "b", "c"].map((name) => ({ name: `private-${name}.txt`, mimeType: "text/plain", buffer: Buffer.from(name) }));
  await desk.locator("input[type=file]").setInputFiles(files);
  await desk.getByRole("button", { name: "Add 3 files" }).click();
  await expect(desk.getByRole("region", { name: "Uploads" })).toContainText("private-a.txt");
  await desk.getByRole("button", { name: /Demo curator/ }).click();
  await desk.getByRole("menuitem", { name: "Sign out" }).click();
  await desk.unroute("**/api/assets");
  await desk.getByRole("button", { name: "Use an access key" }).click();
  await desk.getByLabel("Access key", { exact: true }).fill(key);
  await desk.getByRole("button", { name: "Sign in" }).click();
  await expect(desk.getByRole("button", { name: /Next at this desk/ })).toBeVisible();
  await expect(desk.getByText("private-")).toHaveCount(0);
  await desk.waitForTimeout(500);
  expect((await (await context.request.get("/api/assets")).json()).total).toBe(0);
  await context.close();
});

test("files dropped on any page open the dialog with them in it", async ({ page }) => {
  await page.goto("/nodes");
  await expect(page.locator(".nodes")).toBeVisible();
  const dropped = await page.evaluateHandle(() => {
    const data = new DataTransfer();
    data.items.add(new File(["dropped"], "dropped.txt", { type: "text/plain" }));
    return data;
  });
  await page.dispatchEvent("body", "dragover", { dataTransfer: dropped });
  await expect(page.getByText("Drop to add")).toBeVisible();
  await page.dispatchEvent("body", "drop", { dataTransfer: dropped });
  await expect(page.getByText("Drop to add")).toBeHidden();
  await expect(page.getByRole("dialog")).toContainText("dropped.txt");
});

test("a preview shows only what matches the fingerprint", async ({ page }) => {
  const path = await preserve(page, "harbour.pdf", pdf("The first page", "The second page").toString("latin1"), "Harbour plan");
  await page.goto(`${path}?tab=preview`);
  await expect(page.getByText("and it matches")).toBeVisible();
  await expect(page.getByRole("img", { name: "Page 1 of harbour.pdf" })).toBeVisible();
  await page.getByRole("button", { name: "Next page" }).click();
  await page.getByText("Text of this page").click();
  await expect(page.getByText("The second page")).toBeVisible();
  // Drawn, and not just an empty sheet.
  await expect
    .poll(() =>
      page.locator("canvas").evaluate((canvas: HTMLCanvasElement) => {
        const { data } = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height);
        return data.some((value, index) => index % 4 === 0 && value < 80);
      }),
    )
    .toBe(true);

  await page.route("**/content", (route) => route.fulfill({ body: pdf("A forged page") }));
  await page.reload();
  await expect(page.getByRole("alert")).toContainText("does not match the fingerprint");
  await expect(page.locator("canvas")).toHaveCount(0);
});

test("a page that cannot be shown does not leave the one before in its place", async ({ page }) => {
  const broken = pdf("The first page", "The second page").toString("latin1").replace(/\/Kids \[(\d+) 0 R \d+ 0 R/, "/Kids [$1 0 R 99 0 R");
  const path = await preserve(page, "broken.pdf", broken, "A damaged plan");
  await page.goto(`${path}?tab=preview`);
  await expect(page.getByRole("img", { name: "Page 1 of broken.pdf" })).toBeVisible();
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByText("This browser cannot show page 2")).toBeVisible();
  await expect(page.locator("canvas")).toBeHidden();
  await page.getByRole("button", { name: "Previous page" }).click();
  await expect(page.getByRole("img", { name: "Page 1 of broken.pdf" })).toBeVisible();
});

test("a stored web page is shown as text and runs nothing", async ({ page }) => {
  const path = await preserve(page, "old.html", "<script>document.title = 'taken over'</script><h1>Hello</h1>", "Old home page");
  await page.goto(`${path}?tab=preview`);
  await expect(page.getByText("<h1>Hello</h1>")).toBeVisible();
  await expect(page).toHaveTitle(/Old home page/);
});

test("the map says what a loss would mean, without causing one", async ({ page }) => {
  await page.goto("/map");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("survives losing any");
  const row = page.getByRole("row", { name: /Tide gauge readings/ });
  await expect(row).toContainText("5 of 5 pieces");
  await page.getByRole("button", { name: /Harbour/ }).click();
  await page.getByRole("button", { name: /Computer 5/ }).click();
  await expect(row).toContainText("2 of 5, not enough");
  await expect(page.getByText(/Without computers 1, 2 and 5:/)).toContainText("Tide gauge readings");
  await accessible(page);
  const nodes = await (await page.request.get("/api/nodes")).json();
  expect(nodes.every((node: { up: boolean }) => node.up)).toBe(true);
  await page.getByRole("button", { name: "Show how it really is" }).click();
  await expect(row).toContainText("5 of 5 pieces");
});

test("a recovery key is made, tried out, and replaced", async ({ page }) => {
  await page.goto("/nodes");
  const section = page.getByRole("region", { name: "If this vault is lost" });
  await expect(section).toContainText("5 of 5 computers hold the newest kit");
  await section.getByRole("button", { name: "Replace the key" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Replace key" }).click();
  const shown = page.getByRole("textbox", { name: "Recovery key" });
  await expect(shown).toHaveValue(/^AGE-SECRET-KEY-PQ-1/);
  // Closed without saving it. The key from before has to go on working.
  const before = (await (await page.request.get("/api/recovery")).json()).recipient;
  await page.keyboard.press("Escape");
  await expect(section).toContainText("nobody has said that they have it. The old one still works");
  await accessible(page);
  expect((await (await page.request.get("/api/recovery")).json()).recipient).toBe(before);

  // It was on the paper after all. Saying so takes the key, because the old one stops working then.
  await section.getByRole("button", { name: "Make another" }).click();
  await expect(shown).toHaveValue(/^AGE-SECRET-KEY-PQ-1/);
  const second = await shown.inputValue();
  await page.keyboard.press("Escape");
  await section.getByRole("button", { name: "I have it" }).click();
  const proof = page.getByRole("dialog", { name: "Try your recovery key" });
  await proof.getByLabel("Recovery key").fill(second);
  await proof.getByRole("button", { name: "Try it" }).click();
  await expect(proof.getByRole("status")).toContainText("this is the key that counts");
  await proof.getByRole("button", { name: "Close" }).click();
  await expect(section).not.toContainText("nobody has said");
  expect((await (await page.request.get("/api/recovery")).json()).recipient).not.toBe(before);

  await section.getByRole("button", { name: "Replace the key" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Replace key" }).click();
  await expect(shown).toHaveValue(/^AGE-SECRET-KEY-PQ-1/);
  await accessible(page);
  const key = await shown.inputValue();
  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".paper-secret")).toHaveText(key);
  await expect(page.locator(".paper-sheet")).toContainText("afterlife recover");
  await expect(page.locator(".page")).toBeHidden();
  await page.emulateMedia({ media: "screen" });
  await page.getByRole("button", { name: "I have saved it" }).click();
  await expect(section.getByRole("button", { name: "Replace the key" })).toBeVisible();
  await expect(section).not.toContainText("nobody has said");
  const after = await (await page.request.get("/api/recovery")).json();
  expect(after.recipient).not.toBe(before);
  expect(after.waiting).toBeNull();

  const sent: string[] = [];
  page.on("request", (request) => sent.push(request.url() + (request.postData() ?? "")));
  await section.getByRole("button", { name: "Try my recovery key" }).click();
  const dialog = page.getByRole("dialog", { name: "Try your recovery key" });
  await dialog.getByLabel("Recovery key").fill(key.slice(0, -1));
  await dialog.getByRole("button", { name: "Try it" }).click();
  await expect(dialog.getByRole("alert")).toContainText("not a complete recovery key");
  await dialog.getByLabel("Recovery key").fill(key.toLowerCase().replace(/(.{5})/g, "$1 "));
  await dialog.getByRole("button", { name: "Try it" }).click();
  await expect(dialog.getByRole("status")).toContainText("It works");
  await accessible(page);
  expect(sent.join().toUpperCase()).not.toContain(key.slice(0, 30));
});
