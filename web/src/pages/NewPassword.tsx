import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "@tanstack/react-router";
import type { SyntheticEvent } from "react";

import { ApiError, type Me, post } from "../api";
import { me, queries } from "../live";
import { EmailField, NEW_PASSWORD, ONLY_A_NAME, PasswordField, typed } from "../ui/Credentials";
import { Bones, Button, Failure, Heading, Notice } from "../ui/kit";
import { Site } from "../ui/Site";

/**
 * Where a link from an admin leads. The secret is behind the # of the address, which browsers do not send, so it does
 * not end up in anybody's logs.
 */
export function NewPasswordPage() {
  const token = useLocation({ select: ({ hash }) => hash });
  const { data, error, refetch } = useQuery({
    queryKey: ["link", token],
    queryFn: () => post<{ name: string; email: string | null }>("/session/link/look", { token }),
    enabled: token !== "",
    // It says whether the link still works, which can change at any moment.
    staleTime: 0,
    gcTime: 0,
  });
  const stale = error instanceof ApiError && error.status === 404;
  return (
    <Site>
      <div className="try">
        {token === "" || stale ? (
          <>
            <Heading title="This link does not work" />
            <p>{stale ? error.message : "Part of it is missing. Copy the whole link, up to its very end."}</p>
            <p>
              <Link to="/sign-in">Go to sign in</Link>
            </p>
          </>
        ) : error ? (
          <Failure error={error} retry={() => void refetch()} />
        ) : data ? (
          <Choose token={token} name={data.name} email={data.email} />
        ) : (
          <Bones lines={4} />
        )}
      </div>
    </Site>
  );
}

function Choose({ token, name, email }: { token: string; name: string; email: string | null }) {
  const navigate = useNavigate();
  const save = useMutation({
    mutationFn: (body: object) => post<Me>("/session/link", body),
    onSuccess: async () => {
      // Someone else may have been signed in here until now.
      queries.removeQueries({ predicate: ({ queryKey: [kind] }) => kind !== "about" && kind !== "link" });
      await queries.fetchQuery({ ...me, staleTime: 0 });
      await navigate({ to: "/", replace: true });
    },
  });

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (!save.isPending) save.mutate({ token, email: typed(form, "email"), password: typed(form, "password") });
  }

  return (
    <>
      <div className="stack">
        <Heading title={`Hello ${name}, choose a password`} />
        <p>You then sign in with it from now on. This link works once.</p>
      </div>
      <form onSubmit={submit} className="stack" noValidate>
        <EmailField value={email} hint={ONLY_A_NAME} />
        <PasswordField name="password" label="New password" hint={NEW_PASSWORD} fresh />
        {save.error && <Notice tone="bad">{save.error.message}</Notice>}
        <div>
          <Button type="submit" look="primary" busy={save.isPending}>
            Save and sign in
          </Button>
        </div>
      </form>
    </>
  );
}
