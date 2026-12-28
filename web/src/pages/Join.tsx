import { CheckIcon, CopyIcon } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type SyntheticEvent, useState } from "react";

import { post } from "../api";
import { about } from "../live";
import { EmailField, NEW_PASSWORD, PasswordField } from "../ui/Credentials";
import { Bones, Button, Failure, Heading, Notice } from "../ui/kit";
import { Site } from "../ui/Site";
import { complain } from "../ui/toast";

interface Receipt {
  key: string;
  code: string;
}

export function JoinPage() {
  const { data: vault, error, refetch } = useQuery(about);
  // Held here and nowhere else, so that it is gone with the page.
  const [asked, setAsked] = useState<Receipt | null>(null);
  return (
    <Site>
      <div className="join">
        {asked ? (
          <Asked accessKey={asked.key} code={asked.code} />
        ) : error ? (
          <Failure error={error} retry={() => void refetch()} />
        ) : !vault ? (
          <Bones lines={4} />
        ) : vault.account_requests ? (
          <Ask demo={vault.demo} notice={vault.notice} onAsked={setAsked} />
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

function Ask({ demo, notice, onAsked }: { demo: boolean; notice: string; onAsked: (receipt: Receipt) => void }) {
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
      onAsked(await post<Receipt>("/requests", {
          name,
          note: String(form.get("note")),
          email: String(form.get("email")).trim() || null,
          password: String(form.get("password")) || null,
        }));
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
          Choose how you want to sign in. It starts working once an admin of this vault has approved your request. You
          also get a key as a spare, and can leave the email address and password empty to use only that.
        </p>
      </div>
      {demo && (
        <Notice tone="warn">
          This is a demonstration. Anyone who opens it can read and answer requests, so do not write anything private,
          and do not use your real email address or a password that you use elsewhere.
        </Notice>
      )}
      {notice && <Notice tone="warn">{notice}</Notice>}
      <form onSubmit={(event) => void submit(event)} className="stack" noValidate>
        <div className="field">
          <label htmlFor="join-name">Your name</label>
          <input id="join-name" name="name" className="input" maxLength={80} autoComplete="name" required />
        </div>
        <EmailField hint="Optional. Only used to sign in, and seen by the admins. The vault never sends you anything." />
        <PasswordField name="password" label="Password" hint={`Optional. ${NEW_PASSWORD}`} fresh />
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

function Asked({ accessKey, code }: { accessKey: string; code: string }) {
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
          It lets you in if you forget your password, or chose none. This is the only time it is shown, and the vault
          cannot look it up for you. Everything starts working once an admin has approved your request.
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
        Tell the admin that your request has the code <strong className="mono">{code}</strong>, so that they know it is
        yours. Never give them the key or your password.
      </p>
      <p>
        A request that nobody answers is deleted after 14 days. To see whether yours was approved,{" "}
        <Link to="/sign-in">try to sign in</Link>.
      </p>
    </>
  );
}
