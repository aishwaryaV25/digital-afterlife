import { DownloadSimpleIcon } from "@phosphor-icons/react";
import { Link } from "@tanstack/react-router";
import { type ReactNode, useMemo, useState } from "react";

import { bytes as inBytes, many } from "../lib/format";
import { compare, type Difference, doubles, type Entry, type Folder, isOld, readFolder, readList, writeList } from "../lib/folder";
import { FileButton, useAddress } from "../ui/files";
import { Heading, Notice, StateMark } from "../ui/kit";
import { Site } from "../ui/Site";

/** Whether a folder is still what it was, or whether a copy of it is complete. Nothing leaves the device. */
export function CheckPage() {
  const [folder, setFolder] = useState<Folder | null>(null);
  const [before, setBefore] = useState<{ name: string; entries: Entry[] } | null>(null);
  const [progress, setProgress] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  async function look(files: File[], then: (folder: Folder) => void) {
    setProblem(null);
    setProgress("Reading…");
    const read = await readFolder(files, (done, all) => setProgress(`Reading file ${done + 1} of ${all}`));
    setProgress(null);
    if (read.entries.length + read.unread.length === 0) setProblem("There are no files in it. Choose another folder.");
    else then(read);
  }

  async function list([file]: File[]) {
    setProblem(null);
    const entries = readList(await file!.text().catch(() => ""));
    if (entries) setBefore({ name: file!.name, entries });
    else setProblem(`${file!.name} is not a list that was saved here. Choose the file that begins with “file-list”.`);
  }

  const start = (files: File[]) =>
    void look(files, (read) => {
      setFolder(read);
      setBefore(null);
    });

  return (
    <Site>
      <div className="try">
        <div className="hero-words">
          <Heading title="Is everything still there?" />
          <p>
            Files get damaged or deleted, and nobody notices for years. Check a folder now, save the list, and next year
            you will see what changed. Or find out if your backup is complete. Nothing is sent anywhere.
          </p>
          <div className="start">
            <FileButton label={folder ? "Choose another folder" : "Choose a folder"} folder busy={progress !== null} onFiles={start} />
            <FileButton label="Choose single files" many plain busy={progress !== null} onFiles={start} />
          </div>
        </div>
        <p role="status" className={progress ? "" : "hidden"}>
          {progress}
        </p>
        {problem && <Notice tone="bad">{problem}</Notice>}
        {folder && (
          <>
            <Found folder={folder} />
            <section className="keep-part" aria-labelledby="compare-title">
              <h2 id="compare-title">Compare it</h2>
              <p>With a list from last time, or with the folder that this one is a copy of.</p>
              <div className="start">
                <FileButton label="Choose a saved list" accept=".txt,text/plain" busy={progress !== null} onFiles={(files) => void list(files)} />
                <FileButton
                  label="Choose the original folder"
                  folder
                  plain
                  busy={progress !== null}
                  onFiles={(files) => void look(files, ({ name, entries }) => setBefore({ name, entries }))}
                />
              </div>
              {before && <Compared name={before.name} difference={compare(before.entries, folder.entries, folder.unread)} unread={folder.unread} />}
            </section>
          </>
        )}
        <section className="keep-part" aria-labelledby="check-know">
          <h2 id="check-know">Good to know</h2>
          <ul className="more-list">
            <li>
              <h3>How it knows</h3>
              <p>Every file has a fingerprint, worked out from everything in it. If one letter changes, so does the fingerprint.</p>
            </li>
            <li>
              <h3>What it cannot know</h3>
              <p>It sees that a file changed, but not why. You may have edited it yourself.</p>
            </li>
            <li>
              <h3>Keep the list somewhere else</h3>
              <p>If the list is lost together with the folder, it cannot tell you what was in it.</p>
            </li>
            <li>
              <h3>It works without this website</h3>
              <p>
                The list has the form of the program sha256sum, which comes with most Linux computers. There,{" "}
                <code>sha256sum -c</code> checks it.
              </p>
            </li>
          </ul>
        </section>
      </div>
    </Site>
  );
}

