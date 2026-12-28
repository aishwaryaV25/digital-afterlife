import { useMemo } from "react";

import type { NodeInfo } from "../api";
import { useScene } from "./useScene";

/** More would be too small to tell apart. */
const MOST = 9;

interface RacksProps {
  nodes: NodeInfo[];
  gone: ReadonlySet<string>;
  onPick?: (name: string) => void;
}

/** The computers of this archive in 3D. Those that are gone have fallen over. */
export function Racks(props: RacksProps) {
  return props.nodes.length > 0 && props.nodes.length <= MOST ? <Drawn key={props.nodes.length} {...props} /> : null;
}

function Drawn({ nodes, gone, onPick }: RacksProps) {
  const machines = useMemo(
    () => ({ list: nodes.map(({ name }) => ({ up: !gone.has(name), copy: false })), flying: null }),
    [nodes, gone],
  );
  const labels = nodes.map(({ name }) => /^node-(\d+)$/.exec(name)?.[1] ?? name.slice(0, 8));
  const { canvas, drawn } = useScene(machines, {
    labels,
    ...(onPick && { onPick: (at: number) => onPick(nodes[at]!.name) }),
  });
  return drawn === "no" ? null : <canvas ref={canvas} className={drawn === "yes" ? "racks drawn" : "racks"} aria-hidden />;
}
