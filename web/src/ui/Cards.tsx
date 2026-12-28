import { CheckCircleIcon, DownloadSimpleIcon, LockSimpleIcon, LockSimpleOpenIcon, XIcon } from "@phosphor-icons/react";
import { type SyntheticEvent, useEffect, useRef, useState } from "react";

import { many } from "../lib/format";
import { unseal } from "../lib/seal";
import { type Card, type Problem, read } from "../lib/slip39";
import { Button, Notice } from "./kit";

/** Browsers may run a web page or an SVG that comes from here, so only these are shown. The rest is saved. */
const SHOWN: Record<string, string> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  txt: "text/plain",
};

const typeOf = (name: string) => SHOWN[name.split(".").at(-1)!.toLowerCase()] ?? "application/octet-stream";

/** What came out, to look at or to save. */
export function Opened({ name, content }: { name: string; content: Uint8Array<ArrayBuffer> }) {
  const type = typeOf(name);
  const [address, setAddress] = useState<string>();
  useEffect(() => {
    const made = URL.createObjectURL(new Blob([content], { type }));
    setAddress(made);
    return () => URL.revokeObjectURL(made);
  }, [content, type]);
  if (!address) return null;
  return (
    <figure className="opened">
      {type.startsWith("image/") && <img src={address} alt={name} />}
      {type === "text/plain" && content.length < 4000 && <pre>{new TextDecoder().decode(content)}</pre>}
      <figcaption>
        <a className="button primary" href={address} download={name}>
          <DownloadSimpleIcon size={18} aria-hidden /> Save {name}
        </a>
      </figcaption>
    </figure>
  );
}

function explain(wrong: Problem): string {
  switch (wrong.problem) {
    case "words":
      return wrong.unknown.length === 1
        ? `“${wrong.unknown[0]}” is not a word that these cards use. Look at it again.`
        : `These are not words that these cards use: ${wrong.unknown.slice(0, 5).join(", ")}. Look at them again.`;
    case "length":
      return wrong.found < 20
        ? `A card has 20 words, and here are only ${wrong.found}.`
        : `A card has 20 words, and here are ${wrong.found}. Enter one card at a time.`;
    case "typo":
      return "One of the words is wrong, or two are in the wrong order. Compare them with the card one by one.";
    case "groups":
      return "This card comes from another program and needs cards of several groups. Use that program to open the file.";
  }
}

interface OpenWithCardsProps {
  name: string;
  /** The locked file. */
  load: () => Promise<Uint8Array>;
}

/** Collects cards one by one, until there are enough to open a file. */
export function OpenWithCards({ name, load }: OpenWithCardsProps) {
  const [cards, setCards] = useState<Card[]>([]);
  const [text, setText] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [content, setContent] = useState<Uint8Array<ArrayBuffer> | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const needed = cards[0]?.needed;
  const missing = needed === undefined ? 1 : needed - cards.length;

  async function add(event: SyntheticEvent) {
    event.preventDefault();
    if (busy) return;
    const card = read(text);
    if ("problem" in card) return setProblem(explain(card));
    if (cards[0] && cards[0].set !== card.set) return setProblem("This card belongs to another file than the first one.");
    if (cards.some(({ index }) => index === card.index)) return setProblem(`You have entered card ${card.index + 1} already.`);
    const next = [...cards, card];
    setProblem(null);
    setText("");
    setCards(next);
    field.current?.focus();
    if (next.length < card.needed) return;
    setBusy(true);
    try {
      const opened = await unseal(await load(), next);
      if (opened) setContent(opened);
      else setProblem("These cards do not open this file. They belong to another one, or this copy is damaged. If you have another copy, try that.");
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "The locked file could not be read.");
    } finally {
      setBusy(false);
    }
  }

  function drop(card: Card) {
    setCards(cards.filter((one) => one !== card));
    setProblem(null);
  }

  if (content) {
    return (
      <div className="stack">
        <p role="status" className="opened-words">
          <LockSimpleOpenIcon size={24} weight="fill" aria-hidden />
          It is open. This happened only on this device.
        </p>
        <Opened name={name} content={content} />
      </div>
    );
  }
  return (
    <form className="stack" onSubmit={(event) => void add(event)}>
      {cards.length > 0 && (
        <ul className="have-cards">
          {cards.map((card) => (
            <li key={card.index}>
              <CheckCircleIcon size={18} weight="fill" aria-hidden />
              Card {card.index + 1}
              <button type="button" onClick={() => drop(card)}>
                <XIcon size={14} aria-hidden />
                <span className="hidden">Take card {card.index + 1} away</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <p role="status">
        <LockSimpleIcon size={18} weight="fill" aria-hidden />{" "}
        {needed === undefined
          ? "Enter the first card. It says how many you need."
          : missing > 0
            ? `${many(cards.length, "card")} of ${needed}. Still locked. ${missing} more to go.`
            : busy
              ? "Opening…"
              : "Still locked."}
      </p>
      {(missing > 0 || problem) && (
        <div className="field">
          <label htmlFor="card-words">The 20 words of {cards.length ? "the next" : "a"} card</label>
          <textarea
            id="card-words"
            ref={field}
            className="input mono"
            rows={4}
            autoCapitalize="none"
            autoComplete="off"
            autoCorrect="off"
            spellCheck={false}
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              setProblem(null);
            }}
          />
          <p className="hint">In the order on the card. The first four letters of each word are enough.</p>
        </div>
      )}
      {problem && <Notice tone="bad">{problem}</Notice>}
      {(missing > 0 || problem) && (
        <div>
          <Button type="submit" look="primary" busy={busy}>
            Add this card
          </Button>
        </div>
      )}
    </form>
  );
}
