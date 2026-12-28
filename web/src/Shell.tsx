import { Menu } from "@base-ui/react/menu";
import {
  ArchiveIcon,
  ArrowsClockwiseIcon,
  ChartBarHorizontalIcon,
  DesktopIcon,
  FlameIcon,
  HandHeartIcon,
  HardDrivesIcon,
  MagnifyingGlassIcon,
  MoonIcon,
  PlusIcon,
  ScrollIcon,
  SignOutIcon,
  SunIcon,
  UserCircleIcon,
  UsersIcon,
} from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { type ErrorComponentProps, Link, Outlet, useNavigate } from "@tanstack/react-router";
import { useCallback, useEffect, useLayoutEffect, useState } from "react";

import { post, remove, type Round } from "./api";
import { many } from "./lib/format";
import { about, me, nodes, queries, refresh, useLive, useMe } from "./live";
import { Upload } from "./pages/Upload";
import { Failure, Heading } from "./ui/kit";
import { type Command, Palette, SHORTCUT, useShortcut } from "./ui/Palette";
import { complain, tell } from "./ui/toast";
import { StillHere } from "./ui/StillHere";
import { Tray } from "./ui/Tray";
import { ask, belongTo, useAsking } from "./uploads";

const PAGES = [
  { to: "/", label: "Files", Icon: ArchiveIcon },
  { to: "/pass-on", label: "Pass on", Icon: HandHeartIcon },
  { to: "/nodes", label: "Computers", Icon: HardDrivesIcon },
  { to: "/map", label: "What if", Icon: FlameIcon },
  { to: "/ledger", label: "History", Icon: ScrollIcon },
  { to: "/measurements", label: "Numbers", Icon: ChartBarHorizontalIcon },
] as const;

export function Shell() {
  useLive();
  const person = useMe();
  const vault = useQuery(about).data;
  const asking = useAsking();
  // Before anything is painted, because the names of files can say a lot.
  useLayoutEffect(() => belongTo(person.id), [person.id]);
  const [finding, setFinding] = useState(false);
  useShortcut(useCallback(() => setFinding(true), []));
  return (
    <div className="shell">
      <a className="skip button primary" href="#main">
        Skip to content
      </a>
      <header className="rail night">
        <Link to="/welcome" className="plate" title="What this is">
          <strong>Digital Afterlife</strong>
          <span>{vault ? (vault.demo ? "Demonstration" : vault.name) : "\u00a0"}</span>
        </Link>
        <button type="button" className="find" onClick={() => setFinding(true)}>
          <MagnifyingGlassIcon size={18} aria-hidden />
          <span>Find</span>
          <kbd aria-hidden>{SHORTCUT}</kbd>
        </button>
        <nav aria-label="Main">
          {PAGES.map(({ to, label, Icon }) => (
            <Link key={to} to={to} activeOptions={{ exact: to === "/", includeSearch: false }}>
              <Icon size={20} aria-hidden />
              {label}
            </Link>
          ))}
          {person.role === "admin" && (
            <Link to="/people">
              <UsersIcon size={20} aria-hidden />
              People
            </Link>
          )}
        </nav>
        <NodeSummary />
        <Account name={person.name} role={person.role} />
      </header>
      <main id="main" tabIndex={-1}>
        {person.role !== "reader" && <StillHere />}
        <Outlet />
      </main>
      <Tray />
      <Finder open={finding} onOpenChange={setFinding} />
      {person.role !== "reader" && (
        <>
          <DropAnywhere />
          <Upload open={asking.open} onOpenChange={(open) => ask(open)} dropped={asking.files} />
        </>
      )}
    </div>
  );
}

