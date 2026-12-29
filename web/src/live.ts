/** Server state: what to fetch, how to keep it fresh, and what each change makes stale. */

import { QueryClient, queryOptions, useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import type {
  AccountRequest,
  Asked,
  Asset,
  Comparison,
  LedgerEvent,
  Listed,
  Me,
  Measurements,
  NodeInfo,
  Overview,
  Person,
  Placement,
  Plan,
  Rebuild,
  Recovery,
  SealedEvent,
  Trust,
  VaultInfo,
} from "./api";
import { ApiError, get } from "./api";
import { fromText } from "./lib/events";
import { type Filters, toQuery } from "./lib/search";

export const queries = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: (failures, error) => failures < 2 && !(error instanceof ApiError && error.status > 0 && error.status < 500),
    },
  },
});

export const about = queryOptions({
  queryKey: ["about"],
  queryFn: () => get<{ name: string; version: string; demo: boolean; demo_read_only: boolean; account_requests: boolean; notice: string; groq: boolean }>("/about"),
  staleTime: Number.POSITIVE_INFINITY,
});

/** Null means nobody is signed in, which is an answer and not a failure. */
export const me = queryOptions({
  queryKey: ["me"],
  queryFn: () =>
    get<Me>("/me").catch((error: unknown) => {
      if (error instanceof ApiError && error.status === 401) return null;
      throw error;
    }),
  staleTime: Number.POSITIVE_INFINITY,
});

export const overview = queryOptions({ queryKey: ["overview"], queryFn: () => get<Overview>("/overview") });
export const nodes = queryOptions({ queryKey: ["nodes"], queryFn: () => get<NodeInfo[]>("/nodes") });
/** Empty if there is only one. A vault that froze says nothing, so this has to be asked for again and again. */
export const vaults = queryOptions({
  queryKey: ["vaults"],
  queryFn: () => get<VaultInfo[]>("/vaults"),
  refetchInterval: ({ state }) => (state.data?.length ? 10_000 : false),
});
export const placement = queryOptions({ queryKey: ["placement"], queryFn: () => get<Placement>("/placement") });
export const recovery = queryOptions({ queryKey: ["recovery"], queryFn: () => get<Recovery>("/recovery") });
export const people = queryOptions({ queryKey: ["people"], queryFn: () => get<Person[]>("/people") });
/** The address someone signs in with, or null if they only use their key. */
export const myLogin = queryOptions({
  queryKey: ["login"],
  queryFn: () => get<{ email: string | null; changed_at: string | null }>("/me/login"),
});
/** How much of their room someone has used, in bytes. A room of 0 has no limit. */
export const myRoom = queryOptions({ queryKey: ["assets", "room"], queryFn: () => get<{ used: number; room: number }>("/me/room") });
export const requests = queryOptions({ queryKey: ["requests"], queryFn: () => get<AccountRequest[]>("/requests") });
export const plan = queryOptions({ queryKey: ["plan"], queryFn: () => get<Plan | null>("/plan") });
export const asked = queryOptions({ queryKey: ["asked"], queryFn: () => get<Asked[]>("/trusted-by") });
export const LISTED = 100;
/** What this person could leave to someone, as far as a list can show it. */
export const mine = queryOptions({
  queryKey: ["assets", "mine"],
  queryFn: async () => (await get<{ items: Listed[] }>(`/assets?mine=true&limit=${LISTED}`)).items,
});
export const trust = queryOptions({ queryKey: ["ledger", "trust"], queryFn: () => get<Trust>("/ledger/checkpoint") });
export const measurements = queryOptions({
  queryKey: ["measurements"],
  queryFn: () => get<Measurements | null>("/measurements"),
});

export const PAGE = 50;

export const assets = (filters: Filters, withdrawn: boolean, page: number) =>
  queryOptions({
    queryKey: ["assets", toQuery(filters), withdrawn, page],
    queryFn: () => {
      const paging = { withdrawn: String(withdrawn), limit: `${PAGE}`, offset: `${page * PAGE}` };
      const search = new URLSearchParams({ ...toQuery(filters), ...paging });
      return get<{ total: number; items: Listed[] }>(`/assets?${search}`);
    },
    placeholderData: (previous) => previous,
  });

