import { type RefObject, useCallback, useEffect, useRef, useState } from "react";

import type { Machines } from "../lib/machines";
import type { Options, Show } from "./scene";

/** Names of what draws in 3D without a graphics card. */
const WITHOUT_CARD = /swiftshader|llvmpipe|softpipe|software|basic render/i;

/** Without a graphics card the processor would draw, and the page would hang for seconds. Better no picture then. */
function canDraw(): boolean {
  try {
    const context = document.createElement("canvas").getContext("webgl2", { failIfMajorPerformanceCaveat: true });
    if (!context) return false;
    const names = context.getExtension("WEBGL_debug_renderer_info");
    const card = String(context.getParameter(names ? names.UNMASKED_RENDERER_WEBGL : context.RENDERER));
    // Browsers allow only a few of these at a time.
    context.getExtension("WEBGL_lose_context")?.loseContext();
    return !WITHOUT_CARD.test(card);
  } catch {
    return false;
  }
}

interface Scene {
  canvas: RefObject<HTMLCanvasElement | null>;
  /** "no" in browsers without 3D, and on computers without a graphics card. What the picture shows is always said in words as well. */
  drawn: "waiting" | "yes" | "no";
  look: (part: number) => void;
}

/** Draws computers on a canvas, once the large part that does it has arrived. */
export function useScene(machines: Machines, options: Omit<Options, "calm">): Scene {
  const [drawn, setDrawn] = useState<Scene["drawn"]>("waiting");
  const canvas = useRef<HTMLCanvasElement>(null);
  const picture = useRef<Show>(undefined);
  const where = useRef(0);
  const latest = useRef({ machines, options });
  latest.current = { machines, options };
  const size = machines.list.length;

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
        const { onPick, ...rest } = latest.current.options;
        const pick = onPick && { onPick: (at: number) => latest.current.options.onPick?.(at) };
        picture.current = show(canvas.current, latest.current.machines, { ...rest, ...pick, calm });
        picture.current.look(where.current);
        setDrawn("yes");
      })
      .catch(() => here && setDrawn("no"));
    return () => {
      here = false;
      picture.current?.stop();
      picture.current = undefined;
    };
  }, [size]);

  useEffect(() => picture.current?.update(machines), [machines, drawn]);
  const look = useCallback((part: number) => {
    where.current = part;
    picture.current?.look(part);
  }, []);
  return { canvas, drawn, look };
}
