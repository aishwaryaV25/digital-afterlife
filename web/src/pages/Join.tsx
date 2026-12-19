import { CheckIcon, CopyIcon } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type SyntheticEvent, useState } from "react";

import { post } from "../api";
import { about } from "../live";
import { Bones, Button, Failure, Heading, Notice } from "../ui/kit";
import { Site } from "../ui/Site";
import { complain } from "../ui/toast";

export function JoinPage() {
  const { data: vault, error, refetch } = useQuery(about);
  // Held here and nowhere else, so that it is gone with the page.
  const [key, setKey] = useState<string | null>(null);
  return (
    <Site>
      <div className="join">
        {key ? (
          <Asked accessKey={key} />
        ) : error ? (
          <Failure error={error} retry={() => void refetch()} />
        ) : !vault ? (
          <Bones lines={4} />
        ) : vault.account_requests ? (
          <Ask onAsked={setKey} />
        ) : (
          <>
            <Heading title="This vault is by invitation" />
            <p>It does not take requests here. Ask whoever runs it to add you, and they will give you a key.</p>
            <p>
              <Link to="/sign-in">Sign in with a key</Link>
            </p>
          </>
        )}
      </div>
    </Site>
  );
}

function Ask({ onAsked }: { onAsked: (key: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    const name = String(form.get("name")).trim();
    if (!name) {
      setProblem("Enter your name first.");
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      onAsked((await post<{ key: string }>("/requests", { name, note: String(form.get("note")) })).key);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
      setBusy(false);
    }
  }

  return (
    <>
      <div className="stack">
        <Heading title="Ask for an account" />
        <p>
          You get a key straight away. It starts working once an admin of this vault has approved your request. You do
          not need to give an email address.
        </p>
      </div>
      <form onSubmit={(event) => void submit(event)} className="stack" noValidate>
        <div className="field">
          <label htmlFor="join-name">Your name</label>
          <input id="join-name" name="name" className="input" maxLength={80} autoComplete="name" required />
        </div>
        <div className="field">
          <label htmlFor="join-note">Message to the admin (optional)</label>
          <textarea id="join-note" name="note" className="input" maxLength={500} aria-describedby="join-hint" />
          <span className="hint" id="join-hint">
            Say who you are and what you want to keep. It is deleted once the admin has answered.
          </span>
        </div>
        {problem && <Notice tone="bad">{problem}</Notice>}
        <div>
          <Button type="submit" look="primary" busy={busy}>
            Send request
          </Button>
        </div>
      </form>
      <p>
        Have a key already? <Link to="/sign-in">Sign in</Link>
      </p>
    </>
  );
}

function Asked({ accessKey }: { accessKey: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(accessKey);
      setCopied(true);
    } catch {
      complain("The browser did not allow copying. Select the key and copy it yourself.");
    }
  }

  return (
    <>
      <div className="stack">
        <Heading title="Save your key now" />
        <p>
          This is the only time it is shown, and the vault cannot look it up for you. It starts working once an admin has
          approved your request.
        </p>
      </div>
      <div className="key-row">
        <input
          className="input mono"
          aria-label="Your access key"
          readOnly
          value={accessKey}
          onFocus={(event) => event.target.select()}
        />
        <Button look="primary" onClick={() => void copy()}>
          {copied ? <CheckIcon size={18} aria-hidden /> : <CopyIcon size={18} aria-hidden />}
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <p>
        A request that nobody answers is deleted after 14 days. To see whether yours was approved,{" "}
        <Link to="/sign-in">try to sign in</Link>.
      </p>
    </>
  );
}
