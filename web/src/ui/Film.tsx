import { PlayIcon } from "@phosphor-icons/react";
import { useEffect, useRef, useState } from "react";

import { Button } from "./kit";

/** The whole film, with word on how much of it has arrived. */
async function fetchFilm(signal: AbortSignal, onProgress: (share: number) => void): Promise<Blob> {
  const answer = await fetch("/demo.mp4", { signal });
  if (!answer.ok || !answer.body) throw new Error(`The video was refused: ${answer.status}`);
  const size = Number(answer.headers.get("content-length"));
  const parts: Uint8Array<ArrayBuffer>[] = [];
  const reader = answer.body.getReader();
  for (let arrived = 0; ; ) {
    const { done, value } = await reader.read();
    if (done) return new Blob(parts, { type: "video/mp4" });
    parts.push(value);
    arrived += value.length;
    if (size) onProgress(Math.min(arrived / size, 1));
  }
}

/**
 * The demo video. All of it is fetched before it starts, which takes a few seconds. When it was fetched in parts,
 * Chrome sometimes stood still for many seconds after a jump to another place.
 */
export function Film() {
  const [state, setState] = useState<"waiting" | "fetching" | "failed">("waiting");
  const [share, setShare] = useState(0);
  const [film, setFilm] = useState<string>();
  const leaving = useRef<AbortController>(undefined);

  useEffect(() => () => leaving.current?.abort(), []);
  useEffect(() => (film ? () => URL.revokeObjectURL(film) : undefined), [film]);

  async function start() {
    const control = (leaving.current = new AbortController());
    setState("fetching");
    setShare(0);
    try {
      const whole = await fetchFilm(control.signal, setShare);
      if (!control.signal.aborted) setFilm(URL.createObjectURL(whole));
    } catch {
      if (!control.signal.aborted) setState("failed");
    }
  }

  function broken() {
    setFilm(undefined);
    setState("failed");
  }

  if (film) {
    return (
      // It has no sound. Saying so lets phones start it by themselves.
      <video
        src={film}
        controls
        autoPlay
        muted
        playsInline
        width={1280}
        height={720}
        aria-label="Demo video, about one minute, without sound"
        onError={broken}
      />
    );
  }
  return (
    <>
      <div className="film-cover">
        <img src="/demo.jpg" alt="" width={1280} height={720} />
        <Button look="primary" className="large" busy={state === "fetching"} onClick={() => void start()}>
          {state !== "fetching" && <PlayIcon size={20} weight="fill" aria-hidden />}
          {state === "fetching" ? `Loading, ${Math.round(share * 100)}%` : state === "failed" ? "Try again" : "Play the video"}
        </Button>
      </div>
      {state === "failed" && <p role="alert">The video did not load. Try again, or reload this page.</p>}
    </>
  );
}
