import { CaretLeftIcon, CaretRightIcon, DownloadSimpleIcon, ImageIcon, MicrophoneIcon, PaperPlaneTiltIcon, PlayIcon, SparkleIcon, StopIcon } from "@phosphor-icons/react";
import { Link } from "@tanstack/react-router";
import { type KeyboardEvent, lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";

import { date as shown, many } from "../lib/format";
import { yearPage } from "../lib/paper";
import { QUESTIONS } from "../lib/questions";
import { poster } from "../lib/sky";
import { LONGEST, record, type Recording } from "../lib/voice";
import {
  asText, type Day, dayNumber, forgetDays, holds, inWords, keepDays, level, months, move, readBook, readDays, rows, sameDay, smaller, today, weekday,
} from "../lib/year";
import { dropped, FileButton } from "../ui/files";
import { Button, Heading, Notice } from "../ui/kit";
import { Site } from "../ui/Site";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
// Most visits are for writing one line, and need neither the film nor the sky.
const FilmStage = lazy(async () => ({ default: (await import("../ui/Stage")).FilmStage }));
const SkyStage = lazy(async () => ({ default: (await import("../ui/Stage")).SkyStage }));
const savedAt = (year: string) => Number(localStorage.getItem(`afterlife-book-${year}`) ?? 0);

/** One memory a day. Every day that holds something lights up. */
export function YearPage() {
  const [days, setDays] = useState<ReadonlyMap<string, Day> | null>(null);
  const [chosen, setChosen] = useState(today);
  const [problem, setProblem] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const year = chosen.slice(0, 4);

  useEffect(() => {
    readDays().then(
      (all) => setDays(new Map(all.map((day) => [day.date, day]))),
      () => setProblem("This browser does not let websites keep anything, perhaps because it is a private window. Open the page in a normal window."),
    );
  }, []);

  function keep(changed: Day[]) {
    setDays((old) => {
      const all = new Map(old);
      for (const day of changed) {
        if (level(day) > 0) all.set(day.date, day);
        else all.delete(day.date);
      }
      return all;
    });
    // Asks the browser not to clear it when space runs out. It may say no.
    void navigator.storage?.persist?.();
    return keepDays(changed).then(
      () => setProblem(null),
      () => setProblem("The last change could not be kept. The device may be full. Save your book now, before you close this page."),
    );
  }

  async function bringBack([file]: File[]) {
    const book = readBook(await file!.text().catch(() => ""));
    if (!book) return setProblem(`${file!.name} is not a book that was saved here.`);
    const fresh = book.filter(({ date }) => !days!.has(date));
    await keep(fresh);
    setChosen(book.at(-1)!.date > today() ? today() : book.at(-1)!.date);
    const there = book.length - fresh.length;
    setMessage(`${many(fresh.length, "day")} came back.${there > 0 ? ` ${many(there, "day")} had something already and stayed as before.` : ""}`);
  }

  /** On a phone the day is far below the dots, and a tap would seem to do nothing. */
  function show(date: string) {
    setChosen(date);
    requestAnimationFrame(() => document.querySelector(".day")?.scrollIntoView({ block: "nearest" }));
  }

  const inYear = days ? [...days.values()].filter(({ date }) => date.startsWith(year)).sort((a, b) => a.date.localeCompare(b.date)) : [];
  const row = useMemo(() => rows(days?.keys() ?? [], today()), [days]);

  return (
    <Site>
      <div className="try">
        <div className="hero-words">
          <Heading title="Light up your year" />
          <p>
            One small memory a day: a few words, a photo or a voice. Each one lights up a dot. In the end you have a book
            that nobody else could have written.
          </p>
        </div>
        {problem && <Notice tone="bad">{problem}</Notice>}
        {days && (
          <>
            <section aria-labelledby="year-title" className="year">
              <div className="year-top">
                <h2 id="year-title">{year}</h2>
                <Button square aria-label="The year before" onClick={() => setChosen(`${Number(year) - 1}-12-31`)}>
                  <CaretLeftIcon size={18} aria-hidden />
                </Button>
                {year < today().slice(0, 4) && (
                  <Button square aria-label="The year after" onClick={() => setChosen(year === `${Number(today().slice(0, 4)) - 1}` ? today() : `${Number(year) + 1}-12-31`)}>
                    <CaretRightIcon size={18} aria-hidden />
                  </Button>
                )}
                <Button onClick={() => show(today())}>Write about today</Button>
                <dl>
                  <div>
                    <dt>days this year</dt>
                    <dd>{inYear.length}</dd>
                  </div>
                  <div>
                    <dt>in a row now</dt>
                    <dd>{row.current}</dd>
                  </div>
                  <div>
                    <dt>longest row</dt>
                    <dd>{row.longest}</dd>
                  </div>
                </dl>
              </div>
              <Dots year={Number(year)} days={days} chosen={chosen} onChoose={setChosen} onShow={show} />
              <p className="legend" aria-hidden>
                <span className="day-dot" /> nothing yet <span className="day-dot one" /> one thing <span className="day-dot two" /> two <span className="day-dot three" />{" "}
                words, photo and voice
              </p>
            </section>
            <Alive year={Number(year)} days={days} count={inYear.length} onOpen={show} onProblem={setProblem} />
            <DayPart key={chosen} date={chosen} days={days} onKeep={(day) => void keep([day])} onChoose={setChosen} />
            <Book year={year} days={inYear} onProblem={setProblem} />
            <section className="keep-part" aria-labelledby="back-title">
              <h2 id="back-title">Bring a book back</h2>
              <p>On a new phone or another computer, choose the book you saved. All its days light up again.</p>
              <div className="start">
                <FileButton label="Choose a saved book" accept=".html,text/html" plain onFiles={(files) => void bringBack(files)} />
              </div>
              <p role="status">{message}</p>
            </section>
          </>
        )}
        <section className="keep-part" aria-labelledby="year-know">
          <h2 id="year-know">Good to know</h2>
          <ul className="more-list">
            <li>
              <h3>It is kept in this browser only</h3>
              <p>
                Nothing is sent to us, so we cannot bring it back for you. Browsers sometimes clear what websites keep, and
                Safari may do it after a week without a visit. Save your book often.
              </p>
            </li>
            <li>
              <h3>Others who use this device can read it</h3>
              <p>There is no password on it. On a shared computer, save the book, take it with you, and delete everything here.</p>
            </li>
            <li>
              <h3>An empty day is no failure</h3>
              <p>You can fill any day later. A year with thirty dots is still thirty memories that somebody can read one day.</p>
            </li>
            <li>
              <h3>Keep the book safe</h3>
              <p>
                It is one file. <Link to="/keep">Cut it into five pieces</Link>, and any three of them bring it back.
              </p>
            </li>
          </ul>
          {days && days.size > 0 && (
            <Forget
              count={days.size}
              onForget={() =>
                forgetDays().then(
                  () => {
                    setDays(new Map());
                    setMessage("");
                  },
                  () => setProblem("It could not be deleted. Close other windows with this page and try again."),
                )
              }
            />
          )}
        </section>
      </div>
    </Site>
  );
}

interface AliveProps {
  year: number;
  days: ReadonlyMap<string, Day>;
  count: number;
  onOpen: (date: string) => void;
  onProblem: (problem: string) => void;
}

/** What the dots become: a film, a sky and a picture. */
function Alive({ year, days, count, onOpen, onProblem }: AliveProps) {
  const [open, setOpen] = useState<"" | "film" | "example" | "sky">("");
  const close = () => setOpen("");

  async function share() {
    try {
      const file = new File([await poster(year, days, count)], `My year ${year}.png`, { type: "image/png" });
      if (matchMedia("(pointer: coarse)").matches && navigator.canShare?.({ files: [file] })) return await navigator.share({ files: [file] });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(file);
      link.download = file.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
    } catch (error) {
      if ((error as Error).name !== "AbortError") onProblem("The picture could not be made.");
    }
  }

  return (
    <section aria-label="See your year" className="alive">
      {count > 0 ? (
        <>
          <Button look="primary" className="large" onClick={() => setOpen("film")}>
            <PlayIcon size={18} weight="fill" aria-hidden /> Play my year
          </Button>
          <Button className="large" onClick={() => setOpen("sky")}>
            <SparkleIcon size={18} aria-hidden /> See it as a sky
          </Button>
          <Button className="large" onClick={() => void share()}>
            <ImageIcon size={18} aria-hidden /> Share the dots
          </Button>
          <p className="quiet">The film shows your words, photos and voices. The picture shows only the dots.</p>
        </>
      ) : (
        <>
          <Button look="primary" className="large" onClick={() => setOpen("example")}>
            <PlayIcon size={18} weight="fill" aria-hidden /> Watch an example year
          </Button>
          <p className="quiet">Fill one day, and your own year becomes a film too.</p>
        </>
      )}
      <Suspense>
        {(open === "film" || open === "example") && <FilmStage year={year} days={open === "film" ? days : null} onClose={close} />}
        {open === "sky" && (
          <SkyStage
            year={year}
            days={days}
            onClose={close}
            onOpen={(date) => {
              close();
              onOpen(date);
            }}
          />
        )}
      </Suspense>
    </section>
  );
}

interface DotsProps {
  year: number;
  days: ReadonlyMap<string, Day>;
  chosen: string;
  onChoose: (date: string) => void;
  onShow: (date: string) => void;
}

const STEPS: Record<string, number> = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: -7, ArrowRight: 7 };

