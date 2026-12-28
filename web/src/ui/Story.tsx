import { ArrowCounterClockwiseIcon, ArrowDownIcon } from "@phosphor-icons/react";
import { Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";

import { copiesOf, destroy, FLIGHT, fresh, land, type Machines, repair, replace, say } from "../lib/machines";
import { Button, Heading } from "./kit";
import { Start } from "./Site";
import { useScene } from "./useScene";

const NOTICED_AFTER = 1700;
const LABELS = fresh.list.map((_, at) => `${at + 1}`);
const LAST = 4;

const before: Machines = { ...fresh, list: fresh.list.map(({ up }) => ({ up, copy: false })) };
const hurt = destroy(fresh, 2);
const mending: Machines = { ...hurt, flying: repair(hurt) };

/** What is seen while each part of the story is read. In the last one the visitor decides. */
const SCENES = [before, fresh, hurt, mending];

const PARTS = [
  {
    title: "One file becomes three",
    text: "Each copy goes to another computer, in another place. One fire or one broken disk cannot take them all.",
  },
  {
    title: "Then a computer dies",
    text: "Sooner or later, every disk does. The copy on it is gone, and usually nobody notices.",
  },
  {
    title: "It heals itself",
    text: "Every copy is checked again and again. The loss is found, and a new copy is made from a good one.",
  },
];

/** The front page. Scrolling tells what the project does, and then hands over the hammer. */
export function Story() {
  const place = useRef<HTMLElement>(null);
  const [part, setPart] = useState(0);
  const [healed, setHealed] = useState(false);
  const [mine, setMine] = useState(fresh);
  const press = (at: number) => setMine((now) => (now.list[at]!.up ? destroy(now, at) : replace(now, at)));

  const seen = part === LAST ? mine : part === 3 && healed ? land(mending) : SCENES[part]!;
  const { canvas, drawn, look } = useScene(seen, {
    labels: LABELS,
    picture: true,
    story: true,
    onPick: (at) => part === LAST && press(at),
  });

  useEffect(() => {
    let waiting = 0;
    const read = () => {
      waiting = 0;
      // Between two parts of the text, the camera is between their two places.
      const away = [...place.current!.querySelectorAll(".chapter")].map((chapter) => {
        const { top, height } = chapter.getBoundingClientRect();
        return top + height / 2 - innerHeight / 2;
      });
      const next = away.findIndex((distance) => distance > 0);
      const [above, below] = [away[next - 1], away[next]];
      const where = next < 0 ? LAST : above === undefined ? 0 : next - 1 + -above / (below! - above);
      look(where);
      setPart(Math.round(where));
    };
    const scrolled = () => {
      waiting ||= requestAnimationFrame(read);
    };
    read();
    addEventListener("scroll", scrolled, { passive: true });
    addEventListener("resize", scrolled);
    return () => {
      cancelAnimationFrame(waiting);
      removeEventListener("scroll", scrolled);
      removeEventListener("resize", scrolled);
    };
  }, [look]);

  // In its third part the copy flies, and then stays.
  useEffect(() => {
    setHealed(false);
    if (part !== 3) return;
    const timer = setTimeout(() => setHealed(true), FLIGHT * 1000);
    return () => clearTimeout(timer);
  }, [part]);

  const { flying } = mine;
  const needed = repair(mine) !== null;
  useEffect(() => {
    if (!needed) return;
    const timer = flying
      ? setTimeout(() => setMine(land), FLIGHT * 1000)
      : setTimeout(() => setMine((now) => ({ ...now, flying: repair(now) })), NOTICED_AFTER);
    return () => clearTimeout(timer);
  }, [needed, flying]);

  const touched = mine.list.some(({ up }) => !up) || copiesOf(mine) === 0;
  return (
    <section ref={place} className={drawn === "no" ? "story flat" : "story"} aria-label="What it does">
      {drawn !== "no" && (
        <div className="story-stage">
          <canvas ref={canvas} className={drawn === "yes" ? "drawn" : ""} aria-hidden />
        </div>
      )}
      <div className="chapters">
        <div className="chapter first">
          <Heading title="Keep your files safe, even when computers break" />
          <p>
            Disks fail and copies go bad without anyone noticing. Digital Afterlife keeps each file on several computers,
            checks every copy, and repairs the damaged ones by itself.
          </p>
          <Start />
          <Link to="/keep">Or keep one file safe right now, free, without an account and in 34 languages</Link>
          <a href="#how" className="onward">
            <ArrowDownIcon size={20} aria-hidden />
            Scroll to see how
          </a>
        </div>
        {PARTS.map(({ title, text }, index) => (
          <div key={title} className="chapter" id={index === 0 ? "how" : undefined}>
            <h2>{title}</h2>
            <p>{text}</p>
          </div>
        ))}
        <div className="chapter five">
          <h2>Now you try to destroy it</h2>
          <p role="status">{say(mine)}</p>
          <ol>
            {mine.list.map(({ up, copy }, at) => (
              <li key={at}>
                <button type="button" className={up ? "" : "down"} onClick={() => press(at)}>
                  <strong>
                    <span className="hidden">{up ? "Destroy computer " : "Replace computer "}</span>
                    {at + 1}
                  </strong>
                  <span>{up ? (copy ? "Has a copy" : "Empty") : "Broken"}</span>
                </button>
              </li>
            ))}
          </ol>
          <div className="start">
            {touched && (
              <Button onClick={() => setMine(fresh)}>
                <ArrowCounterClockwiseIcon size={18} aria-hidden />
                Start again
              </Button>
            )}
            <Link to="/try" className="button">
              Try it with your own file
            </Link>
          </div>
        </div>
      </div>
    </section>
  );
}
