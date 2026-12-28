import { CheckIcon, CircleNotchIcon, PlayIcon, XIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { type Asset, post, type Rebuild, type Version } from "../../api";
import type { Tone } from "../../lib/events";
import { duration } from "../../lib/format";
import { rebuilds, refresh, useMe } from "../../live";
import { Ago, Button, Code, Failure, StateMark } from "../../ui/kit";
import { complain } from "../../ui/toast";

const STEPS: Record<string, string> = {
  content: "Read the archive back from the computers",
  manifest: "Match its manifest with the ledger",
  recipe: "Work out what it needs",
  unpack: "Unpack it",
  runtime: "Prepare its version of Python",
  dependencies: "Install what it depends on",
  program: "Run the program",
  output: "Compare what it printed",
};

const OUTCOMES: Record<Rebuild["state"], { text: string; tone: Tone }> = {
  queued: { text: "Waiting for its turn", tone: "off" },
  running: { text: "Running now", tone: "off" },
  reconstructed: { text: "It still works, and printed exactly what it should", tone: "good" },
  partial: { text: "It ran, but not in the way the project describes", tone: "warn" },
  failed: { text: "It did not work", tone: "bad" },
  interrupted: { text: "Interrupted before it finished", tone: "warn" },
};

/** Proof that archived software still runs: rebuild it from what was preserved, and compare its output. */
export function RebuildSection({ asset, version }: { asset: Asset; version: Version }) {
  const person = useMe();
  const { data, error, refetch } = useQuery(rebuilds(asset.id, version.number));
  const start = useMutation({
    mutationFn: () => post(`/assets/${asset.id}/versions/${version.number}/rebuilds`),
    onSuccess: () => refresh("rebuilds"),
    onError: complain,
  });

  const recipe = version.environment?.rebuild;
  const runner = version.rebuild?.runner;
  const [latest, ...earlier] = data ?? [];
  const going = latest?.state === "queued" || latest?.state === "running";
  return (
    <section className="stack">
      <div className="panel-head">
        <div>
          <h2>Does it still run?</h2>
          {recipe ? (
            <p>
              The project says to run <code>{recipe.command.join(" ")}</code> and records the fingerprint of what it
              should print.{" "}
              {runner === "docker" && "The vault can rebuild it in a container with no network access and compare."}
              {runner === "venv" &&
                "This vault's operator trusts this exact archive, so the vault can rebuild and run it directly."}
            </p>
          ) : (
            <p>{version.rebuild?.reason ?? "The project does not say how to run it or what it should print."}</p>
          )}
        </div>
        {runner && asset.can_manage && person.role !== "reader" && (
          <Button busy={start.isPending || going} onClick={() => start.mutate()}>
            {!start.isPending && !going && <PlayIcon size={18} aria-hidden />}
            {going ? "Rebuilding" : latest ? "Rebuild again" : "Rebuild it"}
          </Button>
        )}
      </div>

      {error ? <Failure error={error} retry={() => void refetch()} /> : latest && <Attempt attempt={latest} open />}
      {earlier.length > 0 && (
        <details className="more">
          <summary>Earlier rebuilds</summary>
          {earlier.map((attempt) => (
            <Attempt key={attempt.id} attempt={attempt} />
          ))}
        </details>
      )}

      {recipe && !runner && (
        <>
          <p className="quiet">{version.rebuild?.reason} You can do it elsewhere: export the capsule, then run</p>
          <Code label="Command">afterlife rebuild capsule.zip</Code>
        </>
      )}
      {recipe && (
        <a href={`/api/assets/${asset.id}/versions/${version.number}/containerfile`} download>
          Download the container recipe
        </a>
      )}
    </section>
  );
}

function Attempt({ attempt, open = false }: { attempt: Rebuild; open?: boolean }) {
  const { state, steps, output, log } = attempt;
  const { text, tone } = OUTCOMES[state];
  const going = state === "queued" || state === "running";
  return (
    <div className="attempt">
      <div className="attempt-head" aria-live={open ? "polite" : undefined}>
        {going ? (
          <span className="state">
            <CircleNotchIcon size={18} className="spin" aria-hidden />
            {text}
          </span>
        ) : (
          <StateMark tone={tone}>{text}</StateMark>
        )}
        <span className="quiet small">
          {attempt.python_version && `Python ${attempt.python_version}, `}
          asked for by {attempt.requested_by} <Ago at={attempt.requested_at} />
        </span>
      </div>
      {steps.length > 0 && (
        <ol className="steps">
          {steps.map((step) => (
            <li key={step.name} className={step.ok ? "" : "failed"}>
              {step.ok ? <CheckIcon size={16} weight="bold" aria-hidden /> : <XIcon size={16} weight="bold" aria-hidden />}
              <span>
                {STEPS[step.name] ?? step.name}
                {!step.ok && <span className="hidden"> failed</span>}
                {step.detail && <span className="quiet small block">{step.detail}</span>}
              </span>
              <span className="quiet small">{duration(step.duration_ms)}</span>
            </li>
          ))}
        </ol>
      )}
      {output && (
        <details className="more" open={open && state === "reconstructed"}>
          <summary>What it printed</summary>
          <Code label="What it printed">{output}</Code>
        </details>
      )}
      {log && state !== "reconstructed" && (
        <details className="more" open={open}>
          <summary>What went wrong</summary>
          <Code label="What went wrong">{log}</Code>
        </details>
      )}
    </div>
  );
}
