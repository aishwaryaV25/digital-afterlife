import { DownloadSimpleIcon } from "@phosphor-icons/react";
import { Link } from "@tanstack/react-router";
import { useMemo, useState } from "react";

import { bytes as inBytes, date } from "../lib/format";
import { fileName, type Memory, memoryPage, type Photo } from "../lib/paper";
import { harmless } from "../lib/saved";
import { asBlob, asText, join, keepDays, readDays, smaller, today } from "../lib/year";
import { dropped, Field, FileButton, useAddress } from "../ui/files";
import { Button, Heading, Notice } from "../ui/kit";
import { Site } from "../ui/Site";

const MOST = 40 << 20;
const EMPTY: Memory = { title: "", when: "", who: "", story: "", photos: [] };

/** Photos and the story behind them in one file. A photo without a name means nothing to the grandchildren. */
export function MemoryPage() {
  const [memory, setMemory] = useState(EMPTY);
  const [problems, setProblems] = useState<string[]>([]);
  const change = (part: Partial<Memory>) => setMemory((old) => ({ ...old, ...part }));

  async function add(files: File[]) {
    const wrong: string[] = [];
    const photos: Photo[] = [];
    let room = MOST - memory.photos.reduce((sum, photo) => sum + photo.source.length * 0.75, 0);
    for (const file of files) {
      if (!harmless(file.type).startsWith("image/")) wrong.push(`${file.name} is not a photo that every browser can show. Save it as JPEG first.`);
      else if (file.size > room) wrong.push(`${file.name} does not fit any more. All photos together may have ${inBytes(MOST)}.`);
      else {
        try {
          photos.push({ source: await asText(file), words: "" });
          room -= file.size;
        } catch {
          wrong.push(`${file.name} could not be read.`);
        }
      }
    }
    setProblems(wrong);
    setMemory((old) => ({ ...old, photos: [...old.photos, ...photos] }));
  }

  const caption = (at: number, words: string) =>
    change({ photos: memory.photos.map((photo, index) => (index === at ? { ...photo, words } : photo)) });
  const ready = memory.title.trim() !== "" && (memory.story.trim() !== "" || memory.photos.length > 0);

  return (
    <Site>
      <div className="try">
        <div className="hero-words">
          <Heading title="Save the story, not only the photo" />
          <p>
            In fifty years nobody will know who is in the picture. Put photos and words into one page that opens in any
            browser, also without the internet. It is made on your device and sent nowhere.
          </p>
        </div>
        <div className="maker">
          <form className="maker-form" onSubmit={(event) => event.preventDefault()} {...dropped((files) => void add(files))}>
            <Field label="What is it about?" example="Grandmother’s kitchen" value={memory.title} onChange={(title) => change({ title })} />
            <Field label="When and where" example="Summer 1962, Pune" value={memory.when} onChange={(when) => change({ when })} />
            <Field label="Who is in it, with full names" example="Left to right: …" value={memory.who} onChange={(who) => change({ who })} />
            <Field label="The story" example="What happened, and why it matters to you" long value={memory.story} onChange={(story) => change({ story })} />
            {memory.photos.map((photo, index) => (
              <div key={index} className="photo-row">
                <img src={photo.source} alt="" />
                <Field label={`Words for photo ${index + 1}`} value={photo.words} onChange={(words) => caption(index, words)} />
                <Button
                  slim
                  aria-label={`Remove photo ${index + 1}`}
                  onClick={() => change({ photos: memory.photos.filter((_, at) => at !== index) })}
                >
                  Remove
                </Button>
              </div>
            ))}
            {problems.map((problem) => (
              <Notice key={problem} tone="bad">
                {problem}
              </Notice>
            ))}
            <div className="start">
              <FileButton label={memory.photos.length > 0 ? "Add more photos" : "Add photos"} many plain accept="image/*" onFiles={(files) => void add(files)} />
            </div>
          </form>
          <Sheet memory={memory} ready={ready} />
        </div>
        <section className="keep-part" aria-labelledby="memory-know">
          <h2 id="memory-know">Good to know</h2>
          <ul className="more-list">
            <li>
              <h3>Save it before you leave</h3>
              <p>This page forgets what you write. Only what you add to your year stays in this browser.</p>
            </li>
            <li>
              <h3>Then keep the page safe</h3>
              <p>
                It is a file like any other. <Link to="/keep">Cut it into five pieces</Link> and give them to the family.
              </p>
            </li>
            <li>
              <h3>Photos can say where they were taken</h3>
              <p>Many phones write the place into the photo, and it stays in there. Think of that before you share the page.</p>
            </li>
            <li>
              <h3>Paper works too</h3>
              <p>Open the saved page and print it. Good paper has outlived every disk so far.</p>
            </li>
          </ul>
        </section>
      </div>
    </Site>
  );
}

/** What the page will look like, while it is being written. */
function Sheet({ memory, ready }: { memory: Memory; ready: boolean }) {
  const { title, when, who, story, photos } = memory;
  const address = useAddress(useMemo(() => memoryPage(memory, date(new Date().toISOString())), [memory]), "text/html");
  return (
    <div className="maker-side">
      <div className="memory-paper" aria-label="How it will look" role="region">
        <h2 dir="auto">{title || "Your title"}</h2>
        {[when, who].filter(Boolean).map((text) => (
          <p key={text} className="facts" dir="auto">
            {text}
          </p>
        ))}
        <p className="story-words" dir="auto">
          {story || (ready ? "" : "Your words appear here while you write.")}
        </p>
        {photos.map((photo, index) => (
          <figure key={index}>
            <img src={photo.source} alt={photo.words} />
            {photo.words && <figcaption dir="auto">{photo.words}</figcaption>}
          </figure>
        ))}
      </div>
      {ready ? (
        <a className="button primary large" href={address} download={fileName(title, "memory")}>
          <DownloadSimpleIcon size={18} aria-hidden /> Save the page
        </a>
      ) : (
        <p className="quiet">Give it a title, and a story or a photo. Then you can save it.</p>
      )}
      {ready && <ToYear memory={memory} />}
    </div>
  );
}

/** The same memory also lights up today. */
function ToYear({ memory: { title, when, who, story, photos } }: { memory: Memory }) {
  const [done, setDone] = useState<"" | "busy" | "yes" | "no">("");
  async function add() {
    setDone("busy");
    try {
      const date = today();
      const photo = photos[0] && (await smaller(asBlob(photos[0].source)));
      const words = [title, when, who, story].map((text) => text.trim()).filter(Boolean).join("\n");
      const old = (await readDays()).find((day) => day.date === date);
      await keepDays([join(old, { date, question: "", words, photo })]);
      setDone("yes");
    } catch {
      setDone("no");
    }
  }
  return (
    <>
      {done !== "yes" && (
        <Button className="large" busy={done === "busy"} onClick={() => void add()}>
          Light up today with it
        </Button>
      )}
      <p role="status">
        {done === "yes" && (
          <>
            Today shines, with the words and the first photo. <Link to="/year">See your year</Link>
          </>
        )}
        {done === "no" && "This browser could not keep it."}
      </p>
    </>
  );
}
