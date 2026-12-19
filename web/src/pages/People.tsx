import { Dialog } from "@base-ui/react/dialog";
import { CheckIcon, CopyIcon, PlusIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { type SyntheticEvent, useState } from "react";

import { patch, type Person, post, type Role } from "../api";
import { date, many } from "../lib/format";
import { people, queries, useMe } from "../live";
import { Bones, Button, Confirm, Failure, Heading, Notice, StateMark, Wide } from "../ui/kit";
import { complain, tell } from "../ui/toast";
import { Requests } from "./people/Requests";

const ROLES: { id: Role; name: string; can: string }[] = [
  { id: "archivist", name: "Archivist", can: "Preserves files, manages their own, and shares them." },
  { id: "reader", name: "Reader", can: "Sees and downloads only what is shared with them." },
  { id: "admin", name: "Admin", can: "Sees everything, runs checks and drills, and manages people." },
];

const reload = () => queries.invalidateQueries({ queryKey: people.queryKey });

export function PeoplePage() {
  const myself = useMe();
  const { data, error, refetch } = useQuery(people);
  const [adding, setAdding] = useState(false);
  const [issued, setIssued] = useState<{ name: string; key: string } | null>(null);
  const [replacing, setReplacing] = useState<Person | null>(null);

  const replace = useMutation({
    mutationFn: (person: Person) => post<{ key: string }>(`/people/${person.id}/key`),
    onSuccess: ({ key }, person) => {
      setReplacing(null);
      setIssued({ name: person.name, key });
    },
    onError: complain,
  });
  const change = useMutation({
    mutationFn: (person: Person) => patch(`/people/${person.id}`, { active: !person.active }),
    onSuccess: (_, person) => {
      void reload();
      tell(person.active ? `${person.name} is suspended` : `${person.name} can sign in again`);
    },
    onError: complain,
  });

  const active = data?.filter((person) => person.active).length ?? 0;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Heading title={data ? `${many(active, "person", "people")} can sign in` : "People"} />
          <p className="quiet">
            Everyone signs in with a key of their own. The vault stores only its fingerprint, so a lost key cannot be
            looked up, only replaced.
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
                  </th>
                  <td data-label="Role">
                    <span>{ROLES.find((role) => role.id === person.role)?.name}</span>
                  </td>
                  <td data-label="State">
                    <StateMark tone={person.active ? "good" : "off"}>{person.active ? "Active" : "Suspended"}</StateMark>
                  </td>
                  <td data-label="Added">
                    <span>{person.created_at && date(person.created_at)}</span>
                  </td>
                  <td>
                    <div className="actions">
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
      <KeyDialog issued={issued} onClose={() => setIssued(null)} />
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
            : "The old key stops working at once, and they are signed out everywhere."}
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
    mutationFn: (body: { name: string; role: string }) => post<Person & { key: string }>("/people", body),
    onSuccess: ({ name, key }) => {
      void reload();
      onOpenChange(false);
      onAdded({ name, key });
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

function KeyDialog({ issued, onClose }: { issued: { name: string; key: string } | null; onClose: () => void }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(issued?.key ?? "");
      setCopied(true);
    } catch {
      complain("The browser did not allow copying. Select the key and copy it yourself.");
    }
  }

  return (
    <Dialog.Root
      open={issued !== null}
      // A stray click must not throw the key away.
      disablePointerDismissal
      onOpenChange={(open) => {
        if (open) return;
        setCopied(false);
        onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Backdrop className="scrim" />
        <Dialog.Popup className="dialog">
          <Dialog.Title>A new key for {issued?.name}</Dialog.Title>
          <Dialog.Description>
            Pass it on somewhere private. It is shown only now, and anyone who has it can sign in as {issued?.name}.
          </Dialog.Description>
          <div className="key-row">
            <input
              className="input mono"
              aria-label="Access key"
              readOnly
              value={issued?.key ?? ""}
              onFocus={(event) => event.target.select()}
            />
            <Button onClick={() => void copy()}>
              {copied ? <CheckIcon size={18} aria-hidden /> : <CopyIcon size={18} aria-hidden />}
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
          <div className="dialog-end">
            <Dialog.Close render={<Button look="primary">I have saved it</Button>} />
          </div>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
