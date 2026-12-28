import { PauseIcon, PlayIcon } from "@phosphor-icons/react";
import { useEffect, useMemo, useState } from "react";

import type { LedgerEvent } from "../api";
import { describe } from "../lib/events";
import { computer, dateTime, sentence } from "../lib/format";
import { replay } from "../lib/replay";
import { Button, StateMark } from "./kit";
import { useScene } from "./useScene";

const PACE = 1900;
/** More would be too small to tell apart. */
const MOST = 9;
const WORDS = { good: "Has a copy", bad: "Damaged", none: "Copy is gone" };

/** The life of a file, to play or to pull through by hand. */
export function TimeMachine({ events }: { events: LedgerEvent[] }) {
  const life = useMemo(() => replay(events), [events]);
  const last = life.moments.length - 1;
  // Null is the newest entry, also when another one arrives.
  const [chosen, setChosen] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const at = Math.min(chosen ?? last, last);

  useEffect(() => {
    if (!playing) return;
    if (at >= last) {
      setPlaying(false);
      return;
    }
    const timer = setTimeout(() => setChosen(at + 1), PACE);
    return () => clearTimeout(timer);
  }, [playing, at, last]);

  if (last < 1 || life.computers.length === 0 || life.computers.length > MOST) return null;
  const { event, held, off, made } = life.moments[at]!;
  const { text, tone } = describe(event);
  return (
    <section className="time" aria-label="Time machine">
      <Computers key={life.computers.length} names={life.computers} held={held} off={off} made={playing ? made : null} />
      <ol className="computers slots">
        {life.computers.map((name) => {
          const has = held[name];
          const away = off.includes(name);
          return (
            <li key={name} className={away || has === "none" || has === "bad" ? "gone" : has ? "holds" : ""}>
              <strong>{/\d+$/.exec(name)?.[0] ?? sentence(computer(name))}</strong>
              <span>{away ? "Switched off" : has ? WORDS[has] : "No copy"}</span>
            </li>
          );
        })}
      </ol>
      <div className="time-words" aria-live={playing ? "off" : "polite"}>
        <StateMark tone={tone}>
          <span className="event-text">{text}</span>
        </StateMark>
        <span className="quiet small">
          {dateTime(event.at)}, step {at + 1} of {last + 1}
        </span>
      </div>
      <div className="time-controls">
        <Button
          look="primary"
          onClick={() => {
            if (!playing && at >= last) setChosen(0);
            setPlaying(!playing);
          }}
        >
          {playing ? <PauseIcon size={18} weight="fill" aria-hidden /> : <PlayIcon size={18} weight="fill" aria-hidden />}
          {playing ? "Pause" : "Play its life"}
        </Button>
        <input
          type="range"
          min={0}
          max={last}
          value={at}
          aria-label="Moment in the life of this file"
          aria-valuetext={`${text}, ${dateTime(event.at)}`}
          onChange={(change) => {
            setPlaying(false);
            setChosen(Number(change.target.value));
          }}
        />
      </div>
    </section>
  );
}

interface ComputersProps {
  names: string[];
  held: Record<string, string>;
  off: string[];
  made: { from: string; to: string } | null;
}

function Computers({ names, held, off, made }: ComputersProps) {
  const machines = useMemo(() => {
    const [from, to] = made ? [names.indexOf(made.from), names.indexOf(made.to)] : [-1, -1];
    return {
      list: names.map((name) => ({ up: !off.includes(name), copy: held[name] === "good" })),
      flying: from >= 0 && to >= 0 ? { from, to } : null,
    };
  }, [names, held, off, made]);
  const labels = names.map((name) => /\d+$/.exec(name)?.[0] ?? name.slice(0, 8));
  const { canvas, drawn } = useScene(machines, { labels, picture: true });
  return drawn === "no" ? null : (
    <div className="stage night">
      <canvas ref={canvas} className={drawn === "yes" ? "racks drawn" : "racks"} aria-hidden />
    </div>
  );
}
