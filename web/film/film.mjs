/**
 * Makes the demo video: starts a fresh demonstration, really does every step in it, and films the screen.
 * Run it again with `npm run film` after the console has changed. It needs Edge, which writes the MP4.
 */
import { spawn } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "@playwright/test";

import { whole } from "./whole.mjs";

const PORT = 8700;
const HOME = `http://localhost:${PORT}`;
const WIDTH = 1280;
const HEIGHT = 720;
const SCREEN = 612; // The rest, below it, is for the caption.
const ZOOM = 1.15; // Larger words than on a real screen, because videos are watched small.

const windows = process.platform === "win32";
const python = process.env.AFTERLIFE_PYTHON ?? resolve("../server/.venv", windows ? "Scripts/python.exe" : "bin/python");
const data = await mkdtemp(join(tmpdir(), "afterlife-film-"));
const vault = spawn(python, ["-m", "afterlife.cli", "demo", "--no-open", "--port", `${PORT}`, "--data", join(data, "vault")], {
  stdio: "ignore",
});
const browser = await chromium.launch({ channel: "msedge", args: windows ? ["--enable-gpu", "--use-angle=d3d11"] : [] });
try {
  for (let tries = 0; !(await fetch(`${HOME}/healthz`).then((answer) => answer.ok, () => false)); tries++) {
    if (tries > 60) throw new Error("The demonstration did not start.");
    await sleep(1000);
  }
  const { frames, captions, end } = await play();
  const film = await develop(frames, captions, end);
  await writeFile("public/demo.mp4", whole(Buffer.from(film.video, "base64")));
  await writeFile("public/demo.jpg", Buffer.from(film.poster, "base64"));
  console.log(`${film.seconds.toFixed(0)} s, ${(film.video.length * 0.75 / 1e6).toFixed(1)} MB, ${frames.length} frames`);
} finally {
  await browser.close();
  vault.kill();
  await sleep(1500);
  await rm(data, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 }).catch(() => {});
}

