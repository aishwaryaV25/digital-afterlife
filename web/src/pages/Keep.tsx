import { CheckCircleIcon, DownloadSimpleIcon } from "@phosphor-icons/react";
import { type ChangeEvent, type DragEvent, useEffect, useRef, useState } from "react";

import { bytes as inBytes, list } from "../lib/format";
import { ENOUGH, PIECES } from "../lib/pieces";
import { harmless, MOST, open, pack, type Piece, restore } from "../lib/saved";
import { Button, Heading, Notice } from "../ui/kit";
import { Rebuilt } from "../ui/Rebuilt";
import { Site } from "../ui/Site";

const PLACES = [
  "this phone or computer",
  "a USB stick in a drawer",
  "an email to yourself",
  "someone in your family",
  "a friend in another town, or an online drive",
];

/** Something anyone can use today, without an account. Everything happens in the browser. */
export function KeepPage() {
  return (
    <Site>
      <div className="try">
        <div className="hero-words">
          <Heading title="Keep one file safe, for free" />
          <p>
            Your file becomes five pieces. You put them in five different places. If two places are lost, the other three
            still bring your file back. No account, and nothing is sent anywhere.
          </p>
        </div>
        <Save />
        <Return />
        <section className="keep-part" aria-labelledby="know-title">
          <h2 id="know-title">Good to know</h2>
          <ul className="more-list">
            <li>
              <h3>The pieces are not locked</h3>
              <p>Someone with one piece may be able to read a part of your file. Give pieces only to people you trust.</p>
            </li>
            <li>
              <h3>All five in one place do not help</h3>
              <p>If they are all on one phone, they are all lost with that phone. Move them as soon as you have saved them.</p>
            </li>
            <li>
              <h3>Keep your original too</h3>
              <p>These pieces are one more way to get it back. They do not have to be the only one.</p>
            </li>
            <li>
              <h3>It works even if this website is gone</h3>
              <p>
                Keep <a href="/bring-back.py" download>this small program</a> with your pieces. It brings the file back on
                any computer with Python, without the internet.
              </p>
            </li>
          </ul>
        </section>
      </div>
    </Site>
  );
}

function FileButton({ label, many, onFiles }: { label: string; many?: boolean; onFiles: (files: File[]) => void }) {
  function pick(event: ChangeEvent<HTMLInputElement>) {
    const files = [...(event.target.files ?? [])];
    event.target.value = "";
    if (files.length > 0) onFiles(files);
  }
  return (
    <label className="button primary large file-button">
      {label}
      <input type="file" className="hidden" multiple={many} onChange={pick} />
    </label>
  );
}

/** Files can be dropped anywhere on a part of the page. */
const dropped = (onFiles: (files: File[]) => void) => ({
  onDragOver: (event: DragEvent) => event.preventDefault(),
  onDrop: (event: DragEvent) => {
    event.preventDefault();
    if (event.dataTransfer.files.length > 0) onFiles([...event.dataTransfer.files]);
  },
});

interface Ready {
  name: string;
  pieces: { address: string; name: string; size: number }[];
}

