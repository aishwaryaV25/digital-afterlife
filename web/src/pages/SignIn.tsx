import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { type SyntheticEvent, useEffect, useState } from "react";

import { type Me, post } from "../api";
import { about, me, queries } from "../live";
import { Bands } from "../ui/Bands";
import { EmailField, PasswordField, typed } from "../ui/Credentials";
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
  const [way, setWay] = useState<"password" | "key">("password");
  const [busy, setBusy] = useState<"form" | "demo" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  async function enter(kind: "form" | "demo", open: () => Promise<Me>) {
    if (busy) return;
    setBusy(kind);
    setProblem(null);
    try {
      await open();
      await queries.fetchQuery({ ...me, staleTime: 0 });
      await navigate({ href: next ?? "/" });
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
      setBusy(null);
    }
  }

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (way === "key") {
      const key = typed(form, "key").trim();
      if (key) void enter("form", () => post<Me>("/session", { key }));
      else setProblem("Paste your access key first.");
      return;
    }
    const email = typed(form, "email").trim();
    const password = typed(form, "password");
    if (email && password) void enter("form", () => post<Me>("/session/password", { email, password }));
    else setProblem("Enter your email address and your password.");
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
            <Button look="primary" busy={busy === "demo"} onClick={() => void enter("demo", () => post<Me>("/session/demo"))}>
              Look inside the demo
            </Button>
          </div>
        )}
        {vault?.demo_read_only ? (
          <p>
            There are no accounts here, because everything in the demonstration is reset again and again. In a vault of
            your own, this is where people sign in with their email address and password.{" "}
            <Link to="/roles">Who can do what</Link>
          </p>
        ) : (
          <>
            {/* The two do not share what was typed, or a key would end up in the field for an address. */}
            <form key={way} onSubmit={submit} className="stack" noValidate>
              {way === "password" ? (
                <>
                  <EmailField wrong={problem !== null} />
                  <PasswordField name="password" label="Password" wrong={problem !== null} />
                </>
              ) : (
                <PasswordField
                  name="key"
                  label="Access key"
                  hint="It starts with dap_ and came from whoever runs this vault, or from you asking for an account."
                  wrong={problem !== null}
                />
              )}
              {problem && <Notice tone="bad">{problem}</Notice>}
              <div className="sign-in-ways">
                <Button type="submit" look={vault?.demo ? undefined : "primary"} busy={busy === "form"}>
                  Sign in
                </Button>
                <Button
                  look="plain"
                  onClick={() => {
                    setProblem(null);
                    setWay(way === "key" ? "password" : "key");
                  }}
                >
                  {way === "key" ? "Use email and password" : "Use an access key"}
                </Button>
              </div>
            </form>
            <details className="forgot">
              <summary>Forgot your password?</summary>
              <p>
                Use your access key instead, and then choose a new password under “Your account”. If you do not have the
                key either, ask an admin of this vault for a password link.
              </p>
            </details>
          </>
        )}
        <p>
          {vault?.account_requests && (
            <>
              No account yet? <Link to="/join">Ask for one</Link>.{" "}
            </>
          )}
          {!vault?.demo_read_only && <Link to="/roles">Who can do what</Link>}
        </p>
      </section>
    </main>
  );
}
