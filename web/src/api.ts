/** Everything the console knows about the HTTP API. */

import type { Placed } from "./lib/placement";

export type Role = "admin" | "archivist" | "reader";
export type State = "safe" | "weakened" | "unreadable" | "withdrawn";
export type Outcome = "intact" | "corrupt" | "missing" | "unreachable";

export interface Policy {
  label: string;
  k: number;
  n: number;
  tolerates: number;
}

export interface Me {
  id: string;
  name: string;
  role: Role;
  faults: boolean;
  max_upload: number;
  /** Whether the vault encrypts new files. */
  encrypted: boolean;
  policies: (Policy & { id: string })[];
}

export interface Health {
  state: State;
  good: number;
  k: number;
  n: number;
}

export interface Listed {
  id: string;
  title: string;
  owner: string;
  created_at: string;
  withdrawn_at: string | null;
  policy: Policy;
  versions: number;
  latest: {
    number: number;
    filename: string;
    size: number;
    sha256: string;
    format: string;
    risk: string | null;
    created_at: string;
  };
  health: Health;
}

export interface Copy {
  position: number;
  node: string;
  zone: string | null;
  state: "pending" | "intact" | "corrupt" | "missing";
  reachable: boolean;
  sha256: string;
  found_sha256: string | null;
  size: number;
  checked_at: string | null;
}

export interface Risk {
  level: string;
  plan: string;
  source: string;
}

export interface Environment {
  ecosystems: string[];
  runtimes: { name: string; version: string; source: string }[];
  dependencies: {
    ecosystem: string;
    name: string;
    version: string | null;
    pinned: boolean;
    sha256: string[];
    source: string;
  }[];
  build: { command: string; source: string }[];
  containers: { path: string; base_images: string[]; pinned: boolean }[];
  vendored: { path: string; size: number }[];
  rebuild: { command: string[]; expected_stdout_sha256: string } | null;
  findings: { level: "risk" | "note"; code: string; message: string }[];
  truncated: boolean;
}

export interface Version {
  number: number;
  filename: string;
  size: number;
  sha256: string;
  media_type: string;
  note: string;
  created_at: string;
  created_by: string;
  manifest_sha256: string;
  format: {
    puid: string | null;
    name: string;
    version: string | null;
    media_type: string;
    basis: string;
    registry: string;
    risk: Risk | null;
  } | null;
  environment: Environment | null;
  /** Null when this is not software. Without a runner, the reason says why this vault will not rebuild it. */
  rebuild: { runner: "docker" | "venv" | null; reason: string | null } | null;
  source: string;
  checksum_supplied: boolean;
  related: { asset: string; relation: string }[];
  health: Health;
  /** What is kept of it, before it is spread over computers. Null once it is withdrawn. */
  stored: {
    size: number;
    encrypted: boolean;
    /** Only what changed is kept, and `since` says after which version, if that is known here. */
    only_changes: boolean;
    since: number | null;
  } | null;
  copies: Copy[];
}

export interface Asset {
  id: string;
  title: string;
  description: string;
  owner: string;
  created_at: string;
  withdrawn_at: string | null;
  policy: Policy;
  can_manage: boolean;
  shared_with: { id: string; name: string }[];
  deletions_waiting_on: string[];
  versions: Version[];
}

export interface LedgerEvent {
  seq: number;
  leaf: string;
  entry: string;
  at: string;
  type: string;
  actor: string;
  asset: string | null;
  data: Record<string, unknown>;
}

export interface SealedEvent {
  seq: number;
  leaf: string;
  entry: null;
}

export interface Finding {
  position: number;
  node: string;
  outcome: Outcome;
  expected: string;
  actual: string | null;
}

export interface NodeInfo {
  name: string;
  zone: string;
  up: boolean;
  since: string | null;
  last_seen: string | null;
  blobs: number;
  bytes: number;
  disk_free: number;
  disk_total: number;
  witnessed: number;
  complaint: string | null;
  verifier: string | null;
}

/** One of the programs that share this archive. */
export interface VaultInfo {
  name: string;
  started_at: string;
  seen_at: string;
  leads: boolean;
  answering: boolean;
  /** Whether it is the one that gave this answer. */
  here: boolean;
}

export interface Placement {
  total: number;
  missing: number;
  items: Placed[];
}

export interface Recovery {
  /** The public half of the recovery key in use, or null if there is none yet. */
  recipient: string | null;
  /** That of a newer key, until somebody says that they have it. */
  waiting: string | null;
  /** False if a quantum computer could one day open a kit that somebody copied. */
  withstands_quantum: boolean;
  made_at: string | null;
  size: number;
  confirmed_at: string | null;
  /** Those that hold the newest kit. */
  nodes: string[];
  enough: boolean;
}

