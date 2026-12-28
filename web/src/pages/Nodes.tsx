import { ArrowsClockwiseIcon, PlugsConnectedIcon, PlugsIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { type NodeInfo, type Overview, post, type Round, type VaultInfo } from "../api";
import { bytes, computer, computers, count, list, many, sentence } from "../lib/format";
import { about, nodes, overview, refresh, useMe, vaults } from "../live";
import { Ago, Bones, Button, Failure, Heading, Notice, StateMark, Wide } from "../ui/kit";
import { Racks } from "../ui/Racks";
import { complain, tell } from "../ui/toast";
import { RecoverySection } from "./Recovery";

function headline(all: NodeInfo[]): string {
  const down = all.filter((node) => !node.up).map((node) => node.name);
  if (down.length === 0) return `All ${all.length} computers are working`;
  if (down.length === all.length) return "No computer is answering";
  return `${sentence(computers(down))} ${down.length === 1 ? "is" : "are"} not answering`;
}

function result({ checked, unanswered, damaged, repaired, unrecoverable }: Round): string {
  const found = damaged
    ? `Found ${many(damaged, "damaged copy", "damaged copies")} and repaired ${count(repaired)}.`
    : "Every one matched its fingerprint.";
  const lost = unrecoverable ? ` ${many(unrecoverable, "file")} cannot be read right now.` : "";
  const away = unanswered ? ` ${many(unanswered, "copy", "copies")} could not be checked, because a computer did not answer.` : "";
  return `Read back ${many(checked, "copy", "copies")}. ${found}${away}${lost}`;
}

export function NodesPage() {
  const person = useMe();
  const demo = useQuery(about).data?.demo;
  const summary = useQuery(overview).data;
  const { data, error, refetch } = useQuery(nodes);

  const check = useMutation({
    mutationFn: () => post<Round>("/nodes/check"),
    onSuccess: (round) => {
      refresh("monitor");
      tell("Check finished", result(round));
    },
    onError: complain,
  });

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Heading title={data ? headline(data) : "Computers"} />
          <p className="quiet">
            These computers keep the files. Copies of one file go to different places, so that one fire or one bad disk
            cannot take them all.
            {demo && " In this demonstration, five programs on one machine play the five computers."}
          </p>
        </div>
        {person.role === "admin" && (
          <Button look="primary" busy={check.isPending} onClick={() => check.mutate()}>
            {!check.isPending && <ArrowsClockwiseIcon size={18} weight="bold" aria-hidden />}
            Check every copy now
          </Button>
        )}
      </div>

      {error ? (
        <Failure error={error} retry={() => void refetch()} />
      ) : data ? (
        <>
          {data
            .filter((node) => node.complaint)
            .map((node) => (
              <Notice key={node.name} tone="bad">
                <strong>{sentence(computer(node.name))} objects to the history.</strong> {node.complaint}
              </Notice>
            ))}
          <NodeCards rows={data} summary={summary} canDrill={person.faults} />
          {summary && summary.original_bytes > 0 && (
            <p className="quiet">
              The files themselves take {bytes(summary.original_bytes)}. With every copy and piece, the computers hold{" "}
              {bytes(summary.stored_bytes)}.
            </p>
          )}
        </>
      ) : (
        <Bones lines={6} />
      )}
      <VaultSection />
      {person.role === "admin" && data && <RecoverySection nodes={data.length} />}
    </div>
  );
}

/** Only where several vaults share the archive. With a single one there is nothing to choose between. */
function VaultSection() {
  const { data } = useQuery(vaults);
  if (!data?.length) return null;
  const silent = data.filter((vault) => !vault.answering).map((vault) => vault.name);
  return (
    <section className="stack" aria-labelledby="vaults">
      <h2 id="vaults">
        {silent.length ? `${list(silent)} ${silent.length === 1 ? "is" : "are"} silent` : "Who runs this archive"}
      </h2>
      <p className="quiet">
        {data.length === 1
          ? "One vault is running. Others can join it, and then take over if it stops."
          : "These vaults share the archive. If one stops, the others go on. One at a time also leads, which means that it checks and repairs the copies."}
      </p>
      <Wide label="Vaults">
        <table className="table stacks">
          <thead>
            <tr>
              <th scope="col">Vault</th>
              <th scope="col">State</th>
              <th scope="col">Running</th>
              <th scope="col">Part</th>
            </tr>
          </thead>
          <tbody>
            {data.map((vault) => (
              <VaultRow key={`${vault.name} ${vault.started_at}`} vault={vault} />
            ))}
          </tbody>
        </table>
      </Wide>
    </section>
  );
}

