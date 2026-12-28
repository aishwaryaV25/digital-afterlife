import {
  CheckCircleIcon,
  DownloadSimpleIcon,
  LockSimpleIcon,
  LockSimpleOpenIcon,
  PrinterIcon,
  UploadSimpleIcon,
} from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useBlocker } from "@tanstack/react-router";
import { type ChangeEvent, type ReactNode, type SyntheticEvent, useEffect, useMemo, useRef, useState } from "react";

import { type Me, newAttempt, upload } from "../api";
import { bytes as inBytes, date, many } from "../lib/format";
import { fingerprint } from "../lib/proof";
import { isSealed, MOST, seal, type Sealed, unlockedName, unseal } from "../lib/seal";
import { type Card, read } from "../lib/slip39";
import { me, refresh } from "../live";
import { Opened, OpenLockedFile } from "../ui/Cards";
import { Button, Heading, Notice } from "../ui/kit";
import { Site } from "../ui/Site";
import { complain } from "../ui/toast";

const MOST_PEOPLE = 8;
const LOSE =
  "Do you have the locked file, and all the cards on paper? We keep neither. If you go on without them, this lock cannot be opened again.";
const LETTER = "Dear family,\n\nThe keys to the boat are behind the blue tin.\nLook after each other.\n";

interface Chosen {
  name: string;
  content: Uint8Array<ArrayBuffer>;
}

/** Locks a file so that only several people together can open it. Everything happens in the browser. */
export function SealPage() {
  return (
    <Site>
      <div className="try seal">
        <div className="hero-words">
          <Heading title="Lock a file so that only your people together can open it" />
          <p>
            You get a locked file, and cards with 20 words each. Give every person one card. One card opens nothing. Enough
            of them together open the file. We never see the file or the words.
          </p>
        </div>
        <Lock />
        <Unlock />
        <section className="seal-part" aria-labelledby="seal-know">
          <h2 id="seal-know">Good to know</h2>
          <ul className="more-list">
            <li>
              <h3>Lost cards</h3>
              <p>With 5 cards of which 3 are needed, two can be lost. If more are lost, nobody can open the file. We cannot either.</p>
            </li>
            <li>
              <h3>Paper is best</h3>
              <p>Print the cards or write them down. A photo of a card on a phone can be copied without anyone noticing.</p>
            </li>
            <li>
              <h3>It works without this website</h3>
              <p>
                Keep the <OpeningPage>opening page</OpeningPage> next to the locked file. It is one small file that opens
                locked files in the browser of a computer, without internet. Other programs can do it too, because the file
                and the cards follow two public standards. Each card says how.
              </p>
            </li>
            <li>
              <h3>The name is not locked</h3>
              <p>Everyone who gets the locked file can read what it is called. Rename it first if the name says too much.</p>
            </li>
          </ul>
        </section>
      </div>
    </Site>
  );
}

// --- locking ----------------------------------------------------------------------------------------------

