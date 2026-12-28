import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { type SyntheticEvent, useEffect, useState } from "react";

import { type Me, post } from "../api";
import { about, me, queries } from "../live";
import { Bands } from "../ui/Bands";
import { Button, Heading, Notice } from "../ui/kit";

// The real SHA-256 of "Keep this safe.", and of the same text with one bit flipped.
const ORIGINAL = "fa78a1e447a1eeb8ef25e932dfbdb783f1d1a51ac1b130d1f24861726e8c4b2b";
const CHANGED = "9840e5d7d68d09172c9ccfe2ee290f66643512c4d01dde07452f5acc9c40f5d1";

/** What the product does, in one small event: a copy stops matching, and is put back from the others. */
function Demonstration() {
  const [repaired, setRepaired] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setRepaired(true), 2600);
    return () => clearTimeout(timer);
  }, []);
  return (
    <figure className="demonstration">
      <div className="lanes" aria-hidden>
        {Array.from({ length: 5 }, (_, lane) => {
          const broken = lane === 3 && !repaired;
          return (
            <div key={lane} className={broken ? "lane broken" : "lane"}>
              <Bands key={broken ? "broken" : "whole"} digest={broken ? CHANGED : ORIGINAL} changed={broken} />
            </div>
          );
        })}
      </div>
      <figcaption>
        Five copies of one file, drawn from their fingerprints. The fourth stopped matching, so it was replaced from
        the others.
      </figcaption>
    </figure>
  );
}

export function SignIn() {
  const navigate = useNavigate();
  const { next } = useSearch({ from: "/sign-in" });
  const vault = useQuery(about).data;
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState<"key" | "demo" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  async function enter(kind: "key" | "demo") {
    setBusy(kind);
    setProblem(null);
    try {
      await (kind === "key" ? post<Me>("/session", { key }) : post<Me>("/session/demo"));
      await queries.fetchQuery({ ...me, staleTime: 0 });
      await navigate({ href: next ?? "/" });
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
      setBusy(null);
    }
  }

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    if (key.trim()) void enter("key");
    else setProblem("Paste your access key first.");
  }

  return (
    <main className="sign-in night">
      <Demonstration />
      <section>
        <div>
          <Link to="/welcome" className="home-link">
            Digital Afterlife
          </Link>
          <Heading title="Sign in">Files that outlast the disks they sit on</Heading>
          <p className="quiet">
            Digital Afterlife keeps several copies of every file, checks them, and repairs the ones that go bad.
          </p>
        </div>
        {vault?.demo && (
          <div className="demo-door">
            <p>
              This is a demonstration vault with made-up content.{" "}
              {vault.demo_read_only ? "You can look at everything and change nothing." : "Break things freely."}
            </p>
            <Button look="primary" busy={busy === "demo"} onClick={() => void enter("demo")}>
              Look inside the demo
            </Button>
          </div>
        )}
        <form onSubmit={submit} className="field" noValidate>
          <label htmlFor="key">Access key</label>
          <div className="key-row">
            <input
              id="key"
              className="input"
              type="password"
              autoComplete="current-password"
              spellCheck={false}
              value={key}
              aria-invalid={problem ? true : undefined}
              aria-describedby="key-hint"
              onChange={(event) => setKey(event.target.value)}
            />
            <Button type="submit" look={vault?.demo ? undefined : "primary"} busy={busy === "key"}>
              Sign in
            </Button>
          </div>
          <span className="hint" id="key-hint">
            It starts with dap_ and came from whoever runs this vault.
          </span>
        </form>
        {problem && <Notice tone="bad">{problem}</Notice>}
        {vault?.account_requests && (
          <p>
            No key yet? <Link to="/join">Ask for an account</Link>
          </p>
        )}
      </section>
    </main>
  );
}
