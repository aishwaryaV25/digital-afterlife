/** One plain sentence for each kind of ledger entry. */

import type { LedgerEvent, SealedEvent } from "../api";
import { list } from "./format";
import { leafHash } from "./proof";

export type Tone = "good" | "warn" | "bad" | "off";

/**
 * Take what is shown about an entry from the text that was hashed, so that what can be proved is what is read. Only the
 * name of the person comes from the vault's own records.
 */
export function fromText<T extends LedgerEvent | SealedEvent>(event: T): T {
  if (event.entry === null) return event;
  const { seq, at, type, asset, data } = JSON.parse(event.entry) as LedgerEvent;
  return { ...event, seq, at, type, asset, data, leaf: leafHash(event.entry) };
}

export function describe(event: LedgerEvent): { text: string; tone: Tone } {
  const data = event.data as Record<string, string & number & string[]>;
  const say = (text: string, tone: Tone = "off") => ({ text, tone });
  switch (event.type) {
    case "asset.created":
      return say("Asset created");
    case "version.added":
      return say(`Version ${data.version} preserved on ${list(data.nodes!)}`, "good");
    case "asset.withdrawn":
      return say("Asset withdrawn and its content deleted", "bad");
    case "access.granted":
      return say("Access given to someone");
    case "access.removed":
      return say("Access taken away from someone");
    case "capsule.exported":
      return say("Capsule exported");
    case "drill.run":
      return say(
        {
          corrupt: `Drill: one bit changed in the copy on ${data.node}`,
          delete: `Drill: the copy on ${data.node} deleted`,
          offline: `Drill: ${data.node} taken offline`,
          online: `Drill over: ${data.node} back online`,
        }[String(data.action)] ?? "Drill",
      );
    case "fragment.damaged":
      return say(
        data.found === "corrupt" ? `The copy on ${data.node} no longer matches` : `The copy on ${data.node} is missing`,
        "warn",
      );
    case "fragment.repaired":
      return say(
        data.sources?.[0] === "upload"
          ? `The copy on ${data.node} was restored when the same file was uploaded again`
          : `The copy on ${data.node} was restored from ${list(data.sources!)}`,
        "good",
      );
    case "fragment.moved":
      return say(`The copy on ${data.previous_node} was rebuilt on ${data.node}`, "good");
    case "manifest.repaired":
      return say(`The manifest on ${data.node} had changed and was replaced`, "good");
    case "rebuild.finished":
      return say(
        data.outcome === "reconstructed"
          ? `Version ${data.version} was rebuilt, and printed what it should`
          : `A rebuild of version ${data.version} ended without proof that it works`,
        data.outcome === "reconstructed" ? "good" : "warn",
      );
    case "witnesses.changed":
      return say(`${(event.data.nodes as string[]).length} nodes keep this history, and ${data.quorum} must sign each state`);
    case "node.joined":
      return say(`${data.node} joined in ${data.zone}`, "good");
    case "node.lost":
      return say(`${data.node} stopped answering`, "warn");
    case "node.returned":
      return say(`${data.node} is answering again`, "good");
    case "person.added":
      return say(`Someone joined as ${data.role}`);
    case "person.key_replaced":
      return say("Someone's access key was replaced");
    case "person.suspended":
      return say("Someone's account was suspended");
    case "person.restored":
      return say("Someone's account was restored");
    case "recovery.key_made":
      return say("A new recovery key was made");
    case "recovery.key_confirmed":
      return say("The newest recovery key came into use. Any before it stopped being useful");
    case "recovery.finished":
      return say(`${data.people} people got their accounts and files back`, "good");
    case "catalogue.resurrected":
      return say("Catalogue rebuilt from the storage nodes", "good");
    default:
      return say(event.type);
  }
}
