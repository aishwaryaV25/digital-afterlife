import { ArrowCounterClockwiseIcon, HandWavingIcon, PauseIcon, PlayIcon, UsersIcon } from "@phosphor-icons/react";
import { useEffect, useMemo, useState } from "react";

import { date, many } from "../lib/format";
import { type Course, dayAfter, dayAt, type Moment, moments, type Rules, span, stateOn } from "../lib/handover";
import { Button } from "./kit";

const SHOWN = 6;
/** How long the way from one moment to the next takes when it plays by itself. */
const STEP = 1800;
const START: Course = { seen: 0, said: null };

interface Props {
  rules: Rules;
  /** How many trusted people have to agree, or 0 if only silence counts. */
  needed: number;
}

/** Lets time pass, to see what a plan would do. Nothing here is real, and nothing is sent. */
export function TimeTravel({ rules, needed }: Props) {
  const [today] = useState(() => new Date());
  const [course, setCourse] = useState(START);
  const [place, setPlace] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [stopped, setStopped] = useState(false);
  const list = useMemo(() => moments(rules, course, today), [rules, course, today]);
  const end = list.length - 1;
  const at = Math.min(place, end);
  const day = dayAt(at, list);
  const { state, left, open } = stateOn(day, rules, course, today);

  useEffect(() => {
    if (!playing) return;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let before = performance.now();
    let frame = 0;
    const move = (now: number) => {
      // The first frame can carry a time from just before this began.
      const step = Math.max(0, now - before) / STEP;
      if (!still || step >= 1) {
        // A slow computer plays it more slowly, rather than leaving out the wait.
        setPlace((old) => Math.min(end, still ? Math.floor(old) + 1 : old + Math.min(step, 0.1)));
        before = now;
      }
      frame = requestAnimationFrame(move);
    };
    frame = requestAnimationFrame(move);
    return () => cancelAnimationFrame(frame);
  }, [playing, end]);
  useEffect(() => {
    if (at >= end) setPlaying(false);
  }, [at, end]);

  function begin(next: Course, wasStopped = false) {
    setCourse(next);
    setPlace(0);
    setPlaying(false);
    setStopped(wasStopped);
  }

  /** The place on the slider that stands for this day. */
  function say() {
    const next = { ...course, said: day };
    const around = moments(rules, next, today);
    setCourse(next);
    setPlace(around.findIndex(({ kind }) => kind === "waiting"));
    setPlaying(false);
    setStopped(false);
  }

  const when = date(dayAfter(today, day).toISOString());
  const silence = day - course.seen;
  const story =
    state === "done"
      ? "Your files are with the people you chose."
      : state === "started"
        ? `${course.said !== null && course.said <= day ? "Your people say that you are gone." : `You have not signed in for ${span(rules.silent_days)}.`} Files open in ${many(left, "day")}, unless you sign in.`
        : stopped && silence === 0
          ? "You signed in, so it stopped. The wait begins again."
          : silence === 0
            ? "You signed in today. The envelopes stay closed."
            : `You last signed in ${many(silence, "day")} ago. That is not long enough for anything to happen.`;

  return (
    <section className="time-travel night" aria-label="What would happen">
      <div className="time-now">
        <p className="time-date">{when}</p>
        <p role="status">{story}</p>
      </div>
      <ul className="envelopes">
        {rules.gifts.slice(0, SHOWN).map((gift, index) => (
          <li key={index} className={open[index] ? "envelope open" : "envelope"}>
            <div className="envelope-body" aria-hidden>
              <span className="envelope-letter">{gift.what ?? "Everything"}</span>
              <span className="envelope-front" />
              <span className="envelope-flap" />
              <span className="envelope-name">{gift.person}</span>
            </div>
            <p className="small">
              <span className="hidden">
                {gift.person}: {gift.what ?? "everything"}.{" "}
              </span>
              {open[index] ? "Can open it" : gift.opens_on ? `Opens on ${date(gift.opens_on)}` : "Opens when you are gone"}
            </p>
          </li>
        ))}
      </ul>
      {rules.gifts.length > SHOWN && <p className="quiet small">And {rules.gifts.length - SHOWN} more</p>}
      <div className="time-slider">
        <label htmlFor="time">Drag to let time pass</label>
        <input
          id="time"
          type="range"
          min={0}
          max={end}
          step={0.01}
          value={at}
          aria-valuetext={`${when}. ${story}`}
          onChange={(event) => {
            setPlaying(false);
            setStopped(false);
            setPlace(Number(event.target.value));
          }}
        />
        <ol className="time-marks">
          {list.map((moment, index) => (
            <li key={`${moment.kind}${moment.day}`} className={at >= index ? "passed" : ""} style={{ left: `${(index / end) * 100}%` }}>
              <span className="hidden">{NAMES[moment.kind]}</span>
            </li>
          ))}
        </ol>
      </div>
      <div className="actions">
        {at >= end ? (
          <Button onClick={() => begin(START)}>
            <ArrowCounterClockwiseIcon size={18} aria-hidden />
            Start again
          </Button>
        ) : (
          <Button look="primary" onClick={() => setPlaying(!playing)}>
            {playing ? <PauseIcon size={18} weight="fill" aria-hidden /> : <PlayIcon size={18} weight="fill" aria-hidden />}
            {playing ? "Pause" : "Play"}
          </Button>
        )}
        {state !== "done" && silence > 0 && (
          <Button onClick={() => begin({ seen: day, said: null }, state === "started")}>
            <HandWavingIcon size={18} aria-hidden />
            Pretend that I sign in
          </Button>
        )}
        {state === "resting" && needed > 0 && (
          <Button onClick={say}>
            <UsersIcon size={18} aria-hidden />
            {needed === 1 ? "Pretend that one person says I am gone" : `Pretend that ${needed} people say I am gone`}
          </Button>
        )}
      </div>
    </section>
  );
}

const NAMES: Record<Moment["kind"], string> = {
  seen: "Your last visit",
  waiting: "The waiting time begins",
  opened: "Your files are passed on",
  date: "A date that you chose",
};
