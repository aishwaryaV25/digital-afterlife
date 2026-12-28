import { ArrowCounterClockwiseIcon, DownloadSimpleIcon, PaperPlaneTiltIcon, XIcon } from "@phosphor-icons/react";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { draw, example, HEIGHT, play, prepare, WIDTH } from "../lib/film";
import { drawFar, drawNight, drawStar, look, starsOf } from "../lib/sky";
import { type Day, holds, inWords } from "../lib/year";
import { Button } from "./kit";

/** Everything else is dark while it is open. Escape closes it, as people expect. */
function Stage({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const stage = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const opened = stage.current!;
    opened.showModal();
    return () => opened.close();
  }, []);
  return (
    <dialog ref={stage} className="theatre" aria-label={label} onCancel={onClose}>
      <Button square className="theatre-close" aria-label="Close" onClick={onClose}>
        <XIcon size={20} aria-hidden />
      </Button>
      {children}
    </dialog>
  );
}

/** Phones and most programs prefer MP4. Browsers that cannot make it make WebM. */
const KINDS = ["video/mp4;codecs=avc1.42E01F,mp4a.40.2", "video/mp4", "video/webm;codecs=vp9,opus", "video/webm"];

export function FilmStage({ year, days, onClose }: { year: number; days: ReadonlyMap<string, Day> | null; onClose: () => void }) {
  const picture = useRef<HTMLCanvasElement>(null);
  const [round, setRound] = useState(0);
  const [told, setTold] = useState("");
  const [state, setState] = useState<"ready" | "running" | "over" | "failed">("ready");
  const [film, setFilm] = useState<File | null>(null);
  const [address, setAddress] = useState<string>();

  useEffect(() => {
    const sound = new AudioContext();
    let over = false;
    let frame = 0;
    let recorder: MediaRecorder | undefined;

    async function run() {
      setState("ready");
      setFilm(null);
      const shown = days ? { days, told: undefined } : example(year);
      const made = await prepare(year, shown.days, sound, shown.told);
      if (over) return;
      await sound.resume();
      const pen = picture.current!.getContext("2d")!;
      draw(pen, made, 0);
      const speaker = sound.createGain();
      speaker.connect(sound.destination);
      const kind = KINDS.find((one) => globalThis.MediaRecorder?.isTypeSupported(one));
      const parts: Blob[] = [];
      // It is recorded while it plays, so that it is ready at the end. The example is not anybody's to keep.
      if (days && kind && "captureStream" in picture.current!) {
        const tape = sound.createMediaStreamDestination();
        speaker.connect(tape);
        const stream = picture.current!.captureStream(30);
        for (const track of tape.stream.getAudioTracks()) stream.addTrack(track);
        recorder = new MediaRecorder(stream, { mimeType: kind, videoBitsPerSecond: 3_000_000 });
        recorder.ondataavailable = ({ data }) => parts.push(data);
        recorder.onstop = () => {
          stream.getTracks().forEach((track) => track.stop());
          if (over) return;
          const type = kind.split(";")[0]!;
          setFilm(new File(parts, `My year ${year}.${type.endsWith("mp4") ? "mp4" : "webm"}`, { type }));
        };
        recorder.start(1000);
      }
      const begin = sound.currentTime + 0.1;
      play(made, sound, speaker, begin);
      setState("running");
      let last = "";
      const step = () => {
        if (over) return;
        const time = Math.max(0, sound.currentTime - begin);
        draw(pen, made, Math.min(time, made.length));
        const scene = made.scenes.find(({ start, length }) => time >= start && time < start + length);
        const words = scene ? `${inWords(scene.day.date)}. ${scene.day.words}` : "";
        if (words !== last) setTold((last = words));
        if (time < made.length) frame = requestAnimationFrame(step);
        else {
          recorder?.stop();
          setState("over");
        }
      };
      step();
    }
    run().catch(() => !over && setState("failed"));

    // In a hidden window nothing is drawn, so the sound and the recording wait too.
    const hide = () => {
      if (document.hidden) {
        void sound.suspend();
        if (recorder?.state === "recording") recorder.pause();
      } else {
        void sound.resume();
        if (recorder?.state === "paused") recorder.resume();
      }
    };
    document.addEventListener("visibilitychange", hide);
    return () => {
      over = true;
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", hide);
      if (recorder && recorder.state !== "inactive") recorder.stop();
      void sound.close();
    };
  }, [year, days, round]);

  useEffect(() => {
    if (!film) return setAddress(undefined);
    const made = URL.createObjectURL(film);
    setAddress(made);
    return () => URL.revokeObjectURL(made);
  }, [film]);

  return (
    <Stage label={days ? `The film of ${year}` : "An example of a film"} onClose={onClose}>
      <canvas ref={picture} width={WIDTH} height={HEIGHT} role="img" aria-label="Dots light up, rise into a night sky, and tell their days" />
      <p role="status" className="hidden" dir="auto">
        {told}
      </p>
      <div className="theatre-end">
        {!days && <p>An example with invented days.</p>}
        {state === "ready" && <p role="status">Getting the film ready…</p>}
        {state === "failed" && <p role="alert">This browser could not play the film.</p>}
        {state === "running" && days && <p>It can be saved when it is over.</p>}
        {state === "over" && (
          <>
            {film && address && (
              <a className="button primary large" href={address} download={film.name}>
                <DownloadSimpleIcon size={18} aria-hidden /> Save the film
              </a>
            )}
            {film && <Send file={film} />}
            <Button className="large" onClick={() => setRound((old) => old + 1)}>
              <ArrowCounterClockwiseIcon size={18} aria-hidden /> Play it again
            </Button>
          </>
        )}
      </div>
    </Stage>
  );
}

