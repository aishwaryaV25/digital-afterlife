import { Dialog } from "@base-ui/react/dialog";
import { FileArrowUpIcon, FileIcon } from "@phosphor-icons/react";
import { useNavigate } from "@tanstack/react-router";
import { type DragEvent, type SyntheticEvent, useRef, useState } from "react";

import { type Asset, type Policy, upload } from "../api";
import { bytes } from "../lib/format";
import { fingerprint } from "../lib/proof";
import { refresh, useMe } from "../live";
import { Button, Notice } from "../ui/kit";
import { tell } from "../ui/toast";

interface UploadProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Given when adding a version to an asset that exists. */
  asset?: Asset;
}

type Stage = { name: "fingerprint" | "send"; share: number } | { name: "store" };

function cost({ k, n, tolerates }: Policy): string {
  const space = n / k;
  const times = Number.isInteger(space) ? `${space}` : space.toFixed(2);
  return `Survives losing any ${tolerates} nodes. Takes ${times} times the space of the file.`;
}

export function Upload({ open, onOpenChange, asset }: UploadProps) {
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
          <Dialog.Title>{asset ? `New version of ${asset.title}` : "Preserve a file"}</Dialog.Title>
          <Form asset={asset} busy={busy} setBusy={setBusy} done={() => onOpenChange(false)} />
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

interface FormProps {
  asset: Asset | undefined;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  done: () => void;
}

function Form({ asset, busy, setBusy, done }: FormProps) {
  const person = useMe();
  const navigate = useNavigate();
  const picker = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [over, setOver] = useState(false);
  const [stage, setStage] = useState<Stage | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  function choose(chosen: File | undefined) {
    if (!chosen) return;
    setProblem(null);
    if (chosen.size > person.max_upload) {
      setProblem(`This file is ${bytes(chosen.size)}. The limit is ${bytes(person.max_upload)}.`);
    } else if (chosen.size === 0) setProblem("This file is empty, so there is nothing to preserve.");
    else setFile(chosen);
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    if (busy) return;
    if (event.dataTransfer.files.length > 1) setProblem("Add one file at a time. For a folder, zip it first.");
    else choose(event.dataTransfer.files[0]);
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
    setBusy(true);
    setProblem(null);
    try {
      setStage({ name: "fingerprint", share: 0 });
      form.set("sha256", await fingerprint(file, (share) => setStage({ name: "fingerprint", share })));
      form.set("file", file);
      setStage({ name: "send", share: 0 });
      const received = await upload(asset ? `/assets/${asset.id}/versions` : "/assets", form, (share) => {
        setStage(share < 1 ? { name: "send", share } : { name: "store" });
      });
      refresh("assets");
      done();
      tell(
        asset ? `Version ${received.version} preserved` : "Preserved",
        received.recorded
          ? "Its fingerprint matched on arrival."
          : "Its fingerprint matched on arrival. Too few nodes are up to back up the record, so keep your own copy for now.",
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
          className="hidden"
          disabled={busy}
          aria-describedby={problem ? "upload-problem" : undefined}
          onChange={(event) => choose(event.target.files?.[0])}
        />
        {file ? <FileIcon size={28} aria-hidden /> : <FileArrowUpIcon size={28} aria-hidden />}
        <span>
          <strong>{file ? file.name : "Choose a file or drop one here"}</strong>
          <span className="quiet small">
            {file
              ? `${bytes(file.size)}. Choose again to replace it.`
              : `Up to ${bytes(person.max_upload)}. Zip a software project to record what it needs to run.`}
          </span>
        </span>
      </label>

      <fieldset disabled={busy}>
        {!asset && (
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

      {stage && <Progress stage={stage} />}
      {problem && (
        <div id="upload-problem">
          <Notice tone="bad">{problem}</Notice>
        </div>
      )}
      <div className="dialog-end">
        <Dialog.Close render={<Button disabled={busy}>Cancel</Button>} />
        <Button type="submit" look="primary" busy={busy}>
          {asset ? "Preserve this version" : "Preserve"}
        </Button>
      </div>
    </form>
  );
}

function Progress({ stage }: { stage: Stage }) {
  const words = {
    fingerprint: "Taking a fingerprint on this computer",
    send: "Sending",
    store: "Placing copies on the nodes",
  }[stage.name];
  return (
    <div className="field">
      <label htmlFor="progress">{words}</label>
      <progress id="progress" max={1} value={"share" in stage ? stage.share : undefined} />
    </div>
  );
}
