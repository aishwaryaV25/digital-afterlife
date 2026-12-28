import { Dialog } from "@base-ui/react/dialog";
import { FileArrowUpIcon, FileIcon } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { type DragEvent, type SyntheticEvent, useRef, useState } from "react";

import { type Asset, newAttempt, type Policy, upload } from "../api";
import { bytes, many } from "../lib/format";
import { fingerprint } from "../lib/proof";
import { about, refresh, useMe } from "../live";
import { Button, Notice } from "../ui/kit";
import { tell } from "../ui/toast";
import { enqueue, holding } from "../uploads";

interface UploadProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Given when adding a version to an asset that exists. */
  asset?: Asset;
  /** What was dropped on the page. */
  dropped?: File[];
}

type Stage = { name: "fingerprint" | "send"; share: number } | { name: "store" };

function cost({ k, n, tolerates }: Policy): string {
  const space = n / k;
  const times = Number.isInteger(space) ? `${space}` : space.toFixed(2);
  return `Survives losing any ${tolerates} computers. Takes ${times} times the space of the file.`;
}

export function Upload({ open, onOpenChange, asset, dropped = [] }: UploadProps) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!busy) onOpenChange(next);
      }}
    >
      <Dialog.Portal>
        <Dialog.Backdrop className="scrim" />
        <Dialog.Popup className="dialog">
          <Dialog.Title>{asset ? `New version of ${asset.title}` : "Add files"}</Dialog.Title>
          <Form asset={asset} dropped={dropped} busy={busy} setBusy={setBusy} done={() => onOpenChange(false)} />
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

interface FormProps {
  asset: Asset | undefined;
  dropped: File[];
  busy: boolean;
  setBusy: (busy: boolean) => void;
  done: () => void;
}

/** Why these files cannot be taken, or null. */
function objection(files: File[], limit: number): string | null {
  const large = files.filter((file) => file.size > limit);
  const empty = files.filter((file) => file.size === 0);
  if (files.length === 1) {
    if (large[0]) return `This file is ${bytes(large[0].size)}. The limit is ${bytes(limit)}.`;
    return empty.length ? "This file is empty, so there is nothing to add." : null;
  }
  if (large[0]) return `${large[0].name} is ${bytes(large[0].size)}. The limit is ${bytes(limit)} for each file.`;
  return empty[0] ? `${empty[0].name} is empty or a folder. Zip a folder first, or choose the files in it.` : null;
}

