import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { SyntheticEvent } from "react";

import { post, put, type Recorded } from "../api";
import { bytes } from "../lib/format";
import { about, myLogin, myRoom, refresh, useMe } from "../live";
import { EmailField, NEW_PASSWORD, ONLY_A_NAME, PasswordField, typed } from "../ui/Credentials";
import { Bones, Button, Failure, Heading, Notice } from "../ui/kit";
import { ROLES } from "../ui/roles";
import { tellChange } from "../ui/toast";

/** What someone can see and change about their own account. */
export function AccountPage() {
  const person = useMe();
  const vault = useQuery(about).data;
  const { data, error, refetch } = useQuery(myLogin);
  const role = ROLES.find(({ id }) => id === person.role);
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Heading title="Your account" />
          <p className="quiet">
            You are signed in as {person.name}. {role && `${role.name}: ${role.can}`}{" "}
            <Link to="/roles">Who can do what</Link>
          </p>
        </div>
      </div>
      <Room />
      {vault?.demo_read_only ? (
        <Notice>
          Everyone who looks at this demonstration shares one account, so there is nothing to change here. In a vault of
          your own, this is where each person chooses their email address and password.
        </Notice>
      ) : error ? (
        <Failure error={error} retry={() => void refetch()} />
      ) : data ? (
        <div className="account-parts">
          <Change email={data.email} />
          {data.email && <Remove email={data.email} />}
        </div>
      ) : (
        <Bones lines={5} />
      )}
    </div>
  );
}

/** How much this person has stored, and how it is kept. */
function Room() {
  const { encrypted } = useMe();
  const { data } = useQuery(myRoom);
  if (!data) return null;
  const { used, room } = data;
  return (
    <section className="account-room" aria-labelledby="account-room">
      <h2 id="account-room">Your storage</h2>
      {room > 0 && (
        <meter aria-labelledby="account-room" min={0} max={room} high={room * 0.9} value={Math.min(used, room)} />
      )}
      <p>
        {used === 0 ? "You have not stored anything yet." : `Your files have ${bytes(used)}.`}
        {room > 0 && ` You can store up to ${bytes(room)}, counting every version.`}
      </p>
      {encrypted && (
        <p className="quiet">
          New files are encrypted before they are stored. Whoever runs this vault has the key. For something that only
          you should be able to open, <Link to="/seal">lock the file</Link> first.
        </p>
      )}
    </section>
  );
}

function Change({ email }: { email: string | null }) {
  const change = useMutation({
    mutationFn: ({ body }: { body: object; form: HTMLFormElement }) => put<Recorded>("/me/login", body),
    onSuccess: (done, { form }) => {
      form.reset();
      refresh("people");
      tellChange(email ? "Your new sign-in works now, and you are signed out everywhere else" : "You can sign in with your email address now", done);
    },
  });

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (change.isPending) return;
    change.mutate({ form, body: { email: typed(form, "email"), password: typed(form, "password"), proof: typed(form, "proof") } });
  }

  return (
    <section aria-labelledby="account-change">
      <h2 id="account-change">{email ? "Change your email address or password" : "Sign in with an email address and a password"}</h2>
      <p className="quiet">
        {email
          ? `You sign in with ${email}. Your access key goes on working too.`
          : "So far you can only sign in with your access key. Choose a password that is easier to use. The key goes on working, so keep it as a spare."}
      </p>
      {/* Drawn anew once the address has changed, because a form keeps what it began with. */}
      <form key={email} onSubmit={submit} className="stack" noValidate>
        <EmailField value={email} hint={ONLY_A_NAME} />
        <PasswordField name="password" label="New password" hint={NEW_PASSWORD} fresh />
        <PasswordField
          name="proof"
          label={email ? "Current password or access key" : "Your access key"}
          hint="So that nobody else can change this while you are away from the screen."
        />
        {change.error && <Notice tone="bad">{change.error.message}</Notice>}
        <div>
          <Button type="submit" look="primary" busy={change.isPending}>
            Save
          </Button>
        </div>
      </form>
    </section>
  );
}

function Remove({ email }: { email: string }) {
  const remove = useMutation({
    mutationFn: (key: string) => post<Recorded>("/me/login/remove", { key }),
    onSuccess: (done) => {
      refresh("people");
      tellChange("Your email address and password are deleted", done);
    },
  });

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!remove.isPending) remove.mutate(typed(event.currentTarget, "key"));
  }

  return (
    <section aria-labelledby="account-remove">
      <h2 id="account-remove">Delete the email address</h2>
      <p className="quiet">
        The vault then forgets {email} and the password, and only your access key lets you in. Your files stay. Recovery
        kits made earlier can hold the address until newer ones have replaced them.
      </p>
      <form onSubmit={submit} className="stack" noValidate>
        <PasswordField name="key" label="Access key" hint="To be sure that you still have it." />
        {remove.error && <Notice tone="bad">{remove.error.message}</Notice>}
        <div>
          <Button type="submit" busy={remove.isPending}>
            Delete email address and password
          </Button>
        </div>
      </form>
    </section>
  );
}
