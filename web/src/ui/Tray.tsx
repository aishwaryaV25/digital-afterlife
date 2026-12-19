import { CaretDownIcon, CaretUpIcon, XIcon } from "@phosphor-icons/react";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { many } from "../lib/format";
import { active, dismiss, dismissFinished, type Job, retry, useUploads } from "../uploads";
import { Button, StateMark } from "./kit";

function headline(jobs: Job[]): string {
  const busy = jobs.filter(active).length;
  if (busy) return `Preserving ${many(busy, "file")}`;
  const failed = jobs.filter((job) => job.stage === "failed").length;
  if (failed) return `${many(failed, "file")} did not arrive`;
  const added = jobs.filter((job) => job.stage === "done").length;
  return added ? `${many(added, "file")} preserved` : "Nothing new to preserve";
}

/** What is being uploaded, on every page. */
export function Tray() {
  const jobs = useUploads();
  const [folded, setFolded] = useState(false);
  if (jobs.length === 0) return null;
  return (
    <section className="tray" aria-label="Uploads">
      <header>
        <h2 aria-live="polite">{headline(jobs)}</h2>
        <Button look="plain" square slim aria-expanded={!folded} aria-label="Show uploads" onClick={() => setFolded(!folded)}>
          {folded ? <CaretUpIcon size={16} aria-hidden /> : <CaretDownIcon size={16} aria-hidden />}
        </Button>
        {!jobs.some((job) => active(job) || job.stage === "failed") && (
          <Button look="plain" square slim aria-label="Close uploads" onClick={dismissFinished}>
            <XIcon size={16} aria-hidden />
          </Button>
        )}
      </header>
      {!folded && (
        <ul>
          {jobs.map((job) => (
            <Row key={job.id} job={job} />
          ))}
        </ul>
      )}
    </section>
  );
}

const DOING = {
  waiting: "Waiting",
  fingerprint: "Taking a fingerprint",
  send: "Sending",
  store: "Placing copies on the nodes",
};

function Row({ job }: { job: Job }) {
  const { stage, file, asset } = job;
  return (
    <li>
      <div className="tray-file">
        {asset ? (
          <Link to="/asset/$id" params={{ id: asset.id }}>
            {asset.title}
          </Link>
        ) : (
          <span>{file.name}</span>
        )}
        {stage === "done" ? (
          <StateMark tone={job.recorded ? "good" : "warn"}>
            {job.recorded ? "Preserved" : "Preserved, but too few nodes have the record yet"}
          </StateMark>
        ) : stage === "known" ? (
          <StateMark tone="off">Already here</StateMark>
        ) : stage === "failed" ? (
          <StateMark tone="bad">{job.problem}</StateMark>
        ) : (
          <>
            <span className="quiet small">{DOING[stage]}</span>
            <progress
              aria-label={`Progress of ${file.name}`}
              max={1}
              value={stage === "store" ? undefined : stage === "waiting" ? 0 : job.share}
            />
          </>
        )}
      </div>
      {stage === "failed" && (
        <Button slim onClick={() => retry(job.id)}>
          Try again<span className="hidden"> with {file.name}</span>
        </Button>
      )}
      {stage === "known" && (
        <Button slim onClick={() => retry(job.id, true)}>
          Add anyway<span className="hidden">: {file.name}</span>
        </Button>
      )}
      <Button look="plain" square slim aria-label={`${active(job) ? "Cancel" : "Remove"} ${file.name}`} onClick={() => dismiss(job.id)}>
        <XIcon size={16} aria-hidden />
      </Button>
    </li>
  );
}
