import { CheckCircleIcon, WarningCircleIcon } from "@phosphor-icons/react";
import { useState } from "react";

const COMPUTERS = [0, 1, 2, 3, 4];
const PHOTO_MB = 10;

/** Which computers have a part of the photo, how many parts bring it back, and how much space all of them take. */
const WAYS = [
  { id: "three", name: "Three copies", part: "copy", parts: "copies", on: [0, 2, 4], enough: 1, times: 3 },
  { id: "five", name: "Five copies", part: "copy", parts: "copies", on: COMPUTERS, enough: 1, times: 5 },
  { id: "pieces", name: "Five pieces, any three rebuild it", part: "piece", parts: "pieces", on: COMPUTERS, enough: 3, times: 5 / 3 },
] as const;

type Way = (typeof WAYS)[number];

function outcome({ on, enough, part, parts }: Way, off: ReadonlySet<number>): string {
  const left = on.filter((at) => !off.has(at)).length;
  if (off.size === 0) return "The photo opens. Now switch some computers off.";
  if (left === 0) return `The photo is gone. No ${part} of it is left.`;
  const count = `${left} of ${on.length} ${parts} ${left === 1 ? "is" : "are"} left`;
  if (left < enough) return `The photo is gone. Only ${count}, and it takes ${enough}.`;
  return `The photo still opens. ${count}${enough > 1 ? `, and ${enough} are enough` : ""}.`;
}

/** The ways to keep a file, to compare by switching computers off instead of by reading a table. */
export function Strength() {
  const [way, setWay] = useState<Way>(WAYS[0]);
  const [off, setOff] = useState<ReadonlySet<number>>(new Set());
  const opens = way.on.filter((at) => !off.has(at)).length >= way.enough;

  return (
    <div className="strength">
      <fieldset className="ways">
        <legend>Keep a {PHOTO_MB} MB photo as</legend>
        {WAYS.map((option) => (
          <label key={option.id} className="choice">
            <input type="radio" name="way" checked={option === way} onChange={() => setWay(option)} />
            <strong>{option.name}</strong>
            <span>
              Takes {Math.round(option.times * PHOTO_MB)} MB. Survives losing any {option.on.length - option.enough}{" "}
              computers at once.
            </span>
            <span className="space" style={{ width: `${option.times * 20}%` }} aria-hidden />
          </label>
        ))}
      </fieldset>
      <div className="switches">
        <ol className="computers">
          {COMPUTERS.map((at) => {
            const gone = off.has(at);
            const has = (way.on as readonly number[]).includes(at);
            return (
              <li key={at}>
                <button
                  type="button"
                  className={gone ? "gone" : has ? "holds" : ""}
                  onClick={() => {
                    const next = new Set(off);
                    if (!next.delete(at)) next.add(at);
                    setOff(next);
                  }}
                >
                  <strong>
                    <span className="hidden">{gone ? "Switch on computer " : "Switch off computer "}</span>
                    {at + 1}
                  </strong>
                  <span>{gone ? "Off" : has ? `Has a ${way.part}` : "Empty"}</span>
                </button>
              </li>
            );
          })}
        </ol>
        <p role="status" className={opens ? "verdict" : "verdict lost"}>
          {opens ? <CheckCircleIcon size={28} weight="fill" aria-hidden /> : <WarningCircleIcon size={28} weight="fill" aria-hidden />}
          <span>{outcome(way, off)}</span>
        </p>
        <p className="quiet">
          This is the worst case: all of them fail at the same moment. When one fails at a time, the lost {way.part} is
          made again on another computer if there is room, so the file can live through many more.
        </p>
      </div>
    </div>
  );
}