function Save() {
  const [ready, setReady] = useState<Ready | null>(null);
  const [saved, setSaved] = useState<ReadonlySet<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const links = useRef<HTMLOListElement>(null);

  useEffect(() => () => ready?.pieces.forEach(({ address }) => URL.revokeObjectURL(address)), [ready]);

  async function take([file]: File[]) {
    setProblem(null);
    if (!file) return;
    if (file.size === 0) return setProblem("This file is empty. Try another one.");
    if (file.size > MOST) return setProblem(`This file is ${inBytes(file.size)}. Choose one below ${inBytes(MOST)}.`);
    setBusy(true);
    try {
      const pieces = await pack(file.name, file.type, new Uint8Array(await file.arrayBuffer()));
      setReady({
        name: file.name,
        pieces: pieces.map((piece) => ({ address: URL.createObjectURL(piece), name: piece.name, size: piece.size })),
      });
      setSaved(new Set());
    } catch {
      setProblem("This browser could not read that file. Try another one.");
    } finally {
      setBusy(false);
    }
  }

  async function all() {
    for (const link of links.current!.querySelectorAll("a")) {
      link.click();
      // Browsers drop some of them if they all begin at once.
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
  }

  return (
    <section className="keep-part" aria-labelledby="save-title" {...dropped((files) => void take(files))}>
      <h2 id="save-title">Keep a file</h2>
      <p>A photo, a certificate, a letter. Up to {inBytes(MOST)}.</p>
      <div className="start">
        <FileButton label={busy ? "Making the pieces…" : ready ? "Choose another file" : "Choose a file"} onFiles={(files) => void take(files)} />
      </div>
      {problem && <Notice tone="bad">{problem}</Notice>}
      {ready && (
        <>
          <p role="status" className="verdict">
            <CheckCircleIcon size={28} weight="fill" aria-hidden />
            <span>
              {saved.size === PIECES
                ? "All five are saved. Now move each one to its own place."
                : `${ready.name} is now five pieces. Save each one, then move it to its own place.`}
            </span>
          </p>
          <ol className="parcels" ref={links}>
            {ready.pieces.map(({ address, name, size }, index) => (
              <li key={address}>
                <strong>{index + 1}</strong>
                <span>
                  For {PLACES[index]}
                  <span className="quiet small block">{inBytes(size)}</span>
                </span>
                <a
                  className={saved.has(index) ? "button" : "button primary"}
                  href={address}
                  download={name}
                  onClick={() => setSaved((old) => new Set(old).add(index))}
                >
                  {saved.has(index) ? <CheckCircleIcon size={18} aria-hidden /> : <DownloadSimpleIcon size={18} aria-hidden />}
                  {saved.has(index) ? "Saved" : "Save"}
                  <span className="hidden"> piece {index + 1}</span>
                </a>
              </li>
            ))}
          </ol>
          <div className="start">
            <Button onClick={() => void all()}>Save all five at once</Button>
          </div>
        </>
      )}
    </section>
  );
}

interface Whole {
  piece: Piece;
  content: Uint8Array<ArrayBuffer>;
}

function Return() {
  const [pieces, setPieces] = useState<readonly Piece[]>([]);
  const [whole, setWhole] = useState<Whole | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const first = pieces[0];
  const numbers = pieces.map(({ piece }) => piece);
  const more = ENOUGH - pieces.length;

  async function take(files: File[]) {
    const next = [...pieces];
    const wrong: string[] = [];
    for (const file of files) {
      const opened = await open(file).catch(() => ({ problem: "damaged" as const, name: file.name }));
      if ("problem" in opened) {
        wrong.push(
          opened.problem === "damaged"
            ? `${opened.name} is damaged, so it is not used. Try another piece.`
            : `${opened.name} is not one of the pieces.`,
        );
      } else if (next[0] && next[0].file !== opened.piece.file) {
        wrong.push(`${file.name} belongs to another file, ${opened.piece.name}.`);
      } else if (!next.some(({ piece }) => piece === opened.piece.piece)) next.push(opened.piece);
    }
    setPieces(next);
    setProblems(wrong);
    if (next.length < ENOUGH || whole) return;
    const content = await restore(next);
    if (content) setWhole({ piece: next[0]!, content });
    else setProblems([...wrong, "These pieces do not give back the original file. Start again with other ones."]);
  }

  return (
    <section className="keep-part" aria-labelledby="return-title" {...dropped((files) => void take(files))}>
      <h2 id="return-title">Bring a file back</h2>
      <p>Collect any three of its five pieces and choose them here, together or one by one.</p>
      <div className="start">
        <FileButton label={pieces.length > 0 ? "Add more pieces" : "Choose the pieces"} many onFiles={(files) => void take(files)} />
        {pieces.length > 0 && (
          <Button
            className="large"
            onClick={() => {
              setPieces([]);
              setWhole(null);
              setProblems([]);
            }}
          >
            Start again
          </Button>
        )}
      </div>
      {problems.map((problem) => (
        <Notice key={problem} tone="bad">
          {problem}
        </Notice>
      ))}
      {first && (
        <>
          <ol className="computers slots" aria-hidden>
            {Array.from({ length: PIECES }, (_, index) => (
              <li key={index} className={numbers.includes(index + 1) ? "holds" : ""}>
                <strong>{index + 1}</strong>
                <span>{numbers.includes(index + 1) ? "Here" : "Not here"}</span>
              </li>
            ))}
          </ol>
          <p role="status" className="verdict">
            <span>
              {whole
                ? `${first.name} is back.`
                : more > 0
                  ? `${numbers.length > 1 ? "Pieces" : "Piece"} ${list([...numbers].sort().map(String))} of ${first.name}. Add ${more} more.`
                  : "Putting it together…"}
            </span>
          </p>
        </>
      )}
      {whole && <Rebuilt name={whole.piece.name} type={harmless(whole.piece.type)} content={whole.content} same />}
    </section>
  );
}
