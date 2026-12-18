import { Menu } from "@base-ui/react/menu";
import {
  ArchiveIcon,
  ChartBarHorizontalIcon,
  DesktopIcon,
  HardDrivesIcon,
  MoonIcon,
  ScrollIcon,
  SignOutIcon,
  SunIcon,
  UserCircleIcon,
  UsersIcon,
} from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { type ErrorComponentProps, Link, Outlet, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { remove } from "./api";
import { about, me, nodes, queries, useLive, useMe } from "./live";
import { Failure, Heading } from "./ui/kit";
import { complain } from "./ui/toast";

const PAGES = [
  { to: "/", label: "Vault", Icon: ArchiveIcon },
  { to: "/nodes", label: "Nodes", Icon: HardDrivesIcon },
  { to: "/ledger", label: "Ledger", Icon: ScrollIcon },
  { to: "/measurements", label: "Measurements", Icon: ChartBarHorizontalIcon },
] as const;

export function Shell() {
  useLive();
  const person = useMe();
  const vault = useQuery(about).data;
  return (
    <div className="shell">
      <a className="skip button primary" href="#main">
        Skip to content
      </a>
      <header className="rail">
        <div className="plate">
          <strong>Digital Afterlife</strong>
          <span>{vault?.name ?? "\u00a0"}</span>
        </div>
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
        <Outlet />
      </main>
    </div>
  );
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
      <span>{up === data.length ? `All ${data.length} nodes answering` : `${up} of ${data.length} nodes answering`}</span>
    </Link>
  );
}

type Theme = "light" | "dark" | "system";

function readTheme(): Theme {
  const chosen = document.documentElement.dataset.theme;
  return chosen === "light" || chosen === "dark" ? chosen : "system";
}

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

function Account({ name, role }: { name: string; role: string }) {
  const navigate = useNavigate();
  const [theme, setTheme] = useState(readTheme);

  async function signOut() {
    try {
      await remove("/session");
    } catch (error) {
      complain(error);
      return;
    }
    queries.clear();
    queries.setQueryData(me.queryKey, null);
    await navigate({ to: "/sign-in" });
  }

  return (
    <Menu.Root>
      <Menu.Trigger className="account">
        <UserCircleIcon size={24} aria-hidden />
        <span>
          <strong>{name}</strong>
          <span>{role}</span>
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
              {(
                [
                  ["light", "Light", SunIcon],
                  ["dark", "Dark", MoonIcon],
                  ["system", "Same as this device", DesktopIcon],
                ] as const
              ).map(([value, label, Icon]) => (
                <Menu.RadioItem key={value} value={value} className="item" closeOnClick={false}>
                  <Icon size={18} weight={theme === value ? "fill" : "regular"} aria-hidden />
                  {label}
                  <Menu.RadioItemIndicator className="chosen">Chosen</Menu.RadioItemIndicator>
                </Menu.RadioItem>
              ))}
            </Menu.RadioGroup>
            <Menu.Separator render={<hr />} />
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
      <Link to="/">Go to the vault</Link>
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