export interface Round {
  at: string;
  checked: number;
  /** Copies on nodes that did not answer, so that nothing is known about them. */
  unanswered: number;
  damaged: number;
  repaired: number;
  unrecoverable: number;
  deletions_waiting: number;
  duration_ms: number;
}

export interface Overview {
  assets: number;
  versions: number;
  original_bytes: number;
  stored_bytes: number;
  states: { safe: number; weakened: number; unreadable: number };
  /** Versions in the history that a recovery has not found on any node yet. */
  missing: number;
  nodes_up: number;
  nodes: number;
  ledger_size: number;
  witnessed_size: number;
  last_round: Round | null;
  audit_every_seconds: number;
}

export interface Trust {
  checkpoint: string | null;
  quorum: number;
  vault_key: string;
  node_keys: string[];
}

export interface InclusionProof {
  seq: number;
  leaf: string;
  size: number;
  proof: string[];
  checkpoint: string | null;
}

export interface Timing {
  median: number;
  low: number;
  high: number;
  samples: number[];
}

export interface Measurements {
  measured_at: string;
  software: string;
  repeats: number;
  nodes: number;
  took_seconds: number;
  machine: { system: string; processors: number; python: string };
  policies: {
    id: string;
    label: string;
    k: number;
    n: number;
    sizes: Record<
      string,
      {
        size: number;
        overhead: number;
        store_ms: Timing;
        read_ms: Timing;
        repair_missing_ms: Timing;
        repair_corrupt_ms: Timing;
      }
    >;
    survival: { steps: { lost: number; read_ms: number | null }[]; survived: number };
  }[];
}

export interface Person {
  id: string;
  name: string;
  role?: Role;
  /** What they sign in with, if they chose a password. */
  email?: string | null;
  active?: boolean;
  created_at?: string;
  /** After a recovery, for someone whose key was replaced shortly before. */
  locked_out?: boolean;
  /** When their files go to their people, unless they sign in. Only admins get to know. */
  passed_on_at?: string | null;
}

/** What taking something away answers. */
export interface Recorded {
  /** False while too few nodes know of it, so that a recovery right now would undo it. */
  recorded: boolean;
}

/** What someone wants to happen to their files once they are gone. */
export interface Plan {
  /** Tells one version of a plan from another. */
  revision: number;
  silent_days: number;
  grace_days: number;
  needed: number;
  state: "resting" | "started" | "done";
  reason: "silence" | "helpers" | null;
  seen_at: string;
  /** When the silence is long enough, if they do not sign in before. */
  silent_at: string;
  started_at: string | null;
  opens_at: string | null;
  /** When they last came back in time, until they have read that. */
  stopped_at: string | null;
  /** Some files had been passed on already when it was stopped. */
  partly: boolean;
  /** Gifts for files that were not found again since a recovery. They are not among the gifts below. */
  missing: number;
  /** Whether there was any file to pass on, once the wait was over. */
  gave: boolean;
  done_at: string | null;
  helpers: { id: string; name: string; confirmed_at: string | null }[];
  gifts: {
    id: string;
    person: { id: string; name: string };
    /** Null stands for everything. */
    asset: { id: string; title: string } | null;
    /** Null stands for the day they are gone. */
    opens_on: string | null;
    given_at: string | null;
  }[];
}

export interface Wishes {
  /** Of the plan that this replaces, or null if there was none. */
  revision: number | null;
  silent_days: number;
  grace_days: number;
  needed: number;
  helpers: string[];
  gifts: { person: string; asset: string | null; opens_on: string | null }[];
}

/** Someone who trusts this person to say that they are gone. */
export interface Asked {
  owner: { id: string; name: string };
  state: Plan["state"];
  opens_at: string | null;
  needed: number;
  helpers: number;
  said: number;
  mine: boolean;
}

export interface AccountRequest {
  id: string;
  name: string;
  note: string;
  /** What they want to sign in with, if they gave one. Nobody has checked that it is theirs. */
  email: string | null;
  /** What the visitor was shown, to tell two with the same name apart. */
  code: string;
  created_at: string;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const OFFLINE = "The vault did not answer. Check that it is running, then try again.";

function explain(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return new ApiError(status, detail);
  return new ApiError(status, `The vault could not do this (status ${status}).`);
}

async function call<T>(method: string, path: string, body?: unknown, person?: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: {
        ...(body !== undefined && { "content-type": "application/json" }),
        ...(person && { "x-afterlife-user": person }),
      },
      body: body === undefined ? null : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, OFFLINE);
  }
  if (response.status === 204) return undefined as T;
  const answer: unknown = await response.json().catch(() => null);
  if (!response.ok) throw explain(response.status, answer);
  return answer as T;
}

