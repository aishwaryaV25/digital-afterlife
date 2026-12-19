/** Where every piece is, and what would be left if some nodes were gone. Worked out here, so nothing has to break. */

export interface Piece {
  node: string;
  intact: boolean;
}

export interface Placed {
  id: string;
  title: string;
  /** The newest version first. */
  versions: { number: number; k: number; pieces: Piece[] }[];
}

type Version = Placed["versions"][number];

export function left({ pieces }: Version, lost: ReadonlySet<string>): number {
  return pieces.filter((piece) => piece.intact && !lost.has(piece.node)).length;
}

/** An asset counts as readable only if every one of its versions is. */
export const readable = (asset: Placed, lost: ReadonlySet<string>): boolean =>
  asset.versions.every((version) => left(version, lost) >= version.k);

/** The fewest nodes that can take a version with them, most harmful first. Empty if it is unreadable already. */
function fewest(version: Version, lost: ReadonlySet<string>): string[] {
  const held = new Map<string, number>();
  for (const { node, intact } of version.pieces) {
    if (intact && !lost.has(node)) held.set(node, (held.get(node) ?? 0) + 1);
  }
  let spare = left(version, lost) - version.k;
  const gone: string[] = [];
  for (const [node, pieces] of [...held].sort((a, b) => b[1] - a[1])) {
    if (spare < 0) break;
    gone.push(node);
    spare -= pieces;
  }
  return gone;
}

export interface Weakest {
  asset: Placed;
  nodes: string[];
}

/** The file that the smallest further loss would take. Null if there is nothing left to lose. */
export function weakest(assets: Placed[], lost: ReadonlySet<string>): Weakest | null {
  let found: Weakest | null = null;
  for (const asset of assets) {
    if (!readable(asset, lost)) continue;
    for (const version of asset.versions) {
      const nodes = fewest(version, lost);
      if (nodes.length > 0 && (!found || nodes.length < found.nodes.length)) found = { asset, nodes };
    }
  }
  return found;
}