/** Only where the device can hand a file to other apps. The person picks the app and the receiver there. */
export function Send({ file }: { file: File }) {
  if (!navigator.canShare?.({ files: [file] })) return null;
  return (
    <Button className="large" onClick={() => void navigator.share({ files: [file] }).catch(() => undefined)}>
      <PaperPlaneTiltIcon size={18} aria-hidden /> Send it
    </Button>
  );
}

interface SkyStageProps {
  year: number;
  days: ReadonlyMap<string, Day>;
  onOpen: (date: string) => void;
  onClose: () => void;
}

/** Every memory is a star. Turn the sky, and tap one to hear what it was. */
export function SkyStage({ year, days, onOpen, onClose }: SkyStageProps) {
  const picture = useRef<HTMLCanvasElement>(null);
  const [stars] = useState(() => starsOf(year, days));
  const lit = stars.filter(({ level }) => level > 0);
  const [chosen, setChosen] = useState<string | null>(null);
  const day = chosen ? days.get(chosen) : undefined;
  // What the drawing needs in between two pictures, which is no reason to build the page again.
  const view = useRef({ yaw: 0, pitch: 0.6, far: 1.75, chosen, held: false, moved: 0 });
  view.current.chosen = chosen;

  useEffect(() => {
    const canvas = picture.current!;
    const pen = canvas.getContext("2d")!;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const at = { x: 0, y: 0, z: 0 };
    let far = still ? 1.75 : 6;
    let frame = 0;
    const step = () => {
      const now = view.current;
      const sharp = Math.min(devicePixelRatio, 2);
      const [width, height] = [canvas.clientWidth, canvas.clientHeight];
      if (canvas.width !== Math.round(width * sharp) || canvas.height !== Math.round(height * sharp)) {
        canvas.width = Math.round(width * sharp);
        canvas.height = Math.round(height * sharp);
      }
      const target = stars.find(({ date }) => date === now.chosen);
      if (!still && !now.held && !target) now.yaw += 0.0012;
      const speed = still ? 1 : 0.07;
      at.x += ((target?.x ?? 0) - at.x) * speed;
      at.y += ((target?.y ?? 0) - at.y) * speed;
      at.z += ((target?.z ?? 0) - at.z) * speed;
      far += ((target ? 0.7 : now.far) - far) * speed;
      pen.setTransform(sharp, 0, 0, sharp, 0, 0);
      drawNight(pen, width, height);
      drawFar(pen, width, height, now.yaw, still ? 0 : performance.now() / 1000);
      places.length = 0;
      for (const star of stars) {
        const seen = look(star, { at, yaw: now.yaw, pitch: now.pitch, far }, width, height);
        if (seen.scale === 0) continue;
        const size = Math.min(14, seen.scale * (star.level > 0 ? 0.011 : 0.004));
        drawStar(pen, seen.x, seen.y, star.date === now.chosen ? size * 1.5 : size, star.level);
        if (star.level > 0) places.push({ date: star.date, x: seen.x, y: seen.y });
      }
      frame = requestAnimationFrame(step);
    };
    const places: { date: string; x: number; y: number }[] = [];
    const tap = (event: PointerEvent) => {
      const now = view.current;
      now.held = false;
      if (now.moved > 6) return;
      const box = canvas.getBoundingClientRect();
      const [x, y] = [event.clientX - box.left, event.clientY - box.top];
      const near = places.map((place) => ({ ...place, away: Math.hypot(place.x - x, place.y - y) })).sort((a, b) => a.away - b.away)[0];
      setChosen(near && near.away < 28 ? near.date : null);
    };
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      view.current.far = Math.max(1, Math.min(4, view.current.far + event.deltaY * 0.001));
    };
    canvas.addEventListener("pointerup", tap);
    canvas.addEventListener("wheel", wheel, { passive: false });
    step();
    return () => {
      cancelAnimationFrame(frame);
      canvas.removeEventListener("pointerup", tap);
      canvas.removeEventListener("wheel", wheel);
    };
  }, [stars]);

  function next(step: number) {
    const place = lit.findIndex(({ date }) => date === chosen);
    setChosen(lit[place < 0 ? (step > 0 ? 0 : lit.length - 1) : (place + step + lit.length) % lit.length]!.date);
  }

  return (
    <Stage label={`The sky of ${year}`} onClose={onClose}>
      <canvas
        ref={picture}
        className="sky"
        role="img"
        aria-label={`${lit.length} stars, one for each day with a memory. The buttons below go from one to the next.`}
        onPointerDown={(event) => {
          event.currentTarget.setPointerCapture(event.pointerId);
          view.current.held = true;
          view.current.moved = 0;
        }}
        onPointerMove={(event) => {
          const now = view.current;
          if (!now.held) return;
          now.moved += Math.abs(event.movementX) + Math.abs(event.movementY);
          now.yaw -= event.movementX * 0.006;
          now.pitch = Math.max(-1.4, Math.min(1.4, now.pitch + event.movementY * 0.006));
        }}
        onPointerCancel={() => (view.current.held = false)}
      />
      <div className="theatre-end">
        <div role="status" className="star-words">
          {day ? (
            <>
              <strong>{inWords(day.date)}</strong>
              <p dir="auto">{day.words.trim() || holds(day)}</p>
            </>
          ) : (
            <p>Every star is a day of {year}. Drag to turn the sky, and tap a bright star.</p>
          )}
        </div>
        <div className="start">
          <Button onClick={() => next(-1)}>Earlier</Button>
          <Button onClick={() => next(1)}>Later</Button>
          {day && (
            <Button look="primary" onClick={() => onOpen(day.date)}>
              Open this day
            </Button>
          )}
        </div>
      </div>
    </Stage>
  );
}
