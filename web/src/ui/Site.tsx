/** What every page outside the vault has in common. */

import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";

import { type Me, post } from "../api";
import { about, me, queries } from "../live";
import { Button } from "./kit";
import { complain } from "./toast";
import { TOOLS } from "./Tools";

export function Site({ children }: { children: ReactNode }) {
  const vault = useQuery(about).data;
  return (
    <div className="site night">
      <a className="skip button primary" href="#main">
        Skip to content
      </a>
      <header className="site-head">
        <Link to="/welcome" className="site-name">
          Digital Afterlife
        </Link>
        <nav aria-label="Main">
          <Link to="/welcome" hash="how" className="site-section">
            How it works
          </Link>
          <Link to="/welcome" hash="tools" className="site-section">
            What you can do
          </Link>
          <Link to="/keep" className="site-section">
            Keep a file
          </Link>
          <Link to="/seal" className="site-section">
            Lock a file
          </Link>
          <Link to="/roles" className="site-section">
            Accounts
          </Link>
          <Door />
        </nav>
      </header>
      <main id="main" tabIndex={-1}>
        {children}
      </main>
      <footer className="site-foot">
        <nav aria-label="Without an account">
          {TOOLS.map(({ to, name }) => (
            <Link key={to} to={to}>
              {name}
            </Link>
          ))}
        </nav>
        <p>{vault ? `${vault.name}, version ${vault.version}` : "\u00a0"}</p>
        <p>
          <a href="/api/openapi.json">API description</a>
        </p>
      </footer>
    </div>
  );
}

function Door() {
  const person = useQuery(me).data;
  return person ? (
    <Link to="/" className="button">
      Go to the files
    </Link>
  ) : (
    <Link to="/sign-in" className="button">
      Sign in
    </Link>
  );
}

/** The best next step for this visitor: their vault, the demonstration, or a way to get in. */
export function Start() {
  const person = useQuery(me).data;
  const vault = useQuery(about).data;
  // Keeps its height while loading, so that nothing jumps.
  if (!vault || person === undefined) return <div className="start" />;
  return (
    <div className="start">
      {person ? (
        <Link to="/" className="button primary large">
          Go to the files
        </Link>
      ) : (
        <>
          {vault.demo && <OpenDemo />}
          {vault.account_requests && (
            <Link to="/join" className={vault.demo ? "button large" : "button primary large"}>
              Ask for an account
            </Link>
          )}
          {!vault.demo && !vault.account_requests && (
            <Link to="/sign-in" className="button primary large">
              Sign in
            </Link>
          )}
        </>
      )}
    </div>
  );
}

function OpenDemo() {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);

  async function open() {
    setBusy(true);
    try {
      await post<Me>("/session/demo");
      await queries.fetchQuery({ ...me, staleTime: 0 });
      await navigate({ to: "/" });
    } catch (error) {
      complain(error);
      setBusy(false);
    }
  }

  return (
    <Button look="primary" className="large" busy={busy} onClick={() => void open()}>
      Look inside the demo
    </Button>
  );
}
