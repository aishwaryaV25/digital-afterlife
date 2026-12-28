/** What the computers held after each entry in the history of a file, worked out from the entries alone. */

import type { LedgerEvent } from "../api";

export type Held = "good" | "bad" | "none";

export interface Moment {
  event: LedgerEvent;
  /** By computer. */
  held: Record<string, Held>;
  off: string[];
  /** A copy that was made at this moment. */
  made: { from: string; to: string } | null;
}

const text = (value: unknown) => (typeof value === "string" ? value : "");
const texts = (value: unknown) => (Array.isArray(value) ? value.filter((one) => typeof one === "string") : []);

export function replay(events: readonly LedgerEvent[]): { computers: string[]; moments: Moment[] } {
  const seen = new Set<string>();
  const moments: Moment[] = [];
  let held: Record<string, Held> = {};
  let off = new Set<string>();
  // The newest version is followed. Older ones are kept too, but one picture can only show one.
  let object: unknown;
  for (const event of [...events].sort((a, b) => a.seq - b.seq)) {
    const { data } = event;
    const node = text(data.node);
    const about = data.object_id === undefined || data.object_id === object;
    let made: Moment["made"] = null;
    if (event.type === "version.added") {
      object = data.object_id;
      held = Object.fromEntries(texts(data.nodes).map((name) => [name, "good" as const]));
    } else if (event.type === "asset.withdrawn") {
      held = {};
    } else if (event.type === "drill.run") {
      off = new Set(off);
      if (data.action === "offline") off.add(node);
      if (data.action === "online") off.delete(node);
      if (data.action === "corrupt" && held[node]) held = { ...held, [node]: "bad" };
      if (data.action === "delete" && held[node]) held = { ...held, [node]: "none" };
    } else if (event.type === "fragment.damaged" && about) {
      held = { ...held, [node]: data.found === "corrupt" ? "bad" : "none" };
    } else if ((event.type === "fragment.repaired" || event.type === "fragment.moved") && about) {
      held = { ...held, [node]: "good" };
      const before = text(data.previous_node);
      if (before && before !== node) delete held[before];
      const from = texts(data.sources).find((name) => held[name] && name !== node);
      if (from) made = { from, to: node };
    }
    for (const name of [...Object.keys(held), ...off]) seen.add(name);
    moments.push({ event, held, off: [...off], made });
  }
  return { computers: [...seen].sort((a, b) => a.localeCompare(b, "en", { numeric: true })), moments };
}