/** Every day is a dot, every column a week. One stop for the Tab key, and arrows from there. */
function Dots({ year, days, chosen, onChoose, onShow }: DotsProps) {
  const chart = useRef<HTMLDivElement>(null);
  const now = today();
  function steer(event: KeyboardEvent) {
    const step = STEPS[event.key];
    if (!step) return;
    event.preventDefault();
    const next = move(chosen, step);
    if (next > now || !next.startsWith(`${year}`)) return;
    onChoose(next);
    chart.current?.querySelector<HTMLElement>(`[data-day="${next}"]`)?.focus();
  }
  return (
    <div ref={chart} className="months" role="group" aria-label={`The days of ${year}. Move with the arrow keys.`} onKeyDown={steer}>
      {months(year).map((dates, month) => (
        <div key={month} className="month">
          <p aria-hidden>{MONTHS[month]}</p>
          <div>
            {dates.map((date, index) => (
              <button
                key={date}
                type="button"
                data-day={date}
                className={["day-dot", ["", "one", "two", "three"][level(days.get(date))], date === now && "now"].filter(Boolean).join(" ")}
                style={index === 0 ? { gridRowStart: weekday(date) + 1 } : undefined}
                tabIndex={date === chosen ? 0 : -1}
                aria-pressed={date === chosen}
                aria-label={`${inWords(date)}, ${holds(days.get(date))}`}
                title={`${inWords(date)}: ${holds(days.get(date))}`}
                disabled={date > now}
                onClick={() => onShow(date)}
              />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function useBlob(blob?: Blob): string | undefined {
  const [address, setAddress] = useState<string>();
  useEffect(() => {
    if (!blob) return setAddress(undefined);
    const made = URL.createObjectURL(blob);
    setAddress(made);
    return () => URL.revokeObjectURL(made);
  }, [blob]);
  return address;
}

interface DayPartProps {
  date: string;
  days: ReadonlyMap<string, Day>;
  onKeep: (day: Day) => void;
  onChoose: (date: string) => void;
}

/** What one day holds. It is kept while it is being written, so there is nothing to forget. */
function DayPart({ date, days, onKeep, onChoose }: DayPartProps) {
  const kept = days.get(date);
  const [turn, setTurn] = useState(0);
  const [problem, setProblem] = useState<string | null>(null);
  const [asked, setAsked] = useState("");
  const question = turn === 0 && kept?.question ? kept.question : QUESTIONS[(dayNumber(date) + turn) % QUESTIONS.length]!;
  const day: Day = kept ?? { date, question, words: "", changed: 0 };
  // A recording can finish after more words were written.
  const latest = useRef(day);
  latest.current = day;
  const change = (part: Partial<Day>) => onKeep({ ...latest.current, question, ...part, changed: Date.now() });
  const photo = useBlob(day.photo);
  const voice = useBlob(day.voice);
  const before = sameDay(days.values(), date);

  async function add([file]: File[]) {
    try {
      change({ photo: await smaller(file!) });
      setProblem(null);
    } catch {
      setProblem(`${file!.name} is not a photo that this browser can open. Save it as JPEG first.`);
    }
  }

  async function send() {
    try {
      if (navigator.share) await navigator.share({ text: question });
      else {
        await navigator.clipboard.writeText(question);
        setAsked("Copied. Paste it into a message.");
      }
    } catch (error) {
      // Closing the list of apps is not a problem.
      if ((error as Error).name !== "AbortError") setAsked("This browser could not send it.");
    }
  }

  return (
    <section className="day" aria-labelledby="day-title" {...dropped((files) => void add(files))}>
      <div className="day-words">
        <h2 id="day-title">{date === today() ? "Today" : inWords(date)}</h2>
        <label className="field">
          <span className="question">{question}</span>
          <textarea
            className="input"
            dir="auto"
            rows={7}
            placeholder="Answer it, or write something else"
            value={day.words}
            onChange={(event) => change({ words: event.target.value })}
          />
        </label>
        <div className="start">
          <Button
            onClick={() => {
              const next = turn + 1;
              setTurn(next);
              if (kept) onKeep({ ...kept, question: QUESTIONS[(dayNumber(date) + next) % QUESTIONS.length]!, changed: Date.now() });
            }}
          >
            Another question
          </Button>
          <Button onClick={() => void send()}>
            <PaperPlaneTiltIcon size={18} aria-hidden /> Ask somebody
          </Button>
        </div>
        <p role="status" className="quiet">
          {asked || (kept ? `Kept in this browser: ${holds(kept)}.` : "Kept in this browser while you write.")}
        </p>
      </div>
      <div className="day-side">
        {photo ? (
          <figure>
            <img src={photo} alt={`Your photo of ${inWords(date)}`} />
            <Button slim onClick={() => change({ photo: undefined })}>
              Remove the photo
            </Button>
          </figure>
        ) : (
          <FileButton label="Add a photo" accept="image/*" plain onFiles={(files) => void add(files)} />
        )}
        {voice ? (
          <div className="voice">
            <audio controls src={voice} aria-label={`The voice of ${inWords(date)}`} />
            <Button slim onClick={() => change({ voice: undefined })}>
              Remove the voice
            </Button>
          </div>
        ) : (
          <Recorder onVoice={(sound) => change({ voice: sound })} onProblem={setProblem} />
        )}
        {problem && <Notice tone="bad">{problem}</Notice>}
        {before.length > 0 && (
          <div className="before">
            <h3>On this day</h3>
            <ul>
              {before.map((old) => (
                <li key={old.date}>
                  <button type="button" onClick={() => onChoose(old.date)}>
                    <strong>{old.date.slice(0, 4)}</strong> <span dir="auto">{old.words.trim().slice(0, 140) || holds(old)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}

function Recorder({ onVoice, onProblem }: { onVoice: (sound: Blob) => void; onProblem: (problem: string | null) => void }) {
  const [recording, setRecording] = useState<Recording | null>(null);
  const [seconds, setSeconds] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!recording) return;
    const clock = setInterval(() => setSeconds((old) => old + 1), 1000);
    // Leaving the day ends the recording and keeps it.
    return () => {
      clearInterval(clock);
      recording.stop();
    };
  }, [recording]);
  useEffect(() => {
    if (seconds >= LONGEST) recording?.stop();
  }, [seconds, recording]);

  async function start() {
    onProblem(null);
    setBusy(true);
    try {
      const started = await record();
      setSeconds(0);
      setRecording(started);
      setBusy(false);
      onVoice(await started.done);
    } catch (error) {
      onProblem(
        (error as Error).name === "NotAllowedError"
          ? "The browser may not use the microphone. Allow it in the browser, then try again."
          : "The recording did not work. Is there a microphone?",
      );
    } finally {
      setRecording(null);
      setBusy(false);
    }
  }

  return recording ? (
    <Button className="large recording" onClick={recording.stop}>
      <StopIcon size={18} weight="fill" aria-hidden /> Stop, {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}
    </Button>
  ) : (
    <Button className="large" busy={busy} onClick={() => void start()}>
      <MicrophoneIcon size={18} aria-hidden /> Record a voice
    </Button>
  );
}

function Book({ year, days, onProblem }: { year: string; days: Day[]; onProblem: (problem: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(0);
  const last = Math.max(saved, savedAt(year));
  const missing = days.filter(({ changed }) => changed > last).length;

  async function save() {
    setBusy(true);
    try {
      const time = Date.now();
      const ready = await Promise.all(
        days.map(async ({ photo, voice, ...day }) => ({ ...day, photo: photo && (await asText(photo)), voice: voice && (await asText(voice)) })),
      );
      const address = URL.createObjectURL(new Blob([yearPage(Number(year), ready, shown(new Date().toISOString()))], { type: "text/html" }));
      const link = document.createElement("a");
      link.href = address;
      link.download = `My year ${year}.html`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(address), 60_000);
      localStorage.setItem(`afterlife-book-${year}`, String(time));
      setSaved(time);
    } catch {
      onProblem("The book could not be made. There may be too little memory. Close other windows and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="keep-part" aria-labelledby="book-title">
      <h2 id="book-title">Your year as a book</h2>
      <p>One file with the dots, the words, the photos and the voices. It opens in any browser, also without the internet.</p>
      {days.length > 0 ? (
        <>
          <div className="start">
            <Button look="primary" className="large" busy={busy} onClick={() => void save()}>
              <DownloadSimpleIcon size={18} aria-hidden /> Save the book of {year}
            </Button>
          </div>
          <p role="status">
            {missing > 0 ? `${many(missing, "day")} ${missing === 1 ? "is" : "are"} not in a saved book yet.` : "Every day is in the book you saved last."}
          </p>
        </>
      ) : (
        <p className="quiet">Fill one day of {year}, and you can save it.</p>
      )}
    </section>
  );
}

function Forget({ count, onForget }: { count: number; onForget: () => Promise<void> }) {
  const [sure, setSure] = useState(false);
  return (
    <div className="start">
      {sure ? (
        <>
          <Button look="danger" onClick={() => void onForget().then(() => setSure(false))}>
            Yes, delete {many(count, "day")} for ever
          </Button>
          <Button onClick={() => setSure(false)}>Keep them</Button>
        </>
      ) : (
        <Button onClick={() => setSure(true)}>Delete everything here</Button>
      )}
    </div>
  );
}