/** Long lists of names stay closed until somebody wants them. */
function Names({ tone, title, names, children }: { tone: "good" | "warn" | "bad" | "off"; title: string; names: string[]; children?: ReactNode }) {
  if (names.length === 0) return null;
  return (
    <li>
      <details className="more">
        <summary>
          <StateMark tone={tone}>{title}</StateMark>
        </summary>
        {children && <p className="quiet">{children}</p>}
        <ul className="names">
          {names.slice(0, 200).map((name) => (
            <li key={name}>{name}</li>
          ))}
        </ul>
        {names.length > 200 && <p className="quiet">And {names.length - 200} more.</p>}
      </details>
    </li>
  );
}

function Found({ folder }: { folder: Folder }) {
  const address = useAddress(useMemo(() => writeList(folder.entries), [folder]), "text/plain");
  const twice = useMemo(() => doubles(folder), [folder]);
  const old = folder.entries.map(({ path }) => path).filter(isOld);
  const today = new Date().toLocaleDateString("sv");
  return (
    <section className="keep-part" aria-labelledby="found-title">
      <h2 id="found-title">What is in {folder.name}</h2>
      <p role="status">
        {many(folder.entries.length, "file")}, {inBytes(folder.size)}.
      </p>
      <ul className="findings">
        <Names tone="bad" title={`${many(folder.unread.length, "file")} could not be read`} names={folder.unread}>
          The disk may be failing. Copy the rest to another one soon.
        </Names>
        <Names tone="warn" title={`${many(folder.empty.length, "file")} with nothing in it`} names={folder.empty}>
          Some programs make such files on purpose. A photo or a letter should not be empty.
        </Names>
        <Names tone="warn" title={`${many(old.length, "file")} of an old type`} names={old}>
          Few programs still open these. See if you can, and save them as something newer while it works.
        </Names>
        <Names tone="off" title={`${many(twice.length, "file")} there more than once`} names={twice.map((paths) => paths.join(" = "))}>
          The content is exactly the same. In one folder this only takes space. It is not a backup.
        </Names>
      </ul>
      {folder.entries.length > 0 && (
        <div className="start">
          <a className="button primary large" href={address} download={`file-list-${today}.txt`}>
            <DownloadSimpleIcon size={18} aria-hidden /> Save the list for next time
          </a>
        </div>
      )}
    </section>
  );
}

function Compared({ name, difference, unread }: { name: string; difference: Difference; unread: string[] }) {
  const { same, changed, missing, moved, added } = difference;
  const complete = changed.length + missing.length + unread.length === 0;
  return (
    <>
      <p role="status" className="compared">
        <StateMark tone={complete ? "good" : "bad"}>
          {complete
            ? `Everything from ${name} is here and unchanged.`
            : `Not everything from ${name} is here as it was.`}
        </StateMark>
      </p>
      <ul className="findings">
        <Names tone="bad" title={`${many(missing.length, "file")} missing`} names={missing} />
        <Names tone="bad" title={`${many(changed.length, "file")} changed`} names={changed}>
          If you did not edit them, bring back a good copy.
        </Names>
        <Names tone="bad" title={`${many(unread.length, "file")} could not be read`} names={unread} />
        <Names tone="off" title={`${many(moved.length, "file")} moved or renamed`} names={moved.map(({ from, to }) => `${from} → ${to}`)} />
        <Names tone="off" title={`${many(added.length, "file")} new`} names={added} />
        <li>
          <StateMark tone="good">{many(same, "file")} exactly the same</StateMark>
        </li>
      </ul>
      {!complete && (
        <p>
          For the files you cannot replace, one copy is not enough. <Link to="/keep">Keep them as five pieces</Link>.
        </p>
      )}
    </>
  );
}