function Lock() {
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const [people, setPeople] = useState(5);
  const [needed, setNeeded] = useState(3);
  const [names, setNames] = useState<string[]>([]);
  const [sealed, setSealed] = useState<Sealed | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // Whether the person has said that they have both the locked file and the cards.
  const [safe, setSafe] = useState(false);
  // Counts what was begun last. A file that took long to read must not push away the cards of another one.
  const turn = useRef(0);

  async function pick(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || busy || (sealed && !safe && !window.confirm(LOSE))) return;
    const now = ++turn.current;
    setProblem(null);
    if (file.size === 0) return setProblem("This file is empty. Try another one.");
    if (file.size > MOST) return setProblem(`This file is ${inBytes(file.size)}. Choose one below ${inBytes(MOST)}.`);
    try {
      const content = new Uint8Array(await file.arrayBuffer());
      if (now !== turn.current) return;
      if (isSealed(content)) return setProblem("This file is locked already. You can open it further down.");
      setChosen({ name: file.name, content });
      setSealed(null);
      setSafe(false);
    } catch {
      if (now === turn.current) setProblem("This browser could not read that file. Try another one.");
    }
  }

  async function lock(event: SyntheticEvent) {
    event.preventDefault();
    if (!chosen || busy) return;
    turn.current += 1;
    setBusy(true);
    setProblem(null);
    try {
      setSealed(await seal(chosen.name, chosen.content, people, needed));
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "This browser could not lock the file.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="seal-part" aria-labelledby="lock-title">
      <h2 id="lock-title">Lock a file</h2>
      <div className="start">
        <label className={chosen ? "button large file-button" : "button primary large file-button"}>
          {chosen ? "Choose another file" : "Choose a file"}
          <input type="file" className="hidden" disabled={busy} onChange={(event) => void pick(event)} />
        </label>
        {!chosen && (
          <Button
            className="large"
            onClick={() => {
              turn.current += 1;
              setChosen({ name: "letter.txt", content: new TextEncoder().encode(LETTER) });
              setProblem(null);
            }}
          >
            Use a sample letter
          </Button>
        )}
      </div>
      {problem && <Notice tone="bad">{problem}</Notice>}
      {chosen && !sealed && (
        <form className="seal-form" onSubmit={(event) => void lock(event)}>
          <p>
            <strong>{chosen.name}</strong> <span className="quiet">{inBytes(chosen.content.length)}</span>
          </p>
          <div className="field">
            <label htmlFor="people">How many people get a card?</label>
            <select
              id="people"
              className="input"
              value={people}
              onChange={(event) => {
                const next = Number(event.target.value);
                setPeople(next);
                setNeeded(Math.min(needed, next));
              }}
            >
              {Array.from({ length: MOST_PEOPLE - 1 }, (_, index) => (
                <option key={index}>{index + 2}</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="together">How many of them must come together?</label>
            <select id="together" className="input" value={needed} onChange={(event) => setNeeded(Number(event.target.value))}>
              {Array.from({ length: people - 1 }, (_, index) => (
                <option key={index}>{index + 2}</option>
              ))}
            </select>
            <p className="hint">
              {people === needed
                ? "Every card is needed. If one is lost, the file stays locked for ever."
                : `${people - needed === 1 ? "One card" : `${people - needed} cards`} can be lost, and it still opens.`}
            </p>
          </div>
          <details className="more">
            <summary>Write names on the cards</summary>
            <div className="card-names">
              {Array.from({ length: people }, (_, index) => (
                <input
                  key={index}
                  className="input"
                  aria-label={`Name on card ${index + 1}`}
                  placeholder={`Card ${index + 1}`}
                  maxLength={40}
                  autoComplete="off"
                  value={names[index] ?? ""}
                  onChange={(event) =>
                    setNames(Array.from({ length: MOST_PEOPLE }, (_, at) => (at === index ? event.target.value : (names[at] ?? ""))))
                  }
                />
              ))}
            </div>
          </details>
          <div>
            <Button type="submit" look="primary" className="large" busy={busy}>
              <LockSimpleIcon size={18} weight="fill" aria-hidden />
              {busy ? "Locking…" : "Lock it"}
            </Button>
          </div>
        </form>
      )}
      {sealed && <Locked sealed={sealed} names={names} safe={safe} onSafe={setSafe} />}
    </section>
  );
}

interface LockedProps {
  sealed: Sealed;
  names: readonly string[];
  safe: boolean;
  onSafe: (safe: boolean) => void;
}

function Locked({ sealed, names, safe, onSafe }: LockedProps) {
  const address = useMemo(() => URL.createObjectURL(new Blob([sealed.locked], { type: "application/octet-stream" })), [sealed]);
  useEffect(() => () => URL.revokeObjectURL(address), [address]);
  const total = sealed.cards.length;
  // A click on Print does not mean that paper came out. Only the person can know, so they are asked.
  useBlocker({ disabled: safe, enableBeforeUnload: !safe, shouldBlockFn: () => !window.confirm(LOSE) });

  return (
    <div className="stack">
      <p role="status">
        <strong>It is locked.</strong> Save the file and print the cards now. We keep neither, so they are gone when you close
        this page.
      </p>
      <div className="start">
        <a className="button primary large" href={address} download={sealed.name}>
          <DownloadSimpleIcon size={18} aria-hidden />
          Save the locked file
        </a>
        <Button look="primary" className="large" onClick={() => window.print()}>
          <PrinterIcon size={18} aria-hidden />
          Print the {total} cards
        </Button>
        <OpeningPage className="button large">
          <DownloadSimpleIcon size={18} aria-hidden />
          Save the opening page
        </OpeningPage>
        <KeepHere sealed={sealed} />
      </div>
      <p className="hint">
        Give everyone the opening page together with the locked file. It opens the file on a computer, without internet and
        without this website. Try it once yourself.
      </p>
      <label className="choice have-both">
        <input type="checkbox" checked={safe} onChange={(event) => onSafe(event.target.checked)} />
        I have the locked file, and all {total} cards on paper
      </label>
      <Table sealed={sealed} names={names} />
      <div className="paper-cards" aria-hidden>
        {sealed.cards.map((words, index) => (
          <Paper key={words} words={words} index={index} sealed={sealed} name={names[index]?.trim() ?? ""} />
        ))}
      </div>
    </div>
  );
}

/** For someone with an account that can add files. The archive gets the locked file and never the cards. */
function KeepHere({ sealed }: { sealed: Sealed }) {
  const person = useQuery(me).data;
  const [attempt] = useState(newAttempt);
  const keep = useMutation({
    mutationFn: async (owner: Me) => {
      const form = new FormData();
      form.set("title", sealed.name);
      form.set("sha256", await fingerprint(new Blob([sealed.locked])));
      form.set("file", new File([sealed.locked], sealed.name));
      return upload("/assets", form, { person: owner.id, attempt, onProgress: () => {} });
    },
    onSuccess: () => refresh("assets"),
    onError: complain,
  });
  if (!person || person.role === "reader") return null;
  // In a new tab, because the cards on this page have to stay until they are printed.
  if (keep.data) {
    return (
      <Link to="/asset/$id" params={{ id: keep.data.id }} search={{}} target="_blank" className="button large">
        <CheckCircleIcon size={18} weight="fill" aria-hidden />
        Kept in the archive. Look at it
      </Link>
    );
  }
  return (
    <Button className="large" busy={keep.isPending} onClick={() => keep.mutate(person)}>
      <UploadSimpleIcon size={18} aria-hidden />
      Keep the locked file in the archive
    </Button>
  );
}

/** The cards lie on a table. Picking up enough of them opens the file, as it would with real people. */
function Table({ sealed, names }: { sealed: Sealed; names: readonly string[] }) {
  const [held, setHeld] = useState<ReadonlySet<number>>(new Set());
  const [content, setContent] = useState<Uint8Array<ArrayBuffer> | null>(null);
  const missing = sealed.needed - held.size;

  useEffect(() => {
    let current = true;
    setContent(null);
    if (held.size < sealed.needed) return;
    const cards = [...held].map((index) => read(sealed.cards[index]!)).filter((card): card is Card => "set" in card);
    void unseal(sealed.locked, cards).then((opened) => current && setContent(opened));
    return () => {
      current = false;
    };
  }, [held, sealed]);

  return (
    <div className="stack">
      <div>
        <h3>See for yourself</h3>
        <p>Pick up some cards, as if those people had come together.</p>
      </div>
      <div className="card-table night">
        <ul>
          {sealed.cards.map((words, index) => {
            const name = names[index]?.trim();
            return (
              <li key={words}>
                <button
                  type="button"
                  aria-pressed={held.has(index)}
                  onClick={() => {
                    const next = new Set(held);
                    if (!next.delete(index)) next.add(index);
                    setHeld(next);
                  }}
                >
                  <strong>{name || `Card ${index + 1}`}</strong>
                  <span className="card-words" aria-hidden>
                    {words.split(" ").map((word, place) => (
                      <span key={place}>{word}</span>
                    ))}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        <p role="status">
          {content ? <LockSimpleOpenIcon size={24} weight="fill" aria-hidden /> : <LockSimpleIcon size={24} weight="fill" aria-hidden />}
          {content
            ? "Open."
            : held.size === 0
              ? `Locked. Any ${sealed.needed} cards open it.`
              : missing > 0
                ? `${many(held.size, "card")}. Still locked, and nobody can tell anything about the file. ${missing} more to go.`
                : "Opening…"}
        </p>
      </div>
      {content && <Opened name={unlockedName(sealed.name)} content={content} />}
    </div>
  );
}

interface PaperProps {
  words: string;
  index: number;
  sealed: Sealed;
  name: string;
}

/**
 * Only printed. It has to make sense to someone who finds it in thirty years. The command has names of its own, because
 * "$" in a name could mean something else there, and an empty folder, because it writes over a file without asking.
 */
function Paper({ words, index, sealed, name }: PaperProps) {
  return (
    <article>
      <h2>
        Card {index + 1} of {sealed.cards.length}
        {name && ` for ${name}`}
      </h2>
      <p>
        This card helps to open the locked file “{sealed.name}”. It takes any {sealed.needed} of the {sealed.cards.length} cards.
        One alone opens nothing. Keep it safe, and do not show it to anyone else.
      </p>
      <ol>
        {words.split(" ").map((word, place) => (
          <li key={place}>{word}</li>
        ))}
      </ol>
      <p>
        To open the file, bring {sealed.needed} cards together. Then open the page{" "}
        <span className="whole">“open-locked-file.html”</span> on a computer. It should be next to the locked file, and it needs
        no internet. If it is missing, look at {location.origin}/seal, but only if you are sure who runs that website.
      </p>
      <p>
        It also works without us. The cards follow the standard SLIP-39 and the file follows age. The program “shamir
        recover” (Python package shamir-mnemonic) turns the cards into a password of 32 letters and numbers. Copy the locked
        file into an empty folder, and call it “locked.age”. There, this asks for the password:{" "}
        <span className="mono whole">age --decrypt -o opened locked.age</span>. Then rename “opened” to “
        {unlockedName(sealed.name)}”.
      </p>
      <p>Made on {date(new Date().toISOString())}</p>
    </article>
  );
}

// --- opening ----------------------------------------------------------------------------------------------

function Unlock() {
  return (
    <section className="seal-part" aria-labelledby="unlock-title">
      <h2 id="unlock-title">Open a locked file</h2>
      <p>
        You need the locked file, and enough people with their cards. The <OpeningPage>opening page</OpeningPage> does the
        same without internet.
      </p>
      <OpenLockedFile />
    </section>
  );
}

/** One file that opens locked files without this website. Made by vite.open.config.ts. */
function OpeningPage({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <a className={className} href="/open-locked-file.html" download>
      {children}
    </a>
  );
}