async function play() {
  const size = { width: Math.round(WIDTH / ZOOM), height: Math.round(SCREEN / ZOOM) };
  const page = await browser.newPage({ viewport: size, deviceScaleFactor: ZOOM, colorScheme: "light" });
  page.setDefaultTimeout(20_000);
  const picture = await draw(page);
  await page.goto(`${HOME}/sign-in`);
  await page.getByRole("button", { name: "Look inside the demo" }).click();
  await page.getByRole("button", { name: "Hide this" }).click();
  await page.evaluate(() => {
    const pointer = document.createElement("div");
    pointer.id = "film-pointer";
    Object.assign(pointer.style, {
      position: "fixed", left: "0", top: "0", width: "26px", height: "26px", margin: "-13px", borderRadius: "50%",
      background: "rgba(214, 90, 20, .45)", border: "2px solid rgb(190, 70, 10)", zIndex: "99999", pointerEvents: "none",
      transform: "translate(480px, 300px)", transition: "transform .6s ease-in-out, scale .15s",
    });
    document.documentElement.append(pointer);
    // Messages in the corner would cover what the captions are about.
    const style = new CSSStyleSheet();
    style.replaceSync(".toasts, .tray { display: none !important } html { scroll-behavior: smooth }");
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, style];
  });

  const frames = [];
  const captions = [];
  const session = await page.context().newCDPSession(page);
  session.on("Page.screencastFrame", ({ data: jpeg, metadata, sessionId }) => {
    frames.push({ at: metadata.timestamp, jpeg });
    void session.send("Page.screencastFrameAck", { sessionId });
  });
  await session.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: WIDTH, maxHeight: SCREEN });

  const say = async (step, text, seconds) => {
    captions.push({ at: Date.now() / 1000, step, text });
    await sleep(seconds * 1000);
  };
  const click = async (what) => {
    await what.scrollIntoViewIfNeeded();
    const box = await what.boundingBox();
    const [x, y] = [box.x + Math.min(box.width / 2, 90), box.y + box.height / 2];
    await page.evaluate(([x, y]) => {
      document.getElementById("film-pointer").style.transform = `translate(${x}px, ${y}px)`;
    }, [x, y]);
    await sleep(850);
    await page.evaluate(() => {
      const { style } = document.getElementById("film-pointer");
      style.scale = "0.6";
      setTimeout(() => (style.scale = "1"), 180);
    });
    await what.click();
  };
  const go = (name) => click(page.getByRole("link", { name, exact: true }));
  const tab = async (name) => {
    await click(page.getByRole("tab", { name }));
    await page.mouse.move(5, 5);
    // Brings what the tab shows into the picture.
    await page.evaluate(() => {
      const top = document.querySelector("[role=tablist]").getBoundingClientRect().top;
      window.scrollBy({ top: top - 60 });
    });
  };

  for (const cover of ["img", ".cover-words"]) await page.locator(`.cover ${cover}`).first().waitFor();
  await say(1, "These are your files. Let's add a picture.", 3);
  await click(page.getByRole("button", { name: "Add files", exact: true }));
  const dialog = page.locator(".dialog");
  await dialog.locator("input[type=file]").setInputFiles({ name: "holiday.png", mimeType: "image/png", buffer: picture });
  await dialog.getByLabel("Title").fill("Our holiday");
  await sleep(1200);
  await click(dialog.getByRole("button", { name: "Add", exact: true }));
  await page.getByRole("heading", { level: 1, name: "Our holiday" }).waitFor();
  captions.push({ at: Date.now() / 1000, step: 1, text: "The picture is in. But where is it kept?" });
  await tab("Preview");
  await sleep(3500);
  await tab("Copies");
  await page.locator(".copy").first().waitFor();
  const homes = await page.locator(".copy strong").allTextContents();
  await say(1, "On three computers. The stripes show that all three copies are the same.", 5.5);

  await say(2, "Now we damage one copy on purpose.", 1);
  const broken = page.locator(".copy").first();
  await click(broken.getByRole("button", { name: /Practise damage/ }));
  await sleep(700);
  await click(page.getByRole("menuitem", { name: "Change one bit" }));
  await sleep(2500);

  await say(3, "Then we ask it to check every copy.", 0.5);
  await click(page.getByRole("button", { name: "Check every copy" }));
  await broken.getByText("Damaged").first().waitFor();
  await say(3, "It found the damaged one: its stripes no longer match.", 3);
  const repair = page.getByRole("button", { name: "Repair now" });
  if (await repair.isVisible()) await click(repair).catch(() => {});
  await page.getByText("Every copy matches the original.").waitFor();
  await say(3, "And it is repaired, from one of the good copies.", 4.5);

  await go("Computers");
  await page.locator("canvas.drawn").waitFor();
  await say(4, "Now something worse. We switch off two of the five computers.", 2);
  for (const node of homes.slice(0, 2)) {
    await click(page.getByRole("button", { name: `Take offline ${node.toLowerCase()}` }));
    await page.getByRole("button", { name: `Bring back ${node.toLowerCase()}` }).waitFor();
    await page.evaluate(() => window.scrollTo({ top: 150 }));
    await sleep(1800);
  }
  await say(4, `${homes[0]} and ${homes[1].toLowerCase()} are off. Both of them had our picture.`, 3.5);
  await go("Files");
  await click(page.getByRole("link", { name: "Our holiday" }));
  await page.getByRole("tab", { name: "Preview" }).waitFor();
  await tab("Preview");
  await page.getByText("it matches").waitFor();
  await say(4, "The picture still opens, unchanged.", 5);

  await tab("History");
  await say(5, "Everything that happened is written down, and cannot be quietly changed.", 6);
  const end = Date.now() / 1000;
  await session.send("Page.stopScreencast");
  return { frames, captions, end };
}

