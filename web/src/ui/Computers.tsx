import { ArrowCounterClockwiseIcon } from "@phosphor-icons/react";
import { useEffect, useRef, useState } from "react";

import { copiesOf, destroy, FLIGHT, fresh, land, repair, replace, say } from "../lib/machines";
import { Button } from "./kit";
import type { Show } from "./scene";

const NOTICED_AFTER = 1700;

function canDraw(): boolean {
  try {
    return Boolean(document.createElement("canvas").getContext("webgl2"));
  } catch {
    return false;
  }
}

/** Five computers to destroy. The buttons do all that the 3D picture does, for keyboards and browsers without 3D. */
export function Computers() {
  const [machines, setMachines] = useState(fresh);
  const [drawn, setDrawn] = useState<"waiting" | "yes" | "no">("waiting");
  const canvas = useRef<HTMLCanvasElement>(null);
  const picture = useRef<Show>(undefined);
  const latest = useRef(machines);
  latest.current = machines;

  const press = (at: number) => setMachines((now) => (now.list[at]!.up ? destroy(now, at) : replace(now, at)));

  useEffect(() => {
    if (!canDraw()) {
      setDrawn("no");
      return;
    }
    let here = true;
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    // It is large, so the words of the page do not wait for it.
    import("./scene")
      .then(({ show }) => {
        if (!here || !canvas.current) return;
        picture.current = show(canvas.current, latest.current, calm, press);
        setDrawn("yes");
      })
      .catch(() => here && setDrawn("no"));
    return () => {
      here = false;
      picture.current?.stop();
      picture.current = undefined;
    };
  }, []);

  useEffect(() => picture.current?.update(machines), [machines, drawn]);

  const { flying } = machines;
  const needed = repair(machines) !== null;
  useEffect(() => {
    if (!needed) return;
    const timer = flying
      ? setTimeout(() => setMachines(land), FLIGHT * 1000)
      : setTimeout(() => setMachines((now) => ({ ...now, flying: repair(now) })), NOTICED_AFTER);
    return () => clearTimeout(timer);
  }, [needed, flying]);

  const touched = machines.list.some(({ up }) => !up) || copiesOf(machines) === 0;
  return (
    <figure className="five">
      {drawn !== "no" && <canvas ref={canvas} className={drawn === "yes" ? "drawn" : ""} aria-hidden />}
      <figcaption>
        <p role="status">{say(machines)}</p>
        <ol>
          {machines.list.map(({ up, copy }, at) => (
            <li key={at}>
              <button type="button" className={up ? "" : "down"} onClick={() => press(at)}>
                <strong>
                  <span className="hidden">{up ? "Destroy computer " : "Replace computer "}</span>
                  {at + 1}
                </strong>
                <span>{up ? (copy ? "Has a copy" : "Empty") : "Destroyed"}</span>
              </button>
            </li>
          ))}
        </ol>
        {touched && (
          <Button slim onClick={() => setMachines(fresh)}>
            <ArrowCounterClockwiseIcon size={16} aria-hidden />
            Start again
          </Button>
        )}
      </figcaption>
    </figure>
  );
}
