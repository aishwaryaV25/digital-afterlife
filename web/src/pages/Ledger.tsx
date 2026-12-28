import { ArrowsClockwiseIcon, LockSimpleIcon, SealCheckIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { get, type InclusionProof, type LedgerEvent, post, type Recheck, type SealedEvent } from "../api";
import { describe } from "../lib/events";
import { computers, count, dateTime, many } from "../lib/format";
import { verifyInclusion } from "../lib/proof";
import { forget, type Judgement, judge, recall } from "../lib/trust";
import { about, ledger, queries, trust, useMe } from "../live";
import { Bones, Button, Code, Failure, Heading, Notice, StateMark } from "../ui/kit";
import { complain } from "../ui/toast";

const prove = (since: number) => get<{ proof: string[]; checkpoint: string }>(`/ledger/consistency?since=${since}`);

function headline(judgement: Judgement | undefined, size: number | undefined): string {
  if (judgement?.verdict === "bad") return "This history does not check out";
  if (size === undefined) return "History";
  if (!judgement || judgement.verdict === "none") return many(size, "entry", "entries");
  const signed = many(judgement.checkpoint.size, "entry", "entries");
  if (judgement.verdict === "first") return `${signed}, signed by ${judgement.signers.length} computers`;
  return `${signed}, and the past has not changed`;
}

export function LedgerPage() {
  const person = useMe();
  const [before, setBefore] = useState<number | null>(null);
  const { data, error, refetch, isPlaceholderData } = useQuery(ledger(before));
  const known = useQuery(trust);
  const published = useQuery(about).data;
  const judged = useQuery({
    queryKey: ["ledger", "judgement", known.data],
    queryFn: () => {
      // The public demonstration is made anew, with a new key, each time it is published. That is no alarm.
      if (published?.demo_read_only && recall()?.vaultKey !== known.data!.vault_key) forget();
      return judge(known.data!, prove);
    },
    enabled: Boolean(known.data && published),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });

  const entries = data?.entries ?? [];
  const last = entries.at(-1)?.seq ?? 0;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Heading title={headline(judged.data, data?.size)} />
          <p className="quiet">
            Everything that happens to a file is written down here, and nobody can quietly change it later. The
            computers sign this history, and none of them will sign one that changes the past.
          </p>
        </div>
        {person.role === "admin" && <RecheckButton />}
      </div>

      {judged.error ? <Failure error={judged.error} /> : judged.data && <Verdict judgement={judged.data} vaultKey={known.data!.vault_key} />}

      {error ? (
        <Failure error={error} retry={() => void refetch()} />
      ) : !data ? (
        <Bones lines={8} />
      ) : (
        <section aria-label="Entries" aria-busy={isPlaceholderData}>
          <ol className="ledger">
            {inRuns(entries).map((run) =>
              run.length > 1 ? (
                <Private key={run[0]!.seq} run={run} judgement={judged.data} />
              ) : (
                <Entry key={run[0]!.seq} entry={run[0]!} judgement={judged.data} />
              ),
            )}
          </ol>
          <nav className="pager" aria-label="Pages">
            <Button disabled={before === null} onClick={() => setBefore(null)}>
              Newest
            </Button>
            <span>
              Entries {count(last)} to {count(entries[0]?.seq ?? 0)}
            </span>
            <Button disabled={last === 0} onClick={() => setBefore(last)}>
              Older
            </Button>
          </nav>
        </section>
      )}
    </div>
  );
}

function Verdict({ judgement, vaultKey }: { judgement: Judgement; vaultKey: string }) {
  if (judgement.verdict === "none") return <Notice>No signed state yet. It appears after the next check.</Notice>;
  if (judgement.verdict === "bad") {
    return (
      <Notice tone="bad">
        <strong>{judgement.reason}</strong>
        {judgement.canForget && (
          <>
            <p>
              Ask whoever runs this vault, in person or by phone. It has an innocent explanation if the vault was
              deliberately started over, or if most of its computers were replaced since your last visit. Otherwise do not
              rely on what it shows.
            </p>
            <Button
              slim
              onClick={() => {
                forget();
                void queries.invalidateQueries({ queryKey: ["ledger"] });
                void queries.resetQueries({ queryKey: ["ledger", "judgement"] });
              }}
            >
              Forget the old history and trust this one
            </Button>
          </>
        )}
      </Notice>
    );
  }
  const { verdict, signers, seen, checkpoint } = judgement;
  return (
    <div className="seal">
      <SealCheckIcon size={36} weight="fill" aria-hidden />
      <div>
        <p>
          {verdict === "first"
            ? "This browser checked the signatures and will remember this state. On later visits it can tell if the past was changed."
            : verdict === "grown"
              ? `This browser saw ${many(seen, "entry", "entries")} last time. It checked that they are still the beginning of this history.`
              : "This browser checked the signatures. This is the same state it remembers."}
        </p>
        <p className="quiet small">
          Signed by the vault and {computers(signers)}, up to entry {count(checkpoint.size - 1)}. The checking code comes from
          this vault too, so for evidence that does not depend on it, export a file as one zip.
        </p>
        <details className="more small">
          <summary>The vault's key</summary>
          <p className="quiet">Give this to people who receive such a zip from you, so that they can check whose it is.</p>
          <Code label="The vault's key">{vaultKey}</Code>
        </details>
      </div>
    </div>
  );
}

interface EntryProps {
  entry: LedgerEvent | SealedEvent;
  judgement: Judgement | undefined;
}

type AnyEntry = LedgerEvent | SealedEvent;