export async function getBytes(path: string): Promise<Uint8Array<ArrayBuffer>> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`);
    if (response.ok) return new Uint8Array(await response.arrayBuffer());
  } catch {
    throw new ApiError(0, OFFLINE);
  }
  throw explain(response.status, await response.json().catch(() => null));
}

/** With a person, the vault refuses if somebody else has signed in next to this tab. */
export const get = <T>(path: string, person?: string) => call<T>("GET", path, undefined, person);
export const post = <T = void>(path: string, body?: unknown, person?: string) => call<T>("POST", path, body, person);
export const put = <T = void>(path: string, body?: unknown, person?: string) => call<T>("PUT", path, body, person);
export const patch = <T = void>(path: string, body: unknown) => call<T>("PATCH", path, body);
export const remove = <T = void>(path: string, person?: string) => call<T>("DELETE", path, undefined, person);

export interface Received {
  id: string;
  version: number;
  sha256: string;
  /** False while too few nodes have the ledger entry to be sure it survives the loss of this vault. */
  recorded: boolean;
}

export interface Recheck {
  entries: number;
  chain_intact: boolean;
  first_problem: number | null;
  witnessed_size: number;
  matches_witnesses: boolean | null;
  nodes: { node: string; size: number | null; verdict: string }[];
}

export interface Rebuild {
  id: string;
  state: "queued" | "running" | "reconstructed" | "partial" | "failed" | "interrupted";
  runner: "docker" | "venv" | null;
  requested_by: string;
  requested_at: string;
  started_at: string | null;
  finished_at: string | null;
  steps: { name: string; ok: boolean; duration_ms: number; detail: string }[];
  output: string | null;
  log: string | null;
  expected_sha256: string | null;
  stdout_sha256: string | null;
  python_version: string | null;
}

export interface Moved {
  name: string;
  old: string | null;
  new: string | null;
}

export interface Comparison {
  old: number;
  new: number;
  identical: boolean;
  file: { name?: [string, string]; size?: [number, number]; sha256?: [string, string] };
  format: [string, string] | null;
  environment: {
    runtimes: Moved[];
    dependencies: Moved[];
    findings: { new: Environment["findings"]; gone: Environment["findings"] };
  } | null;
  files: { added: string[]; removed: string[]; changed: string[]; unchanged: number; not_listed: number } | null;
  text: { lines: { kind: string; text: string }[]; not_shown: number } | null;
}

interface Attempt {
  /** Who began it. The vault refuses it if somebody else has signed in since. */
  person: string;
  /** The same for every try, so that the vault takes a file only once even if its answer gets lost. */
  attempt: string;
  onProgress: (share: number) => void;
  signal?: AbortSignal;
}

export const newAttempt = (): string => crypto.getRandomValues(new Uint32Array(4)).join("-");

/** From a balancer or a vault that is going away. Another one answers soon, and takes a file only once. */
const PASSING = new Set([502, 503, 504]);
const PAUSES = [1000, 3000, 6000];

/** Upload, and try again if the vault stopped in the middle of it. */
export async function upload(path: string, form: FormData, attempt: Attempt): Promise<Received> {
  for (const pause of PAUSES) {
    try {
      return await send(path, form, attempt);
    } catch (error) {
      if (!(error instanceof ApiError && PASSING.has(error.status)) || attempt.signal?.aborted) throw error;
    }
    await new Promise((resolve) => setTimeout(resolve, pause));
    if (attempt.signal?.aborted) throw new ApiError(0, "Cancelled.");
  }
  return send(path, form, attempt);
}

/** One try, with progress, which fetch still cannot report. */
function send(path: string, form: FormData, { person, attempt, onProgress, signal }: Attempt): Promise<Received> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `/api${path}`);
    request.setRequestHeader("x-afterlife-user", person);
    request.setRequestHeader("idempotency-key", attempt);
    request.responseType = "json";
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    request.onload = () => {
      if (request.status === 201) resolve(request.response as Received);
      else reject(explain(request.status, request.response));
    };
    request.onerror = () => reject(new ApiError(0, OFFLINE));
    request.onabort = () => reject(new ApiError(0, "Cancelled."));
    signal?.addEventListener("abort", () => request.abort(), { once: true });
    request.send(form);
  });
}