/** A picture of our own, so that nobody's photo is needed. */
async function draw(page) {
  const png = await page.evaluate(() => {
    const canvas = Object.assign(document.createElement("canvas"), { width: 1200, height: 675 });
    const c = canvas.getContext("2d");
    const sky = c.createLinearGradient(0, 0, 0, 480);
    sky.addColorStop(0, "#5aa9d6");
    sky.addColorStop(1, "#fbe3b5");
    c.fillStyle = sky;
    c.fillRect(0, 0, 1200, 675);
    c.fillStyle = "#fff3c4";
    c.beginPath();
    c.arc(900, 190, 60, 0, 7);
    c.fill();
    const hill = (colour, points) => {
      c.fillStyle = colour;
      c.beginPath();
      c.moveTo(0, 675);
      for (const [x, y] of points) c.lineTo(x, y);
      c.lineTo(1200, 675);
      c.fill();
    };
    hill("#7d93a8", [[0, 400], [230, 210], [420, 380], [640, 180], [900, 400], [1060, 300], [1200, 390]]);
    hill("#4c7a5b", [[0, 470], [300, 400], [700, 480], [1200, 410]]);
    c.fillStyle = "#2f7fa3";
    c.fillRect(0, 540, 1200, 135);
    c.fillStyle = "#c8452f";
    c.fillRect(250, 400, 130, 90);
    c.fillStyle = "#5d2a20";
    c.beginPath();
    c.moveTo(230, 402);
    c.lineTo(315, 335);
    c.lineTo(400, 402);
    c.fill();
    c.fillStyle = "#ffe9a8";
    c.fillRect(275, 425, 30, 30);
    c.fillRect(325, 425, 30, 30);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  return Buffer.from(png, "base64");
}

/** Puts frames and captions together at the pace they were filmed. */
async function develop(frames, captions, end) {
  const page = await browser.newPage();
  await page.route("http://film/**", (route) => {
    const index = new URL(route.request().url()).pathname.slice(1);
    return index
      ? route.fulfill({ contentType: "image/jpeg", body: Buffer.from(frames[Number(index)].jpeg, "base64") })
      : route.fulfill({ contentType: "text/html", body: "<!doctype html><canvas></canvas>" });
  });
  await page.goto("http://film/");
  const start = captions[0].at;
  return page.evaluate(
    async ({ times, captions, length, WIDTH, HEIGHT, SCREEN }) => {
      const OPENING = 4;
      const CLOSING = 5;
      const images = [];
      for (let index = 0; index < times.length; index++) {
        images.push(await createImageBitmap(await (await fetch(`/${index}`)).blob()));
      }
      const canvas = document.querySelector("canvas");
      Object.assign(canvas, { width: WIDTH, height: HEIGHT });
      const c = canvas.getContext("2d", { alpha: false });
      const write = (text, x, y, size, weight = 600, colour = "#10242e") => {
        c.font = `${weight} ${size}px "Segoe UI", Arial, sans-serif`;
        c.fillStyle = colour;
        c.fillText(text, x, y);
      };
      const card = (large, small) => {
        c.fillStyle = "#0b161d";
        c.fillRect(0, 0, WIDTH, HEIGHT);
        write(large, 90, 340, 58, 700, "#e5ecef");
        write(small, 92, 405, 32, 400, "#a5b6bf");
      };
      const paint = (now) => {
        const t = now - OPENING;
        if (t < 0) return card("Digital Afterlife", "Keeps your files safe, even when computers break");
        if (t > length) return card("Now try it with your own file", "digital-afterlife-azure.vercel.app/try");
        let frame = 0;
        while (frame + 1 < times.length && times[frame + 1] <= t) frame++;
        c.drawImage(images[frame], 0, 0, WIDTH, SCREEN);
        c.fillStyle = "#10242e";
        c.fillRect(0, SCREEN, WIDTH, HEIGHT - SCREEN);
        const caption = captions.findLast(({ at }) => at <= t);
        write(String(caption.step), 40, SCREEN + 71, 48, 700, "#8ec5ea");
        write(caption.text, 96, SCREEN + 65, 31, 600, "#ffffff");
      };
      // The cover shows the moment the damage is found.
      paint(OPENING + captions.find(({ text }) => text.startsWith("It found")).at + 1);
      const poster = canvas.toDataURL("image/jpeg", 0.9);
      const recorder = new MediaRecorder(canvas.captureStream(25), {
        mimeType: "video/mp4;codecs=avc1.42E01E",
        videoBitsPerSecond: 600_000,
      });
      const parts = [];
      recorder.ondataavailable = ({ data }) => parts.push(data);
      const done = new Promise((resolve) => (recorder.onstop = resolve));
      recorder.start();
      const began = performance.now();
      const seconds = OPENING + length + CLOSING;
      await new Promise((resolve) => {
        const timer = setInterval(() => {
          const now = (performance.now() - began) / 1000;
          if (now < seconds) return paint(now);
          clearInterval(timer);
          resolve();
        }, 40);
      });
      recorder.stop();
      await done;
      const bytes = new Uint8Array(await new Blob(parts).arrayBuffer());
      let text = "";
      for (let at = 0; at < bytes.length; at += 32768) text += String.fromCharCode(...bytes.subarray(at, at + 32768));
      return { video: btoa(text), poster: poster.split(",")[1], seconds };
    },
    {
      times: frames.map(({ at }) => at - start),
      captions: captions.map((caption) => ({ ...caption, at: caption.at - start })),
      length: end - start,
      WIDTH,
      HEIGHT,
      SCREEN,
    },
  );
}
