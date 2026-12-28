/** One plain sentence for each kind of ledger entry. */

import type { LedgerEvent, SealedEvent } from "../api";
import { computer, computers, date, sentence } from "./format";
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
  const node = computer(String(data.node));
  const say = (text: string, tone: Tone = "off") => ({ text, tone });
  switch (event.type) {
    case "asset.created":
      return say("File added");
    case "version.added":
      return say(`Version ${data.version} stored on ${computers(data.nodes!)}`, "good");
    case "asset.withdrawn":
      return say("File deleted from every computer", "bad");
    case "access.granted":
      return data.gift ? say("Access passed on to someone, as its owner had planned", "good") : say("Access given to someone");
    case "access.removed":
      return say("Access taken away from someone");
    case "capsule.exported":
      return say("File exported with its history");
    case "handover.planned":
      return say("Someone chose who gets their files one day");
    case "handover.removed":
      return say("Someone decided not to pass their files on");
    case "handover.confirmed":
      return say("Someone trusted said that a person is gone", "warn");
    case "handover.taken_back":
      return say("Someone took back that a person is gone");
    case "handover.started":
      return say(`Someone's files go to their people on ${date(String(data.opens_at))}, unless they sign in`, "warn");
    case "handover.stopped":
      return say("Someone is still here, so their files are not passed on", "good");
    case "handover.done":
      return say("Someone's files were passed on, as they had planned");
    case "drill.run":
      if (data.action === "days") return say(`Test: ${data.days} days passed for one person's plan`);
      return say(
        {
          corrupt: `Test: one bit changed in the copy on ${node}`,
          delete: `Test: the copy on ${node} deleted`,
          offline: `Test: ${node} taken offline`,
          online: `Test over: ${node} back online`,
        }[String(data.action)] ?? "Test",
      );
    case "fragment.damaged":
      return say(
        data.found === "corrupt" ? `The copy on ${node} no longer matches` : `The copy on ${node} is missing`,
        "warn",
      );
    case "fragment.repaired":
      return say(
        data.sources?.[0] === "upload"
          ? `The copy on ${node} was restored when the same file was uploaded again`
          : `The copy on ${node} was restored from ${computers(data.sources!)}`,
        "good",
      );
    case "fragment.moved":
      return say(`The copy on ${computer(String(data.previous_node))} was rebuilt on ${node}`, "good");
    case "manifest.repaired":
      return say(`The record on ${node} had changed and was replaced`, "good");
    case "rebuild.finished":
      return say(
        data.outcome === "reconstructed"
          ? `Version ${data.version} was rebuilt, and printed what it should`
          : `A rebuild of version ${data.version} ended without proof that it works`,
        data.outcome === "reconstructed" ? "good" : "warn",
      );
    case "witnesses.changed":
      return say(`${(event.data.nodes as string[]).length} computers keep this history, and ${data.quorum} must sign each state`);
    case "node.joined":
      return say(`${sentence(node)} joined in ${data.zone}`, "good");
    case "node.lost":
      return say(`${sentence(node)} stopped answering`, "warn");
    case "node.returned":
      return say(`${sentence(node)} is answering again`, "good");
    case "person.added":
      return say(`Someone joined as ${data.role}`);
    case "person.key_replaced":
      return say("Someone's access key was replaced");
    case "person.password_set":
      return say("Someone chose a new password");
    case "person.password_removed":
      return say("Someone deleted their password");
    case "person.link_made":
      return say("An admin made a link for someone to choose a password");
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
      return say("Catalogue rebuilt from the computers", "good");
    default:
      return say(event.type);
  }
}