/** Private entries that follow each other go together, so that they do not bury the rest. */
function inRuns(entries: AnyEntry[]): AnyEntry[][] {
  const runs: AnyEntry[][] = [];
  for (const entry of entries) {
    const last = runs.at(-1);
    if (last && entry.entry === null && last[0]!.entry === null) last.push(entry);
    else runs.push([entry]);
  }
  return runs;
}

function Private({ run, judgement }: { run: AnyEntry[]; judgement: Judgement | undefined }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="private">
      <details onToggle={(event) => event.target === event.currentTarget && setOpen(event.currentTarget.open)}>
        <summary>
          <span className="seq">{run[0]!.seq}</span>
          <span className="state quiet">
            <LockSimpleIcon size={18} weight="fill" aria-hidden />
            <span className="event-text">{many(run.length, "private entry", "private entries")} (down to {run.at(-1)!.seq}), not shared with you</span>
          </span>
        </summary>
        {open && (
          <ol>
            {run.map((entry) => (
              <Entry key={entry.seq} entry={entry} judgement={judgement} />
            ))}
          </ol>
        )}
      </details>
    </li>
  );
}

function Entry({ entry, judgement }: EntryProps) {
  const said = entry.entry === null ? null : describe(entry as LedgerEvent);
  const event = entry as LedgerEvent;
  return (
    <li>
      <details>
        <summary>
          <span className="seq">{entry.seq}</span>
          {said ? (
            <StateMark tone={said.tone}>
              <span className="event-text">{said.text}</span>
            </StateMark>
          ) : (
            <span className="state quiet">
              <LockSimpleIcon size={18} weight="fill" aria-hidden />
              <span className="event-text">Private, about something not shared with you</span>
            </span>
          )}
          {said && (
            <span className="quiet small when">
              {dateTime(event.at)}
              {event.actor !== "the vault" && ` by ${event.actor}`}
            </span>
          )}
        </summary>
        <Detail entry={entry} judgement={judgement} />
      </details>
    </li>
  );
}

/** Climb from an entry's hash to the root that this page has just judged, and to no other. */
async function checkEntry({ seq, leaf }: LedgerEvent | SealedEvent, judgement: Judgement): Promise<string> {
  if (judgement.verdict === "bad") throw new Error("This history does not check out, so belonging to it proves nothing.");
  if (judgement.verdict === "none" || seq >= judgement.checkpoint.size) {
    throw new Error("The computers have not signed this entry yet. Try again in a moment.");
  }
  const { checkpoint, signers } = judgement;
  const { proof } = await get<InclusionProof>(`/ledger/${seq}/proof?size=${checkpoint.size}`);
  if (!verifyInclusion(leaf, seq, checkpoint.size, proof, checkpoint.root)) {
    throw new Error("This entry is not part of the history the computers signed.");
  }
  return `Part of the history. ${many(proof.length, "hash", "hashes")} lead from it to the state that ${signers.length} computers signed.`;
}

function Detail({ entry, judgement }: EntryProps) {
  const check = useMutation({ mutationFn: () => checkEntry(entry, judgement!) });
  return (
    <div className="detail">
      {entry.entry === null ? (
        <p>Its fingerprint is shown so that you can still check that nothing was inserted, removed or changed.</p>
      ) : (
        <Code label={`Entry ${entry.seq}`}>{JSON.stringify(JSON.parse(entry.entry), null, 2)}</Code>
      )}
      {entry.entry !== null && (entry as LedgerEvent).asset && (
        <Link to="/asset/$id" params={{ id: (entry as LedgerEvent).asset! }}>
          Go to the file
        </Link>
      )}
      <p className="small">
        Fingerprint <span className="mono">{entry.leaf}</span>
      </p>
      <div className="proof" aria-live="polite">
        <Button slim busy={check.isPending} disabled={!judgement} onClick={() => check.mutate()}>
          Prove it is in the history<span className="hidden">, entry {entry.seq}</span>
        </Button>
        {check.data && <StateMark tone="good">{check.data}</StateMark>}
        {check.error && <StateMark tone="bad">{check.error.message}</StateMark>}
      </div>
    </div>
  );
}

function RecheckButton() {
  const [result, setResult] = useState<Recheck | null>(null);
  const recheck = useMutation({
    mutationFn: () => post<Recheck>("/ledger/recheck"),
    onSuccess: setResult,
    onError: complain,
  });
  return (
    <div className="recheck">
      <Button busy={recheck.isPending} onClick={() => recheck.mutate()}>
        {!recheck.isPending && <ArrowsClockwiseIcon size={18} aria-hidden />}
        Compare with the computers
      </Button>
      <div aria-live="polite">{result && <RecheckResult result={result} />}</div>
    </div>
  );
}

function RecheckResult({ result }: { result: Recheck }) {
  const { chain_intact: intact, matches_witnesses: matches, nodes, entries, witnessed_size: witnessed } = result;
  const agreeing = nodes.filter((node) => node.verdict === "agrees");
  const others = nodes.filter((node) => node.verdict !== "agrees");
  const good = intact && matches === true;
  const broken = !intact || matches === false;
  return (
    <StateMark tone={good ? "good" : broken ? "bad" : "warn"}>
      <span className="event-text">
        {!intact
          ? `The chain breaks at entry ${result.first_problem}.`
          : matches === false
            ? "The computers remember a different history."
            : matches === null
              ? "Too few computers answered to be sure."
              : `${entries === witnessed ? "All" : "The first"} ${many(witnessed, "entry", "entries")} match what ${agreeing.length} computers hold.${entries > witnessed ? ` The newest ${entries - witnessed} are not signed yet.` : ""}`}{" "}
        {others.map((node) => `${node.node}: ${node.verdict}.`).join(" ")}
      </span>
    </StateMark>
  );
}