function Finder({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const person = useMe();
  const navigate = useNavigate();
  const signOut = useSignOut();
  const pages: Command[] = PAGES.map(({ to, label, Icon }) => ({ id: to, label, Icon, run: () => void navigate({ to }) }));
  const actions: Command[] = [];
  if (person.role !== "reader") {
    actions.push({ id: "add", label: "Add files", Icon: PlusIcon, run: () => ask(true) });
  }
  if (person.role === "admin") {
    pages.push({ id: "/people", label: "People", Icon: UsersIcon, run: () => void navigate({ to: "/people" }) });
    actions.push({ id: "check", label: "Check every copy now", Icon: ArrowsClockwiseIcon, run: () => void checkAll() });
  }
  for (const [theme, label, Icon] of THEMES) {
    actions.push({ id: theme, label: `Colours: ${label.toLowerCase()}`, Icon, run: () => applyTheme(theme) });
  }
  pages.push({ id: "/account", label: "Your account", Icon: UserCircleIcon, run: () => void navigate({ to: "/account" }) });
  actions.push({ id: "out", label: "Sign out", Icon: SignOutIcon, run: () => void signOut() });
  const groups = [
    { label: "Pages", items: pages },
    { label: "Actions", items: actions },
  ];
  return <Palette open={open} onOpenChange={onOpenChange} groups={groups} />;
}

async function checkAll(): Promise<void> {
  tell("Checking every copy", "This reads all of them back, and can take a while.");
  try {
    const { checked, damaged, repaired } = await post<Round>("/nodes/check");
    refresh("monitor");
    tell(
      "Check finished",
      damaged
        ? `Read back ${many(checked, "copy", "copies")}, found ${damaged} damaged and repaired ${repaired}.`
        : `Read back ${many(checked, "copy", "copies")}. No damage was found.`,
    );
  } catch (error) {
    complain(error);
  }
}

/** Files can be dropped on any page. The dialog that opens says what will happen to them. */
function DropAnywhere() {
  const [over, setOver] = useState(false);
  useEffect(() => {
    const carries = (event: DragEvent) => event.dataTransfer?.types.includes("Files") ?? false;
    // A dialog has a place of its own to drop things.
    const busy = () => document.querySelector("[role=dialog], [role=alertdialog]") !== null;
    const move = (event: DragEvent) => {
      if (!carries(event)) return;
      event.preventDefault();
      setOver(!busy());
    };
    const leave = (event: DragEvent) => {
      if (event.relatedTarget === null) setOver(false);
    };
    const drop = (event: DragEvent) => {
      setOver(false);
      if (!carries(event)) return;
      // Without this the browser would open the file in place of the page.
      event.preventDefault();
      const files = [...(event.dataTransfer?.files ?? [])];
      if (!busy() && files.length) ask(true, files);
    };
    addEventListener("dragover", move);
    addEventListener("dragleave", leave);
    addEventListener("drop", drop);
    return () => {
      removeEventListener("dragover", move);
      removeEventListener("dragleave", leave);
      removeEventListener("drop", drop);
    };
  }, []);
  return over ? (
    <div className="drop-anywhere" aria-hidden>
      <strong>Drop to add</strong>
    </div>
  ) : null;
}

function NodeSummary() {
  const { data } = useQuery(nodes);
  if (!data) return null;
  const up = data.filter((node) => node.up).length;
  return (
    <Link to="/nodes" className="node-summary">
      <span className="marks" aria-hidden>
        {data.map((node) => (
          <i key={node.name} className={node.up ? "" : "gone"} />
        ))}
      </span>
      <span>{up === data.length ? `All ${data.length} computers work` : `${up} of ${data.length} computers work`}</span>
    </Link>
  );
}

type Theme = "light" | "dark" | "system";

function readTheme(): Theme {
  const chosen = document.documentElement.dataset.theme;
  return chosen === "light" || chosen === "dark" ? chosen : "system";
}

const THEMES = [
  ["light", "Light", SunIcon],
  ["dark", "Dark", MoonIcon],
  ["system", "Same as this device", DesktopIcon],
] as const;

function applyTheme(theme: Theme): void {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  try {
    if (theme === "system") localStorage.removeItem("afterlife.theme");
    else localStorage.setItem("afterlife.theme", theme);
  } catch {
    // Storage is blocked. The choice lasts until the page is reloaded.
  }
}

function useSignOut(): () => Promise<void> {
  const navigate = useNavigate();
  return async () => {
    try {
      await remove("/session");
    } catch (error) {
      complain(error);
      return;
    }
    belongTo(null);
    queries.clear();
    queries.setQueryData(me.queryKey, null);
    await navigate({ to: "/sign-in" });
  };
}

const ROLES: Record<string, string> = { admin: "Admin", archivist: "Can add files", reader: "Can look only" };

function Account({ name, role }: { name: string; role: string }) {
  const [theme, setTheme] = useState(readTheme);
  const signOut = useSignOut();
  const navigate = useNavigate();
  return (
    // The colours may have been changed elsewhere since.
    <Menu.Root onOpenChange={() => setTheme(readTheme())}>
      <Menu.Trigger className="account">
        <UserCircleIcon size={24} aria-hidden />
        <span>
          <strong>{name}</strong>
          <span>{ROLES[role] ?? role}</span>
        </span>
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner sideOffset={6} align="start">
          <Menu.Popup className="popup">
            <Menu.RadioGroup
              value={theme}
              onValueChange={(value: Theme) => {
                applyTheme(value);
                setTheme(value);
              }}
            >
              {THEMES.map(([value, label, Icon]) => (
                <Menu.RadioItem key={value} value={value} className="item" closeOnClick={false}>
                  <Icon size={18} weight={theme === value ? "fill" : "regular"} aria-hidden />
                  {label}
                  <Menu.RadioItemIndicator className="chosen">Chosen</Menu.RadioItemIndicator>
                </Menu.RadioItem>
              ))}
            </Menu.RadioGroup>
            <Menu.Separator render={<hr />} />
            <Menu.Item className="item" onClick={() => void navigate({ to: "/account" })}>
              <UserCircleIcon size={18} aria-hidden />
              Your account
            </Menu.Item>
            <Menu.Item className="item" onClick={() => void signOut()}>
              <SignOutIcon size={18} aria-hidden />
              Sign out
            </Menu.Item>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

export function Lost() {
  return (
    <main className="page empty">
      <Heading title="There is no such page" />
      <Link to="/">Go to the files</Link>
    </main>
  );
}

export function Crash({ error, reset }: ErrorComponentProps) {
  return (
    <main className="page">
      <Heading title="Something went wrong" />
      <Failure error={error instanceof Error ? error : new Error(String(error))} retry={reset} />
    </main>
  );
}
