import { many } from "../lib/format";
import { Notice } from "./kit";

/** After a recovery, some of what is on record can still be out of reach. Nothing else on a page would say so. */
export function Missing({ versions }: { versions: number }) {
  return (
    <Notice tone="bad">
      {many(versions, "version")} in the history {versions === 1 ? "has" : "have"} not been found on any computer yet. Bring back
      the nodes that were away when this vault was recovered.
    </Notice>
  );
}
