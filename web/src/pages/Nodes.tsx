import { ArrowsClockwiseIcon, PlugsConnectedIcon, PlugsIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { type NodeInfo, type Overview, post, type Round, type VaultInfo } from "../api";
import { bytes, count, list, many } from "../lib/format";
import { about, nodes, overview, refresh, useMe, vaults } from "../live";
import { Ago, Bones, Button, Failure, Heading, Notice, StateMark, Wide } from "../ui/kit";
import { complain, tell } from "../ui/toast";
import { RecoverySection } from "./Recovery";

function headline(all: NodeInfo[]): string {
  const down = all.filter((node) => !node.up).map((node) => node.name);
  if (down.length === 0) return `All ${all.length} storage nodes are working`;
  if (down.length === all.length) return "No storage node is answering";
  return `${list(down)} ${down.length === 1 ? "is" : "are"} not answering`;
}

function result({ checked, unanswered, damaged, repaired, unrecoverable }: Round): string {
  const found = damaged
    ? `Found ${many(damaged, "damaged copy", "damaged copies")} and repaired ${count(repaired)}.`
    : "Every one matched its fingerprint.";
  const lost = unrecoverable ? ` ${many(unrecoverable, "file")} cannot be read right now.` : "";
  const away = unanswered ? ` ${many(unanswered, "copy", "copies")} could not be checked, because a node did not answer.` : "";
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
          <Heading title={data ? headline(data) : "Storage"} />
          <p className="quiet">
            A storage node is a separate service with its own disk. Copies of one file go to different places, so that one
            fire or one bad disk takes at most one of them.
            {demo && " In this demonstration they all run on one computer, which shows the mechanism but not the distance."}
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
                <strong>{node.name} objects to the ledger.</strong> {node.complaint}
              </Notice>
            ))}
          <NodeTable rows={data} summary={summary} canDrill={person.faults} />
          {summary && summary.original_bytes > 0 && (
            <p className="quiet">
              The files themselves take {bytes(summary.original_bytes)}. With every copy and piece, the nodes hold{" "}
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

interface TableProps {
  rows: NodeInfo[];
  summary: Overview | undefined;
  canDrill: boolean;
}

function NodeTable({ rows, summary, canDrill }: TableProps) {
  const most = Math.max(...rows.map((node) => node.bytes), 1);
  return (
    <Wide label="Nodes">
      <table className="table nodes stacks">
        <thead>
          <tr>
            <th scope="col">Node</th>
            <th scope="col">State</th>
            <th scope="col">Holds</th>
            <th scope="col">Free space</th>
            <th scope="col">History entries signed</th>
            {canDrill && (
              <th scope="col">
                <span className="hidden">Drill</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((node) => (
            <tr key={node.name}>
              <th scope="row">
                <span className="title">{node.name}</span>
                <span className="quiet small">{node.zone}</span>
              </th>
              <td data-label="State">
                <StateMark tone={node.up ? "good" : "warn"}>{node.up ? "Answering" : "Not answering"}</StateMark>
                <span className="quiet small block">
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
              </td>
              <td data-label="Holds">
                <span>
                  {bytes(node.bytes)}
                  <span className="quiet small"> in {many(node.blobs, "piece")}</span>
                </span>
                <span className="held" aria-hidden>
                  <i style={{ width: `${(node.bytes / most) * 100}%` }} />
                </span>
              </td>
              <td data-label="Free space">
                {node.disk_total > 0 ? (
                  <>
                    <span>{bytes(node.disk_free)}</span>
                    <span className="quiet small block">of {bytes(node.disk_total)}</span>
                  </>
                ) : (
                  <span className="quiet">Unknown</span>
                )}
              </td>
              <td data-label="Witnessed">
                <span>
                  {summary && node.witnessed >= summary.ledger_size ? "All " : ""}
                  {count(node.witnessed)}
                  {summary && node.witnessed < summary.ledger_size && ` of ${count(summary.ledger_size)}`}
                </span>
              </td>
              {canDrill && (
                <td>
                  <Outage node={node} />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </Wide>
  );
}

function Outage({ node }: { node: NodeInfo }) {
  const drill = useMutation({
    mutationFn: (action: "offline" | "online") => post(`/nodes/${node.name}/drill`, { action }),
    // Says what was asked for. By now the node itself may already be shown in its new state.
    onSuccess: (_, action) => {
      refresh("nodes");
      if (action === "offline") tell(`${node.name} is offline`, "Files stay readable from the other nodes. Open one and try.");
      else tell(`${node.name} is back`, "Whatever it missed will be repaired in the next round.");
    },
    onError: complain,
  });
  return (
    <Button slim busy={drill.isPending} onClick={() => drill.mutate(node.up ? "offline" : "online")}>
      {!drill.isPending && (node.up ? <PlugsIcon size={16} aria-hidden /> : <PlugsConnectedIcon size={16} aria-hidden />)}
      {node.up ? "Take offline" : "Bring back"}
      <span className="hidden"> {node.name}</span>
    </Button>
  );
}