function part({ answering, leads }: VaultInfo): string {
  if (!answering) return "None for now";
  return leads ? "Leads" : "Ready to take over";
}

function VaultRow({ vault }: { vault: VaultInfo }) {
  return (
    <tr>
      <th scope="row">
        <span className="title">{vault.name}</span>
        {vault.here && <span className="quiet small">Answered you just now</span>}
      </th>
      <td data-label="State">
        <StateMark tone={vault.answering ? "good" : "warn"}>{vault.answering ? "Running" : "Silent"}</StateMark>
        {!vault.answering && (
          <span className="quiet small block">
            Last heard from <Ago at={vault.seen_at} />
          </span>
        )}
      </td>
      <td data-label="Running">
        Since <Ago at={vault.started_at} />
      </td>
      <td data-label="Part">{part(vault)}</td>
    </tr>
  );
}

interface CardsProps {
  rows: NodeInfo[];
  summary: Overview | undefined;
  canDrill: boolean;
}

function NodeCards({ rows, summary, canDrill }: CardsProps) {
  const down = useMemo(() => new Set(rows.filter((node) => !node.up).map((node) => node.name)), [rows]);
  const most = Math.max(...rows.map((node) => node.bytes), 1);
  return (
    <section className="stage night" aria-label="The computers">
      <Racks nodes={rows} gone={down} />
      <ul className="nodes">
        {rows.map((node) => (
          <li key={node.name} className={node.up ? "" : "down"}>
            <h2>{sentence(computer(node.name))}</h2>
            <span className="quiet small">In {node.zone}</span>
            <StateMark tone={node.up ? "good" : "warn"}>{node.up ? "Working" : "Not answering"}</StateMark>
            <span className="quiet small">
              {node.up ? (
                node.since && (
                  <>
                    Since <Ago at={node.since} />
                  </>
                )
              ) : node.last_seen ? (
                <>
                  Last heard from <Ago at={node.last_seen} />
                </>
              ) : (
                "Never heard from"
              )}
            </span>
            <dl>
              <div>
                <dt>Holds</dt>
                <dd>
                  {bytes(node.bytes)} in {many(node.blobs, "piece")}
                  <span className="held" aria-hidden>
                    <i style={{ width: `${(node.bytes / most) * 100}%` }} />
                  </span>
                </dd>
              </div>
              <div>
                <dt>Free space</dt>
                <dd>{node.disk_total > 0 ? `${bytes(node.disk_free)} of ${bytes(node.disk_total)}` : "Unknown"}</dd>
              </div>
              <div>
                <dt>History entries signed</dt>
                <dd>
                  {summary && node.witnessed >= summary.ledger_size ? "All " : ""}
                  {count(node.witnessed)}
                  {summary && node.witnessed < summary.ledger_size && ` of ${count(summary.ledger_size)}`}
                </dd>
              </div>
            </dl>
            {canDrill && <Outage node={node} />}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Outage({ node }: { node: NodeInfo }) {
  const name = sentence(computer(node.name));
  const drill = useMutation({
    mutationFn: (action: "offline" | "online") => post(`/nodes/${node.name}/drill`, { action }),
    // Says what was asked for. By now the node itself may already be shown in its new state.
    onSuccess: (_, action) => {
      refresh("nodes");
      if (action === "offline") tell(`${name} is offline`, "Files stay readable from the other computers. Open one and try.");
      else tell(`${name} is back`, "Whatever it missed will be repaired in the next round.");
    },
    onError: complain,
  });
  return (
    <Button slim busy={drill.isPending} onClick={() => drill.mutate(node.up ? "offline" : "online")}>
      {!drill.isPending && (node.up ? <PlugsIcon size={16} aria-hidden /> : <PlugsConnectedIcon size={16} aria-hidden />)}
      {node.up ? "Take offline" : "Bring back"}
      <span className="hidden"> {computer(node.name)}</span>
    </Button>
  );
}
