import { Dialog } from "@base-ui/react/dialog";
import { PlusIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type SyntheticEvent, useState } from "react";

import { patch, type Person, post, type Recorded } from "../api";
import { date, many } from "../lib/format";
import { people, queries, useMe } from "../live";
import { Bones, Button, Confirm, Failure, Heading, Notice, StateMark, Wide } from "../ui/kit";
import { ROLES } from "../ui/roles";
import { SecretDialog } from "../ui/SecretDialog";
import { complain, tellChange } from "../ui/toast";
import { Requests } from "./people/Requests";

const reload = () => queries.invalidateQueries({ queryKey: people.queryKey });

export function PeoplePage() {
  const myself = useMe();
  const { data, error, refetch } = useQuery(people);
  const [adding, setAdding] = useState(false);
  const [issued, setIssued] = useState<{ name: string; key: string } | null>(null);
  const [replacing, setReplacing] = useState<Person | null>(null);

  const replace = useMutation({
    // What this returns is kept for a while, so the key is not in it.
    mutationFn: async (person: Person) => {
      const { key, recorded } = await post<Recorded & { key: string }>(`/people/${person.id}/key`);
      setIssued({ name: person.name, key });
      return { recorded };
    },
    onSuccess: (done, person) => {
      setReplacing(null);
      void reload();
      if (!done.recorded) tellChange(`The old key of ${person.name} no longer works`, done);
    },
    onError: complain,
  });
  const [link, setLink] = useState<{ name: string; address: string } | null>(null);
  const invite = useMutation({
    // Not in what this returns either, for the same reason.
    mutationFn: async (person: Person) => {
      const { token } = await post<{ token: string }>(`/people/${person.id}/link`);
      setLink({ name: person.name, address: `${location.origin}/new-password#${token}` });
    },
    onError: complain,
  });
  const change = useMutation({
    mutationFn: (person: Person) => patch<Recorded>(`/people/${person.id}`, { active: !person.active }),
    onSuccess: (done, person) => {
      void reload();
      tellChange(person.active ? `${person.name} is suspended` : `${person.name} can sign in again`, done);
    },
    onError: complain,
  });

  const active = data?.filter((person) => person.active && !person.locked_out).length ?? 0;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Heading title={data ? `${many(active, "person", "people")} can sign in` : "People"} />
          <p className="quiet">
            Everyone has a key of their own, and can choose an email address and a password as well. The vault stores
            neither, only what it needs to recognise them. So nothing that is lost can be looked up, only replaced.{" "}
            <Link to="/roles">Who can do what</Link>
          </p>
        </div>
        <Button look="primary" onClick={() => setAdding(true)}>
          <PlusIcon weight="bold" aria-hidden />
          Add someone
        </Button>
      </div>

      <Requests roles={ROLES} />

      {error ? (
        <Failure error={error} retry={() => void refetch()} />
      ) : data ? (
        <Wide label="People">
          <table className="table stacks">
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Role</th>
                <th scope="col">State</th>
                <th scope="col">Added</th>
                <th scope="col">
                  <span className="hidden">Change</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.map((person) => (
                <tr key={person.id}>
                  <th scope="row">
                    <span className="title">
                      {person.name}
                      {person.id === myself.id && <span className="quiet"> (you)</span>}
                    </span>
                    {person.email && <span className="quiet small person-email">{person.email}</span>}
                  </th>
                  <td data-label="Role">
                    <span>{ROLES.find((role) => role.id === person.role)?.name}</span>
                  </td>
                  <td data-label="State">
                    {person.active && person.locked_out ? (
                      <StateMark tone="warn">Needs a new key</StateMark>
                    ) : person.active && person.passed_on_at ? (
                      <>
                        <StateMark tone="warn">Are they there?</StateMark>
                        <div className="small quiet">Their files go to their people on {date(person.passed_on_at)}</div>
                      </>
                    ) : (
                      <StateMark tone={person.active ? "good" : "off"}>{person.active ? "Active" : "Suspended"}</StateMark>
                    )}
                  </td>
                  <td data-label="Added">
                    <span>{person.created_at && date(person.created_at)}</span>
                  </td>
                  <td>
                    <div className="actions">
                      {person.active && (
                        <Button
                          slim
                          busy={invite.isPending && invite.variables.id === person.id}
                          onClick={() => invite.mutate(person)}
                        >
                          Password link<span className="hidden"> for {person.name}</span>
                        </Button>
                      )}
                      <Button slim onClick={() => setReplacing(person)}>
                        Replace key<span className="hidden"> of {person.name}</span>
                      </Button>
                      {person.id !== myself.id && (
                        <Button
                          slim
                          busy={change.isPending && change.variables.id === person.id}
                          onClick={() => change.mutate(person)}
                        >
                          {person.active ? "Suspend" : "Restore"}
                          <span className="hidden"> {person.name}</span>
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Wide>
      ) : (
        <Bones lines={5} />
      )}

      <AddDialog open={adding} onOpenChange={setAdding} onAdded={setIssued} />
      <SecretDialog
        secret={issued?.key ?? null}
        label="Access key"
        title={`A new key for ${issued?.name}`}
        onClose={() => setIssued(null)}
      >
        Pass it on somewhere private. It is shown only now, and anyone who has it can sign in as {issued?.name}.
        With it they can also choose an email address and a password, under “Your account”.
      </SecretDialog>
      <SecretDialog
        secret={link?.address ?? null}
        label="Password link"
        title={`A link for ${link?.name}`}
        onClose={() => setLink(null)}
      >
        Whoever opens it can choose a new password for {link?.name}, so send it somewhere private. It works once, for 24
        hours. Until then nothing changes for them.
      </SecretDialog>
      <Confirm
        open={replacing !== null}
        onOpenChange={(open) => !open && setReplacing(null)}
        title={`Replace the key of ${replacing?.name ?? "this person"}?`}
        action="Replace key"
        busy={replace.isPending}
        onConfirm={() => replacing && replace.mutate(replacing)}
      >
        <p>
          {replacing?.id === myself.id
            ? "Your old key stops working at once, and you are signed out everywhere, here too. Copy the new one before closing it."
            : "The old key stops working at once, and they are signed out everywhere."}{" "}
          {replacing?.email && "The password goes on working. To change that as well, use a password link."}
        </p>
      </Confirm>
    </div>
  );
}

interface AddProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAdded: (issued: { name: string; key: string }) => void;
}

function AddDialog({ open, onOpenChange, onAdded }: AddProps) {
  const add = useMutation({
    mutationFn: async (body: { name: string; role: string }) => {
      const { name, key } = await post<Person & { key: string }>("/people", body);
      onAdded({ name, key });
    },
    onSuccess: () => {
      void reload();
      onOpenChange(false);
    },
  });

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (!add.isPending) add.mutate({ name: String(form.get("name")), role: String(form.get("role")) });
  }

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        add.reset();
        onOpenChange(next);
      }}
    >
      <Dialog.Portal>
        <Dialog.Backdrop className="scrim" />
        <Dialog.Popup className="dialog">
          <Dialog.Title>Add someone</Dialog.Title>
          <form onSubmit={submit} className="stack">
            <div className="field">
              <label htmlFor="name">Name</label>
              <input id="name" name="name" className="input" required maxLength={100} autoComplete="off" />
            </div>
            <fieldset className="field">
              <legend className="field-label">What they can do</legend>
              {ROLES.map((role, index) => (
                <label key={role.id} className="choice">
                  <input type="radio" name="role" value={role.id} defaultChecked={index === 0} />
                  <strong>{role.name}</strong>
                  <span className="hint">{role.can}</span>
                </label>
              ))}
            </fieldset>
            {add.error && <Notice tone="bad">{add.error.message}</Notice>}
            <div className="dialog-end">
              <Dialog.Close render={<Button>Cancel</Button>} />
              <Button type="submit" look="primary" busy={add.isPending}>
                Add
              </Button>
            </div>
          </form>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
