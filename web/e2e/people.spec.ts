import { accessible, expect, preserve, test } from "./help";

test("a new person sees only what is shared with them, until they are suspended", async ({ page, browser }) => {
  const name = "Priya Raman";
  const path = await preserve(page, "shared.txt", "For both of us", "A shared note");
  await page.goto("/people");
  await page.getByRole("button", { name: "Add someone" }).click();
  await page.getByLabel("Name").fill(name);
  await page.getByRole("radio", { name: /Reader/ }).check();
  await page.getByRole("button", { name: "Add", exact: true }).click();
  const key = await page.getByLabel("Access key").inputValue();
  expect(key).toMatch(/^dap_/);
  await page.getByRole("button", { name: "I have saved it" }).click();

  const other = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const theirs = await other.newPage();
  await theirs.goto("/sign-in");
  await theirs.getByRole("button", { name: "Use an access key" }).click();
  await theirs.getByLabel("Access key", { exact: true }).fill(key);
  await theirs.getByRole("button", { name: "Sign in" }).click();
  await expect(theirs.getByRole("heading", { name: "Nothing is kept here yet" })).toBeVisible();
  await expect(theirs.getByRole("button", { name: "Add files", exact: true })).toHaveCount(0);
  await expect(theirs.getByRole("link", { name: "People" })).toHaveCount(0);

  await page.goto(`${path}?tab=sharing`);
  await page.getByLabel("Share with").selectOption({ label: name });
  await page.getByRole("button", { name: "Share", exact: true }).click();
  await expect(page.getByRole("button", { name: `Stop sharing with ${name}` })).toBeVisible();
  // Their page is told, without reloading.
  await theirs.getByRole("link", { name: "A shared note" }).click();
  await expect(theirs.getByRole("button", { name: "Delete" })).toHaveCount(0);
  await theirs.goto("/ledger");
  await expect(theirs.getByText("not shared with you").first()).toBeVisible();

  await page.goto("/people");
  await page.getByRole("button", { name: `Suspend ${name}` }).click();
  await expect(page.getByRole("button", { name: `Restore ${name}` })).toBeVisible();
  await theirs.goto("/");
  await expect(theirs).toHaveURL(/welcome/);
  await other.close();
});

test("a tab notices that someone else has signed in next to it", async ({ page, browser, baseURL }) => {
  const headers = { origin: baseURL! };
  const added = await page.request.post("/api/people", { headers, data: { name: "Second tab", role: "reader" } });
  const { key } = await added.json();
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  expect((await context.request.post("/api/session/demo", { headers })).ok()).toBe(true);
  const tab = await context.newPage();
  await tab.goto("/nodes");
  await expect(tab.getByRole("button", { name: /Demo curator/ })).toBeVisible();

  // What another tab does when its user signs out and the next person signs in.
  await context.request.delete("/api/session", { headers });
  await context.request.post("/api/session", { headers, data: { key } });
  // The page may have noticed by itself and be loading again, and then this fails. What it shows is what counts.
  await tab.evaluate(() => window.dispatchEvent(new Event("focus"))).catch(() => undefined);
  await expect(tab.getByRole("button", { name: /Second tab/ })).toBeVisible();
  await expect(tab.getByRole("button", { name: /Demo curator/ })).toHaveCount(0);
  await context.close();
});

const FIRST = "four quiet harbour lamps";
const SECOND = "a wholly new sentence";

test("someone asks with a password, signs in, forgets it, and gets back in with a link", async ({ page, browser }) => {
  const name = `Noor ${Date.now()}`;
  const email = `noor.${Date.now()}@example.org`;
  const outside = await browser.newContext({ storageState: { cookies: [], origins: [] }, reducedMotion: "reduce" });
  const visitor = await outside.newPage();
  const signIn = async (password: string) => {
    await visitor.goto("/sign-in");
    await visitor.getByLabel("Email address").fill(email);
    await visitor.getByLabel("Password", { exact: true }).fill(password);
    await visitor.getByRole("button", { name: "Sign in" }).click();
  };
  const signOut = async () => {
    await visitor.getByRole("button", { name }).click();
    await visitor.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(visitor).toHaveURL(/sign-in/);
  };

  await visitor.goto("/join");
  await visitor.getByLabel("Your name").fill(name);
  await visitor.getByLabel("Email address").fill(email);
  await visitor.getByLabel("Password", { exact: true }).fill("short");
  await visitor.getByRole("button", { name: "Send request" }).click();
  await expect(visitor.getByRole("alert")).toContainText("at least 12 characters");
  await visitor.getByLabel("Password", { exact: true }).fill(FIRST);
  await visitor.getByRole("button", { name: "Send request" }).click();
  const key = await visitor.getByLabel("Your access key").inputValue();
  await signIn(FIRST);
  await expect(visitor.getByRole("alert")).toContainText("not approved");

  await page.goto("/people");
  await expect(page.locator(".waiting li").filter({ hasText: name })).toContainText(email);
  await page.getByRole("button", { name: `Approve ${name}` }).click();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.locator(".table")).toContainText(email);

  await signIn(FIRST);
  await expect(visitor.getByRole("button", { name })).toBeVisible();

  // Changing it takes the old one, and the spare key goes on working.
  await visitor.getByRole("button", { name }).click();
  await visitor.getByRole("menuitem", { name: "Your account" }).click();
  await expect(visitor.getByRole("heading", { name: "Your account" })).toBeVisible();
  await accessible(visitor);
  const proof = visitor.getByLabel("Current password or access key", { exact: true });
  await visitor.getByLabel("New password", { exact: true }).fill(SECOND);
  await proof.fill("not my password");
  await visitor.getByRole("button", { name: "Save" }).click();
  await expect(visitor.getByRole("alert").first()).toContainText("neither your password nor your access key");
  await proof.fill(key);
  await visitor.getByRole("button", { name: "Save" }).click();
  await expect(visitor.getByText("Your new sign-in works now")).toBeVisible();
  await signOut();
  await signIn(FIRST);
  await expect(visitor.getByRole("alert")).toContainText("do not belong together");
  await signIn(SECOND);
  await expect(visitor.getByRole("button", { name })).toBeVisible();
  await signOut();

  // Now they have forgotten it. An admin makes a link, which works once.
  await page.getByRole("button", { name: `Password link for ${name}` }).click();
  const link = await page.getByLabel("Password link", { exact: true }).inputValue();
  await page.getByRole("button", { name: "I have saved it" }).click();
  await visitor.goto(link);
  await expect(visitor.getByRole("heading", { name: `Hello ${name}` })).toBeVisible();
  await expect(visitor.getByLabel("Email address")).toHaveValue(email);
  await accessible(visitor);
  await visitor.getByLabel("New password", { exact: true }).fill(FIRST);
  await visitor.getByRole("button", { name: "Save and sign in" }).click();
  await expect(visitor.getByRole("button", { name })).toBeVisible();
  await visitor.goto("/welcome");
  await visitor.goto(link);
  await expect(visitor.getByRole("heading", { name: "This link does not work" })).toBeVisible();
  await outside.close();
});
