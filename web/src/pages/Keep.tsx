import { CheckCircleIcon, DownloadSimpleIcon } from "@phosphor-icons/react";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { type ChangeEvent, createContext, type DragEvent, useContext, useEffect, useRef, useState } from "react";

import { ENGLISH, fill, pick, read, RIGHT_TO_LEFT, size as inBytes, type Words } from "../lib/languages";
import { ENOUGH, PIECES } from "../lib/pieces";
import { harmless, MOST, open, pack, type Piece, restore } from "../lib/saved";
import { Button, Heading, Notice } from "../ui/kit";
import { LanguagePicker } from "../ui/LanguagePicker";
import { Rebuilt } from "../ui/Rebuilt";
import { Site } from "../ui/Site";

const PLACES = ["place1", "place2", "place3", "place4", "place5"] as const;

interface Language {
  code: string;
  words: Words;
}

/** A sentence that is kept until it is shown, so that it follows when the language is changed. */
interface Said {
  key: keyof Words;
  values?: Record<string, string>;
}

const Spoken = createContext<Language>({ code: "en", words: ENGLISH });

function useSay() {
  const { code, words } = useContext(Spoken);
  return (key: keyof Words, values: Record<string, string> = {}) => fill(words[key], values, code);
}

const REMEMBERED = "afterlife.language";

/** The language in the address, or chosen here before, or of the browser. */
function useLanguage(): Language | null {
  const { lang } = useSearch({ from: "/keep" });
  const [language, setLanguage] = useState<Language | null>(null);
  const code = pick([lang, stored(), ...navigator.languages]);
  useEffect(() => {
    let current = true;
    read(code)
      .then((words) => current && setLanguage({ code, words }))
      // Without a connection the page still works, in the language it has.
      .catch(() => current && setLanguage((old) => old ?? { code: "en", words: ENGLISH }));
    return () => {
      current = false;
    };
  }, [code]);
  return language;
}

// Some browsers refuse storage in private windows.
function stored(): string | null {
  try {
    return localStorage.getItem(REMEMBERED);
  } catch {
    return null;
  }
}

function remember(code: string) {
  try {
    localStorage.setItem(REMEMBERED, code);
  } catch {
    // Then it is in the address only.
  }
}

/** Something anyone can use today, without an account. Everything happens in the browser. */
export function KeepPage() {
  const language = useLanguage();
  return (
    <Site>
      {language && (
        <Spoken value={language}>
          <div className="try keep" lang={language.code} dir={RIGHT_TO_LEFT.has(language.code) ? "rtl" : "ltr"}>
            <Page />
          </div>
        </Spoken>
      )}
    </Site>
  );
}