function Form({ asset, dropped, busy, setBusy, done }: FormProps) {
  const person = useMe();
  const { data: vault } = useQuery(about);
  const navigate = useNavigate();
  const picker = useRef<HTMLInputElement>(null);
  const [attempt, setAttempt] = useState(newAttempt);
  const [first] = useState(() => objection(dropped, person.max_upload));
  const [files, setFiles] = useState<File[]>(first ? [] : dropped);
  const [over, setOver] = useState(false);
  const [stage, setStage] = useState<Stage | null>(null);
  const [problem, setProblem] = useState(first);
  /** An asset that already holds this very file. Sending it again is allowed, but should be meant. */
  const [known, setKnown] = useState<{ id: string; title: string } | null>(null);
  const file = files[0];
  const several = files.length > 1;

  function choose(chosen: File[]) {
    if (chosen.length === 0) return;
    const reason =
      asset && chosen.length > 1 ? "A version is one file. Choose just one." : objection(chosen, person.max_upload);
    setProblem(reason);
    setKnown(null);
    setAttempt(newAttempt());
    if (!reason) setFiles(chosen);
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation();
    setOver(false);
    if (!busy) choose([...event.dataTransfer.files]);
  }

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!file) {
      setProblem("Choose a file first.");
      picker.current?.focus();
      return;
    }
    const form = new FormData(event.currentTarget);
    if (several) {
      enqueue(files, Object.fromEntries([...form].filter((field): field is [string, string] => typeof field[1] === "string")));
      done();
      return;
    }
    setBusy(true);
    setProblem(null);
    setKnown(null);
    try {
      setStage({ name: "fingerprint", share: 0 });
      const sha256 = await fingerprint(file, (share) => setStage({ name: "fingerprint", share }));
      const here = asset || known ? null : await holding(sha256, person.id);
      if (here) {
        setKnown(here);
        setAttempt(newAttempt());
        return;
      }
      form.set("sha256", sha256);
      form.set("file", file);
      setStage({ name: "send", share: 0 });
      const received = await upload(asset ? `/assets/${asset.id}/versions` : "/assets", form, {
        person: person.id,
        attempt,
        onProgress: (share) => setStage(share < 1 ? { name: "send", share } : { name: "store" }),
      });
      refresh("assets");
      done();
      tell(
        asset ? `Version ${received.version} added` : "Added",
        received.recorded
          ? "Its fingerprint matched on arrival."
          : "Its fingerprint matched on arrival. Too few computers are up to back up the record, so keep your own copy for now.",
      );
      await navigate({ to: "/asset/$id", params: { id: received.id }, search: {} });
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
      setStage(null);
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="upload">
      <label
        className={`drop${over ? " over" : ""}`}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <input
          ref={picker}
          type="file"
          multiple={!asset}
          className="hidden"
          disabled={busy}
          aria-describedby={problem ? "upload-problem" : undefined}
          onChange={(event) => choose([...(event.target.files ?? [])])}
        />
        {file ? <FileIcon size={28} aria-hidden /> : <FileArrowUpIcon size={28} aria-hidden />}
        <span>
          <strong>{several ? many(files.length, "file") : file ? file.name : asset ? "Choose a file or drop one here" : "Choose files or drop them here"}</strong>
          <span className="quiet small">
            {file
              ? `${bytes(files.reduce((sum, item) => sum + item.size, 0))}${several ? " in all" : ""}. Choose again to replace ${several ? "them" : "it"}.`
              : `Up to ${bytes(person.max_upload)}. Zip a software project to record what it needs to run.`}
          </span>
        </span>
      </label>

      <fieldset disabled={busy}>
        {several && <p className="quiet">Each file becomes an asset named after it. What you enter here goes with all of them.</p>}
        {!asset && !several && (
          <>
            <div className="field">
              <label htmlFor="title">Title</label>
              <input
                id="title"
                name="title"
                className="input"
                maxLength={200}
                placeholder={file?.name ?? "Uses the file name if left empty"}
              />
            </div>
            <div className="field">
              <label htmlFor="description">What it is</label>
              <textarea id="description" name="description" className="input" maxLength={4000} />
            </div>
          </>
        )}
        <div className="field">
          <label htmlFor="source">Where it came from</label>
          <input id="source" name="source" className="input" maxLength={1000} />
        </div>
        {asset ? (
          <div className="field">
            <label htmlFor="note">What changed</label>
            <input id="note" name="note" className="input" maxLength={2000} />
          </div>
        ) : (
          <fieldset className="field">
            <legend className="field-label">How it is stored</legend>
            {person.policies.map((policy, index) => (
              <label key={policy.id} className="choice">
                <input type="radio" name="policy" value={policy.id} defaultChecked={index === 0} />
                <strong>{policy.label}</strong>
                <span className="hint">{cost(policy)}</span>
              </label>
            ))}
          </fieldset>
        )}
      </fieldset>

      {vault?.notice && <Notice tone="warn">{vault.notice}</Notice>}
      {stage && <Progress stage={stage} />}
      {known && (
        <Notice tone="warn">
          This exact file is already kept as{" "}
          <Link to="/asset/$id" params={{ id: known.id }} search={{}} onClick={done}>
            {known.title}
          </Link>
          . Add it again only if you want a second asset.
        </Notice>
      )}
      {problem && (
        <div id="upload-problem">
          <Notice tone="bad">{problem}</Notice>
        </div>
      )}
      <div className="dialog-end">
        <Dialog.Close render={<Button disabled={busy}>Cancel</Button>} />
        <Button type="submit" look="primary" busy={busy}>
          {asset ? "Add this version" : known ? "Add it again" : several ? `Add ${many(files.length, "file")}` : "Add"}
        </Button>
      </div>
    </form>
  );
}

function Progress({ stage }: { stage: Stage }) {
  const words = {
    fingerprint: "Taking a fingerprint on this computer",
    send: "Sending",
    store: "Placing copies on the computers",
  }[stage.name];
  return (
    <div className="field">
      <label htmlFor="progress">{words}</label>
      <progress id="progress" max={1} value={"share" in stage ? stage.share : undefined} />
    </div>
  );
}
