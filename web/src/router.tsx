import { createRootRoute, createRoute, createRouter, lazyRouteComponent, redirect } from "@tanstack/react-router";

import { type Filters, filtersFrom } from "./lib/search";
import { me, queries, whoComesIn } from "./live";
import { SignIn } from "./pages/SignIn";
import { VaultPage } from "./pages/Vault";
import { Crash, Lost, Shell } from "./Shell";

const root = createRootRoute({ notFoundComponent: Lost, errorComponent: Crash });

const signIn = createRoute({
  getParentRoute: () => root,
  path: "/sign-in",
  validateSearch: (search: Record<string, unknown>): { next?: string } =>
    // Only a path on this site. "//elsewhere" would leave it.
    typeof search.next === "string" && /^\/(?![/\\])/.test(search.next) ? { next: search.next } : {},
  beforeLoad: async () => {
    if (await queries.ensureQueryData(me)) throw redirect({ to: "/" });
  },
  component: SignIn,
});

const welcome = createRoute({
  getParentRoute: () => root,
  path: "/welcome",
  component: lazyRouteComponent(() => import("./pages/Home"), "HomePage"),
});

const tryIt = createRoute({
  getParentRoute: () => root,
  path: "/try",
  component: lazyRouteComponent(() => import("./pages/Try"), "TryPage"),
});

const keep = createRoute({
  getParentRoute: () => root,
  path: "/keep",
  validateSearch: (search: Record<string, unknown>): { lang?: string } =>
    typeof search.lang === "string" ? { lang: search.lang } : {},
  component: lazyRouteComponent(() => import("./pages/Keep"), "KeepPage"),
});

const seal = createRoute({
  getParentRoute: () => root,
  path: "/seal",
  component: lazyRouteComponent(() => import("./pages/Seal"), "SealPage"),
});

const check = createRoute({
  getParentRoute: () => root,
  path: "/check",
  component: lazyRouteComponent(() => import("./pages/Check"), "CheckPage"),
});

const memory = createRoute({
  getParentRoute: () => root,
  path: "/memory",
  component: lazyRouteComponent(() => import("./pages/Memory"), "MemoryPage"),
});

const year = createRoute({
  getParentRoute: () => root,
  path: "/year",
  component: lazyRouteComponent(() => import("./pages/Year"), "YearPage"),
});

const plan = createRoute({
  getParentRoute: () => root,
  path: "/plan",
  component: lazyRouteComponent(() => import("./pages/Plan"), "PlanPage"),
});

const join = createRoute({
  getParentRoute: () => root,
  path: "/join",
  component: lazyRouteComponent(() => import("./pages/Join"), "JoinPage"),
});

const roles = createRoute({
  getParentRoute: () => root,
  path: "/roles",
  component: lazyRouteComponent(() => import("./pages/Roles"), "RolesPage"),
});

const newPassword = createRoute({
  getParentRoute: () => root,
  path: "/new-password",
  component: lazyRouteComponent(() => import("./pages/NewPassword"), "NewPasswordPage"),
});

const shell = createRoute({
  getParentRoute: () => root,
  id: "shell",
  beforeLoad: async ({ location, cause }) => {
    if (!(await (cause === "enter" ? whoComesIn() : queries.ensureQueryData(me)))) {
      // Someone who came to the site itself is shown what it is. A link to a page inside goes on there afterwards.
      if (location.href === "/") throw redirect({ to: "/welcome" });
      throw redirect({ to: "/sign-in", search: { next: location.href } });
    }
  },
  component: Shell,
  errorComponent: Crash,
});

const vault = createRoute({
  getParentRoute: () => shell,
  path: "/",
  validateSearch: (search: Record<string, unknown>): Filters & { withdrawn?: true; page?: number } => ({
    ...filtersFrom(search),
    ...(search.withdrawn === true ? { withdrawn: true as const } : {}),
    ...(Number.isInteger(search.page) && Number(search.page) > 0 ? { page: Number(search.page) } : {}),
  }),
  component: VaultPage,
});

const asset = createRoute({
  getParentRoute: () => shell,
  path: "/asset/$id",
  validateSearch: (search: Record<string, unknown>): { version?: number; tab?: string } => ({
    ...(Number.isInteger(search.version) ? { version: Number(search.version) } : {}),
    ...(typeof search.tab === "string" ? { tab: search.tab } : {}),
  }),
  component: lazyRouteComponent(() => import("./pages/Asset"), "AssetPage"),
});

const nodes = createRoute({
  getParentRoute: () => shell,
  path: "/nodes",
  component: lazyRouteComponent(() => import("./pages/Nodes"), "NodesPage"),
});

const map = createRoute({
  getParentRoute: () => shell,
  path: "/map",
  component: lazyRouteComponent(() => import("./pages/Map"), "MapPage"),
});

const ledger = createRoute({
  getParentRoute: () => shell,
  path: "/ledger",
  component: lazyRouteComponent(() => import("./pages/Ledger"), "LedgerPage"),
});

const measurements = createRoute({
  getParentRoute: () => shell,
  path: "/measurements",
  component: lazyRouteComponent(() => import("./pages/Measurements"), "MeasurementsPage"),
});

const passOn = createRoute({
  getParentRoute: () => shell,
  path: "/pass-on",
  // A file that somebody wants to leave to someone, from its own page.
  validateSearch: (search: Record<string, unknown>): { file?: string } =>
    typeof search.file === "string" ? { file: search.file } : {},
  component: lazyRouteComponent(() => import("./pages/PassOn"), "PassOnPage"),
});

const people = createRoute({
  getParentRoute: () => shell,
  path: "/people",
  component: lazyRouteComponent(() => import("./pages/People"), "PeoplePage"),
});

const account = createRoute({
  getParentRoute: () => shell,
  path: "/account",
  component: lazyRouteComponent(() => import("./pages/Account"), "AccountPage"),
});

export const router = createRouter({
  routeTree: root.addChildren([
    signIn,
    welcome,
    tryIt,
    keep,
    seal,
    join,
    check,
    memory,
    plan,
    year,
    roles,
    newPassword,
    shell.addChildren([vault, asset, map, nodes, ledger, measurements, passOn, people, account]),
  ]),
  defaultPreload: "intent",
  scrollRestoration: true,
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