/** Everyone whose files this person can see. */
export const owners = queryOptions({ queryKey: ["assets", "owners"], queryFn: () => get<string[]>("/owners") });

export const asset = (id: string) =>
  queryOptions({ queryKey: ["asset", id], queryFn: () => get<Asset>(`/assets/${id}`) });

export const history = (id: string) =>
  queryOptions({ queryKey: ["history", id], queryFn: async () => (await get<LedgerEvent[]>(`/assets/${id}/history`)).map(fromText) });

export const rebuilds = (id: string, version: number) =>
  queryOptions({
    queryKey: ["rebuilds", id, version],
    queryFn: () => get<Rebuild[]>(`/assets/${id}/versions/${version}/rebuilds`),
  });

/** Versions never change, so neither does the difference between two of them. */
export const comparison = (id: string, older: number, newer: number) =>
  queryOptions({
    queryKey: ["comparison", id, older, newer],
    queryFn: () => get<Comparison>(`/assets/${id}/compare?old=${older}&new=${newer}`),
    staleTime: Number.POSITIVE_INFINITY,
  });

export const ledger = (before: number | null) =>
  queryOptions({
    queryKey: ["ledger", "page", before],
    queryFn: async () => {
      const from = before === null ? "" : `&before=${before}`;
      const page = await get<{ size: number; entries: (LedgerEvent | SealedEvent)[] }>(`/ledger?limit=${PAGE}${from}`);
      return { ...page, entries: page.entries.map(fromText) };
    },
    placeholderData: (previous) => previous,
  });

export function useMe(): Me {
  const { data } = useQuery(me);
  if (!data) throw new Error("This page needs a signed-in person.");
  return data;
}

const ABOUT_ASSETS = ["assets", "asset", "history", "overview", "ledger", "placement"];
const STALE: Record<string, string[]> = {
  hello: [...ABOUT_ASSETS, "nodes", "rebuilds", "recovery", "people", "requests", "vaults", "plan", "asked"],
  plans: ["plan", "asked", "people", "ledger"],
  people: ["people", "login"],
  requests: ["requests"],
  rebuilds: ["rebuilds", "history", "ledger"],
  assets: ABOUT_ASSETS,
  nodes: ["nodes", "overview", "assets", "asset", "ledger", "placement"],
  monitor: [...ABOUT_ASSETS, "nodes"],
  recovery: ["recovery", "ledger"],
  vaults: ["vaults"],
};

export function refresh(...topics: string[]): void {
  for (const topic of topics) {
    for (const key of STALE[topic] ?? []) void queries.invalidateQueries({ queryKey: [key] });
  }
}

/** Someone can sign out, or in as another person, in a second tab. This one must not go on under the old name. */
async function samePerson(): Promise<void> {
  const before = queries.getQueryData(me.queryKey);
  const now = await get<Me>("/me").catch((error: unknown) =>
    error instanceof ApiError && error.status === 401 ? null : undefined,
  );
  if (before && now !== undefined && now?.id !== before.id) location.reload();
}

/**
 * For whoever comes in from a page outside. Nothing is followed out there, so they may have signed out since, or
 * someone else in. What was loaded for another person goes.
 */
export async function whoComesIn(): Promise<Me | null> {
  const before = queries.getQueryData(me.queryKey);
  const now = await queries.fetchQuery({ ...me, staleTime: 0 });
  if (before && now?.id !== before.id) {
    queries.removeQueries({ predicate: ({ queryKey: [kind] }) => kind !== "me" && kind !== "about" });
  }
  return now;
}

/** Follow the vault's announcements while signed in. The browser reconnects by itself, unless it is turned away. */
export function useLive(): void {
  useEffect(() => {
    const stream = new EventSource("/api/stream");
    stream.onmessage = (event: MessageEvent<string>) => {
      if (event.data === "hello") void samePerson();
      refresh(event.data);
    };
    stream.onerror = () => {
      if (stream.readyState === EventSource.CLOSED) void samePerson();
    };
    const look = () => void samePerson();
    window.addEventListener("focus", look);
    return () => {
      stream.close();
      window.removeEventListener("focus", look);
    };
  }, []);
}
