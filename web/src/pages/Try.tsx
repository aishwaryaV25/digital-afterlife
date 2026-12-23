import { ArrowCounterClockwiseIcon, DownloadSimpleIcon, HardDriveIcon, XCircleIcon } from "@phosphor-icons/react";
import { type ChangeEvent, useEffect, useMemo, useState } from "react";

import { bytes as inBytes } from "../lib/format";
import { cut, ENOUGH, join, PIECES } from "../lib/pieces";
import { fingerprint } from "../lib/proof";
import { Button, Heading, Notice, StateMark } from "../ui/kit";
import { Site, Start } from "../ui/Site";

const MOST = 20 << 20;

interface Chosen {
  name: string;
  type: string;
  size: number;
  digest: string;
  pieces: Uint8Array[];
}

async function prepare(name: string, type: string, content: Uint8Array<ArrayBuffer>): Promise<Chosen> {
  return { name, type, size: content.length, digest: await fingerprint(new Blob([content])), pieces: cut(content) };
}

/** For whoever has no file at hand. */
function letter(): Promise<Chosen> {
  const words = "Dear future me,\n\nIf you can read this, it survived.\n";
  return prepare("letter.txt", "text/plain", new TextEncoder().encode(words));
}

/** The idea of the whole project on a file of the visitor's own. Nothing is sent anywhere. */
export function TryPage() {
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const [lost, setLost] = useState<ReadonlySet<number>>(new Set());
  const [problem, setProblem] = useState<string | null>(null);

  async function take(making: () => Promise<Chosen>) {
    setProblem(null);
    try {
      setChosen(await making());
      setLost(new Set());
    } catch {
      setProblem("This browser could not read that file. Try another one.");
    }
  }

  function pick(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (file.size === 0) setProblem("This file is empty. Try another one.");
    else if (file.size > MOST) setProblem(`This file is ${inBytes(file.size)}. Choose one below ${inBytes(MOST)}.`);
    else void take(async () => prepare(file.name, file.type, new Uint8Array(await file.arrayBuffer())));
  }

  return (
    <Site>
      <div className="try">
        <div className="hero-words">
          <Heading title="Try it with your own file" />
          <p>
            Pick a photo. We spread it over five pretend computers. Then you destroy some of them, and see if the photo
            survives. It never leaves your device.
          </p>
          <div className="start">
            <label className="button primary large file-button">
              Choose a file
              <input type="file" className="hidden" onChange={pick} />
            </label>
            <Button className="large" onClick={() => void take(letter)}>
              Use a sample letter
            </Button>
          </div>
        </div>
        {problem && <Notice tone="bad">{problem}</Notice>}
        {chosen && <Trial key={chosen.digest} chosen={chosen} lost={lost} setLost={setLost} />}
      </div>
      {chosen && (
        <section className="site-end" aria-labelledby="try-end">
          <h2 id="try-end">The real thing does this with real storage</h2>
          <p>It also checks every piece by itself, and replaces the ones that go bad.</p>
          <Start />
        </section>
      )}
    </Site>
  );
}

interface TrialProps {
  chosen: Chosen;
  lost: ReadonlySet<number>;
  setLost: (lost: ReadonlySet<number>) => void;
}

function Trial({ chosen, lost, setLost }: TrialProps) {
  const left = PIECES - lost.size;
  const rebuilt = useMemo(
    () => join(chosen.pieces.map((piece, index) => (lost.has(index) ? null : piece)), chosen.size),
    [chosen, lost],
  );
  function toggle(index: number) {
    const next = new Set(lost);
    if (!next.delete(index)) next.add(index);
    setLost(next);
  }
  return (
    <section className="trial" aria-label="Five computers">
      <ol className="computers">
        {chosen.pieces.map((piece, index) => {
          const gone = lost.has(index);
          const Icon = gone ? XCircleIcon : HardDriveIcon;
          return (
            <li key={index} className={gone ? "gone" : ""}>
              <Icon size={40} aria-hidden />
              <strong>Computer {index + 1}</strong>
              <span className="small">{gone ? "Destroyed" : `Holds one piece, ${inBytes(piece.length)}`}</span>
              <Button slim onClick={() => toggle(index)}>
                {gone ? "Bring back" : "Destroy"}
                <span className="hidden"> computer {index + 1}</span>
              </Button>
            </li>
          );
        })}
      </ol>
      <div className="outcome">
        <div role="status">
          <h2>{rebuilt ? (lost.size ? "Your file survived" : "Now destroy a computer") : "Your file is gone"}</h2>
          <p>
            {rebuilt
              ? `${left} of ${PIECES} pieces are left, and any ${ENOUGH} are enough to rebuild all of it.`
              : `Only ${left} of ${PIECES} pieces ${left === 1 ? "is" : "are"} left, and it takes ${ENOUGH}. This is why the real thing replaces a lost piece right away.`}
          </p>
        </div>
        {rebuilt ? <Rebuilt chosen={chosen} content={rebuilt} /> : null}
        {lost.size > 0 && (
          <Button onClick={() => setLost(new Set())}>
            <ArrowCounterClockwiseIcon size={18} aria-hidden />
            Start again
          </Button>
        )}
      </div>
    </section>
  );
}

/** Always made from the pieces that are left, and never from the file that was chosen. */
function Rebuilt({ chosen, content }: { chosen: Chosen; content: Uint8Array<ArrayBuffer> }) {
  const [address, setAddress] = useState<string>();
  const [same, setSame] = useState<boolean>();
  useEffect(() => {
    let current = true;
    const blob = new Blob([content], { type: chosen.type });
    const made = URL.createObjectURL(blob);
    setAddress(made);
    void fingerprint(blob).then((digest) => current && setSame(digest === chosen.digest));
    return () => {
      current = false;
      URL.revokeObjectURL(made);
    };
  }, [chosen, content]);
  if (!address) return null;
  return (
    <figure className="rebuilt">
      {chosen.type.startsWith("image/") && <img src={address} alt={`${chosen.name}, rebuilt from the pieces`} />}
      {chosen.type === "text/plain" && content.length < 2000 && <pre>{new TextDecoder().decode(content)}</pre>}
      <figcaption>
        {same !== undefined && (
          <StateMark tone={same ? "good" : "bad"}>
            {same ? "Exactly the same as your original" : "Not the same as your original"}
          </StateMark>
        )}
        <a href={address} download={chosen.name}>
          <DownloadSimpleIcon size={16} aria-hidden /> Download the rebuilt file
        </a>
      </figcaption>
    </figure>
  );
}