function Page() {
  const say = useSay();
  const { code } = useContext(Spoken);
  const navigate = useNavigate();
  const note = say("machine");
  return (
    <>
      <div className="hero-words">
        <LanguagePicker
          code={code}
          label={say("language")}
          ask={say("search")}
          onPick={(lang) => {
            remember(lang);
            void navigate({ to: "/keep", search: { lang }, replace: true, resetScroll: false });
          }}
        />
        <Heading title={say("title")} />
        <p>{say("intro")}</p>
        {note && (
          <p className="translated">
            <a href="https://github.com/aishwaryaV25/digital-afterlife/issues/new">{note}</a>
          </p>
        )}
      </div>
      <Save />
      <Return />
      <section className="keep-part" aria-labelledby="know-title">
        <h2 id="know-title">{say("know")}</h2>
        <ul className="more-list">
          <li>
            <p>{say("notLocked")}</p>
            <Link to="/seal">{say("lockFirst")}</Link>
          </li>
          <li>
            <p>{say("apart")}</p>
          </li>
          <li>
            <p>{say("original")}</p>
          </li>
          <li>
            <p>{say("offline")}</p>
            <a href="/bring-back.py" download dir="ltr">
              bring-back.py (Python)
            </a>
          </li>
        </ul>
      </section>
    </>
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
  const say = useSay();
  const { code } = useContext(Spoken);
  const [ready, setReady] = useState<Ready | null>(null);
  const [saved, setSaved] = useState<ReadonlySet<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(false);
  const links = useRef<HTMLOListElement>(null);

  useEffect(() => () => ready?.pieces.forEach(({ address }) => URL.revokeObjectURL(address)), [ready]);

  async function take([file]: File[]) {
    setProblem(false);
    if (!file) return;
    if (file.size === 0 || file.size > MOST) return setProblem(true);
    setBusy(true);
    try {
      const pieces = await pack(file.name, file.type, new Uint8Array(await file.arrayBuffer()));
      setReady({
        name: file.name,
        pieces: pieces.map((piece) => ({ address: URL.createObjectURL(piece), name: piece.name, size: piece.size })),
      });
      setSaved(new Set());
    } catch {
      setProblem(true);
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
      <h2 id="save-title">{say("keep")}</h2>
      <p>{say("what", { size: inBytes(MOST, code) })}</p>
      <div className="start">
        <FileButton label={say(busy ? "making" : "choose")} onFiles={(files) => void take(files)} />
      </div>
      {problem && <Notice tone="bad">{say("unusable", { size: inBytes(MOST, code) })}</Notice>}
      {ready && (
        <>
          <p role="status" className="verdict">
            <CheckCircleIcon size={28} weight="fill" aria-hidden />
            <span>
              {saved.size === PIECES ? say("allSaved") : say("ready", { name: ready.name })}
            </span>
          </p>
          <ol className="parcels" ref={links}>
            {ready.pieces.map(({ address, name, size }, index) => (
              <li key={address}>
                <strong>{index + 1}</strong>
                <span>
                  {say(PLACES[index]!)}
                  <span className="quiet small block">{inBytes(size, code)}</span>
                </span>
                <a
                  className={saved.has(index) ? "button" : "button primary"}
                  href={address}
                  download={name}
                  onClick={() => setSaved((old) => new Set(old).add(index))}
                >
                  {saved.has(index) ? <CheckCircleIcon size={18} aria-hidden /> : <DownloadSimpleIcon size={18} aria-hidden />}
                  {say(saved.has(index) ? "saved" : "save")}
                  <span className="hidden"> {say(PLACES[index]!)}</span>
                </a>
              </li>
            ))}
          </ol>
          <div className="start">
            <Button onClick={() => void all()}>{say("saveAll")}</Button>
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
  const say = useSay();
  const [pieces, setPieces] = useState<readonly Piece[]>([]);
  const [whole, setWhole] = useState<Whole | null>(null);
  const [problems, setProblems] = useState<Said[]>([]);
  const first = pieces[0];
  const numbers = pieces.map(({ piece }) => piece);
  const more = ENOUGH - pieces.length;

  async function take(files: File[]) {
    const next = [...pieces];
    const wrong: Said[] = [];
    for (const file of files) {
      const opened = await open(file).catch(() => ({ problem: "damaged" as const, name: file.name }));
      if ("problem" in opened) {
        wrong.push({ key: opened.problem === "damaged" ? "damaged" : "notPiece", values: { name: opened.name } });
      } else if (next[0] && next[0].file !== opened.piece.file) {
        wrong.push({ key: "otherFile", values: { name: file.name } });
      } else if (!next.some(({ piece }) => piece === opened.piece.piece)) next.push(opened.piece);
    }
    setPieces(next);
    setProblems(wrong);
    if (next.length < ENOUGH || whole) return;
    const content = await restore(next);
    if (content) setWhole({ piece: next[0]!, content });
    else setProblems([...wrong, { key: "noMatch" }]);
  }

  return (
    <section className="keep-part" aria-labelledby="return-title" {...dropped((files) => void take(files))}>
      <h2 id="return-title">{say("back")}</h2>
      <p>{say("backHow")}</p>
      <div className="start">
        <FileButton label={say(pieces.length > 0 ? "addPieces" : "choosePieces")} many onFiles={(files) => void take(files)} />
        {pieces.length > 0 && (
          <Button
            className="large"
            onClick={() => {
              setPieces([]);
              setWhole(null);
              setProblems([]);
            }}
          >
            {say("again")}
          </Button>
        )}
      </div>
      {problems.map(({ key, values }) => (
        <Notice key={key + (values?.name ?? "")} tone="bad">
          {say(key, values)}
        </Notice>
      ))}
      {first && (
        <>
          <ol className="computers slots" aria-hidden>
            {Array.from({ length: PIECES }, (_, index) => (
              <li key={index} className={numbers.includes(index + 1) ? "holds" : ""}>
                <strong>{index + 1}</strong>
                <span>{say(numbers.includes(index + 1) ? "here" : "missing")}</span>
              </li>
            ))}
          </ol>
          <p role="status" className="verdict">
            <span>
              {whole
                ? say("returned", { name: first.name })
                : more > 0
                  ? say("count", { have: [...numbers].sort().join(", "), need: String(more) })
                  : ""}
            </span>
          </p>
        </>
      )}
      {whole && <Rebuilt name={whole.piece.name} type={harmless(whole.piece.type)} content={whole.content} same says={{ same: say("same"), download: say("download") }} />}
    </section>
  );
}
