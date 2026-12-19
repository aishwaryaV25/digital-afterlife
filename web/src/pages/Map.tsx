import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import type { NodeInfo } from "../api";
import { count, list, many } from "../lib/format";
import { left, type Placed, readable, weakest } from "../lib/placement";
import { nodes as nodesQuery, placement } from "../live";
import { Bones, Button, Failure, Heading, StateMark, Wide } from "../ui/kit";
import { Missing } from "../ui/Missing";

/** Enough to see the pattern. The sentence above the table is about all of them. */
const ROWS = 100;

function headline(assets: Placed[], lost: ReadonlySet<string>, missing: number): string {
  if (missing) return `${many(missing, "version")} ${missing === 1 ? "is" : "are"} still missing`;
  if (assets.length === 0) return "Nothing is kept here yet";
  const gone = assets.filter((asset) => !readable(asset, lost)).length;
  if (gone) return `${many(gone, "file")} could not be read`;
  const spare = (weakest(assets, lost)?.nodes.length ?? 1) - 1;
  const more = lost.size ? "more " : "";
  if (spare === 0) return `Losing one ${more}node could lose a file`;
  return `Every file survives losing any ${spare === 1 ? "one" : count(spare)} ${more}${spare === 1 ? "node" : "nodes"}`;
}

export function MapPage() {
  const placed = useQuery(placement);
  const known = useQuery(nodesQuery);
  /** Null until someone tries something. Then the map stops following what really happens. */
  const [tried, setTried] = useState<ReadonlySet<string> | null>(null);

  const error = placed.error ?? known.error;
  if (error || !placed.data || !known.data) {
    return (
      <div className="page">
        <Heading title="Map" />
        {error ? <Failure error={error} retry={() => void Promise.all([placed.refetch(), known.refetch()])} /> : <Bones lines={8} />}
      </div>
    );
  }
  const { items, total } = placed.data;
  const down = new Set(known.data.filter((node) => !node.up).map((node) => node.name));
  const lost = tried ?? down;
  const toggle = (names: string[]) => {
    const all = names.every((name) => lost.has(name));
    const after = new Set(lost);
    for (const name of names) {
      if (all) after.delete(name);
      else after.add(name);
    }
    setTried(after);
  };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Heading title="Map">{headline(items, lost, placed.data.missing)}</Heading>
          <p className="quiet">
            Each block is a copy, or a piece, of one file. Choose a node or a whole zone to see what would happen without
            it. This only tries it out on paper.
          </p>
        </div>
        {tried && (
          <Button look="primary" onClick={() => setTried(null)}>
            Show how it really is
          </Button>
        )}
      </div>
      <p aria-live="polite" className={tried ? "what-if" : undefined}>
        {tried && (tried.size ? `Without ${list([...tried].sort())}: ` : "With every node: ")}
        {consequence(items, lost, placed.data.missing > 0)}
      </p>
      {placed.data.missing > 0 && <Missing versions={placed.data.missing} />}
      {items.length > 0 && <Grid assets={items} nodes={known.data} lost={lost} down={down} toggle={toggle} />}
      {(items.length > ROWS || total > items.length) && (
        <p className="quiet small">
          The table shows the newest {count(Math.min(ROWS, items.length))} of {count(total)} files.
          {total > items.length && ` What is said above is about the newest ${count(items.length)}.`}
        </p>
      )}
    </div>
  );
}

function consequence(assets: Placed[], lost: ReadonlySet<string>, missing: boolean): string {
  const all = missing ? "Everything that was found" : "Every file";
  if (assets.length === 0) return "Once something is preserved, you can see here where every copy of it is.";
  const gone = assets.filter((asset) => !readable(asset, lost));
  if (gone.length) {
    const names = gone.slice(0, 3).map((asset) => asset.title);
    if (gone.length > 3) names.push(`${count(gone.length - 3)} more`);
    return `${list(names)} could not be read until enough of the nodes are back.`;
  }
  const first = weakest(assets, lost);
  if (!first) return `${all} can be read.`;
  const nodes = first.nodes.toSorted();
  const loss = nodes.length > 1 ? `${list(nodes)} all went` : `${nodes[0]} went`;
  return `${all} can be read. The first to be lost would be ${first.asset.title}, if ${loss}${lost.size ? " as well" : ""}.`;
}

interface GridProps {
  assets: Placed[];
  nodes: NodeInfo[];
  lost: ReadonlySet<string>;
  down: ReadonlySet<string>;
  toggle: (names: string[]) => void;
}

function Grid({ assets, nodes, lost, down, toggle }: GridProps) {
  const zones = [...new Set(nodes.map((node) => node.zone))].map(
    (zone) => [zone, nodes.filter((node) => node.zone === zone)] as const,
  );
  const ordered = zones.flatMap(([, members]) => members);
  return (
    <Wide label="Where every copy is">
      <table className="table map">
        <thead>
          <tr>
            <td />
            {zones.map(([zone, members]) => {
              const names = members.map((node) => node.name);
              const out = names.every((name) => lost.has(name));
              return (
                <th key={zone} scope="colgroup" colSpan={members.length} className="zone">
                  <button type="button" aria-pressed={out} onClick={() => toggle(names)}>
                    {zone}
                    <span className="hidden">, the whole zone gone</span>
                  </button>
                </th>
              );
            })}
            <td />
          </tr>
          <tr>
            <th scope="col">File</th>
            {ordered.map((node) => (
              <th key={node.name} scope="col" className="node">
                <button type="button" aria-pressed={lost.has(node.name)} onClick={() => toggle([node.name])}>
                  {node.name}
                  <span className="hidden"> gone</span>
                </button>
                {down.has(node.name) && <span className="small">Really down</span>}
              </th>
            ))}
            <th scope="col">Left</th>
          </tr>
        </thead>
        <tbody>
          {assets.slice(0, ROWS).map((asset) => (
            <Row key={asset.id} asset={asset} nodes={ordered} lost={lost} />
          ))}
        </tbody>
      </table>
    </Wide>
  );
}

function Row({ asset, nodes, lost }: { asset: Placed; nodes: NodeInfo[]; lost: ReadonlySet<string> }) {
  const version = asset.versions[0]!;
  const good = left(version, lost);
  const whole = version.pieces.length;
  const safe = readable(asset, lost);
  const word = version.k === 1 ? "copies" : "pieces";
  return (
    <tr className={safe ? undefined : "gone"}>
      <th scope="row">
        <Link to="/asset/$id" params={{ id: asset.id }} className="title">
          {asset.title}
        </Link>
      </th>
      {nodes.map((node) => {
        const here = version.pieces.filter((piece) => piece.node === node.name);
        const state = here.length === 0 ? "none" : lost.has(node.name) ? "lost" : here.every((piece) => piece.intact) ? "intact" : "damaged";
        const words = { none: "Nothing", lost: "Gone", intact: "Intact", damaged: "Damaged or missing" }[state];
        return (
          <td key={node.name} className={lost.has(node.name) ? "out" : undefined}>
            <i className={`slot ${state}`} aria-hidden />
            <span className="hidden">{words}</span>
          </td>
        );
      })}
      <td>
        <StateMark tone={!safe ? "bad" : good < whole ? "warn" : "good"}>
          {safe ? `${good} of ${whole} ${word}` : good >= version.k ? "An older version is lost" : `${good} of ${whole}, not enough`}
        </StateMark>
      </td>
    </tr>
  );
}
