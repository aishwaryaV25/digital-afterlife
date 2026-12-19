/**
 * Files on their way into the vault. They live outside any page, so that moving around does not stop them.
 */

import { useSyncExternalStore } from "react";

import { get, type Listed, newAttempt, type Received, upload } from "./api";
import { fingerprint } from "./lib/proof";
import { refresh } from "./live";

/** Two at a time keep the line busy without starving each other. */
const AT_ONCE = 2;

export type Stage = "waiting" | "fingerprint" | "send" | "store" | "done" | "known" | "failed";

export interface Job {
  id: number;
  attempt: string;
  file: File;
  fields: Record<string, string>;
  stage: Stage;
  share: number;
  /** Why it failed. */
  problem?: string;
  /** Where the file is now, or where it was already. */
  asset?: { id: string; title: string };
  recorded?: boolean;
  /** The person has seen that it is here already, and wants it a second time. */
  again: boolean;
}

let jobs: Job[] = [];
let next = 1;
/** Whose files these are. */
let owner: string | null = null;
/** Whether the upload dialog is open, and what was dropped to open it. */
let asking: { open: boolean; files: File[] } = { open: false, files: [] };
const watchers = new Set<() => void>();
const stops = new Map<number, AbortController>();

function set(change: Job[]): void {
  jobs = change;
  for (const watcher of watchers) watcher();
}

const update = (id: number, change: Partial<Job>) =>
  set(jobs.map((job) => (job.id === id ? { ...job, ...change } : job)));

export const active = (job: Job): boolean => !["done", "known", "failed"].includes(job.stage);

export function useUploads(): Job[] {
  return useSyncExternalStore(
    (watcher) => {
      watchers.add(watcher);
      return () => void watchers.delete(watcher);
    },
    () => jobs,
  );
}

/** Forget everything once somebody else uses this tab. They must neither see these files nor send them as theirs. */
export function belongTo(person: string | null): void {
  if (person === owner) return;
  owner = person;
  for (const stop of stops.values()) stop.abort();
  asking = { open: false, files: [] };
  set([]);
}

/** An asset this person can see that already holds exactly these bytes. */
export async function holding(sha256: string, person: string): Promise<{ id: string; title: string } | null> {
  const { items } = await get<{ items: Listed[] }>(`/assets?sha256=${sha256}&limit=1`, person);
  return items[0] ? { id: items[0].id, title: items[0].title } : null;
}

export function enqueue(files: File[], fields: Record<string, string>): void {
  set([
    ...jobs,
    ...files.map(
      (file): Job => ({ id: next++, attempt: newAttempt(), file, fields, stage: "waiting", share: 0, again: false }),
    ),
  ]);
  advance();
}

export function retry(id: number, again = false): void {
  // To have it a second time is something new. To try again is not.
  update(id, { stage: "waiting", share: 0, again, ...(again && { attempt: newAttempt() }) });
  advance();
}

export function dismiss(id: number): void {
  stops.get(id)?.abort();
  set(jobs.filter((job) => job.id !== id));
}

export const dismissFinished = () => set(jobs.filter((job) => active(job) || job.stage === "failed"));

function advance(): void {
  while (stops.size < AT_ONCE) {
    const job = jobs.find((item) => item.stage === "waiting" && !stops.has(item.id));
    if (!job) return;
    const stop = new AbortController();
    stops.set(job.id, stop);
    void send(job, stop.signal)
      .catch((error: unknown) => {
        if (!stop.signal.aborted) update(job.id, { stage: "failed", problem: error instanceof Error ? error.message : String(error) });
      })
      .finally(() => {
        stops.delete(job.id);
        advance();
      });
  }
}

async function send({ id, attempt, file, fields, again }: Job, signal: AbortSignal): Promise<void> {
  const person = owner;
  if (person === null) return;
  update(id, { stage: "fingerprint" });
  const sha256 = await fingerprint(file, (share) => update(id, { share }));
  if (signal.aborted) return;
  if (!again) {
    // Also what makes trying again safe. The first attempt may have arrived although its answer did not.
    const asset = await holding(sha256, person);
    if (asset) return update(id, { stage: "known", asset });
  }
  if (signal.aborted) return;
  const form = new FormData();
  for (const [name, value] of Object.entries({ ...fields, sha256 })) form.set(name, value);
  form.set("file", file);
  update(id, { stage: "send", share: 0 });
  const received: Received = await upload("/assets", form, {
    person,
    attempt,
    onProgress: (share) => update(id, share < 1 ? { share } : { stage: "store", share: 1 }),
    signal,
  });
  update(id, { stage: "done", asset: { id: received.id, title: file.name }, recorded: received.recorded });
  refresh("assets");
}

// Leaving now would lose what has not arrived yet.
addEventListener("beforeunload", (event) => {
  if (jobs.some(active)) event.preventDefault();
});

export function ask(open: boolean, files: File[] = []): void {
  asking = { open, files };
  for (const watcher of watchers) watcher();
}

export function useAsking(): typeof asking {
  return useSyncExternalStore(
    (watcher) => {
      watchers.add(watcher);
      return () => void watchers.delete(watcher);
    },
    () => asking,
  );
}
