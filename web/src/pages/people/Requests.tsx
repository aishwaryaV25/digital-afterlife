import { Dialog } from "@base-ui/react/dialog";
import { useMutation, useQuery } from "@tanstack/react-query";
import { type SyntheticEvent, useState } from "react";

import { type AccountRequest, type Person, post, remove, type Role } from "../../api";
import { refresh, requests } from "../../live";
import { Ago, Button, Confirm, Failure, Notice } from "../../ui/kit";
import { complain, tell } from "../../ui/toast";

type Roles = { id: Role; name: string; can: string }[];

/** People who asked for an account on the website. Nothing is shown while nobody is waiting. */
export function Requests({ roles }: { roles: Roles }) {
  const { data, error, refetch } = useQuery(requests);
  const [approving, setApproving] = useState<AccountRequest | null>(null);
  const [declining, setDeclining] = useState<AccountRequest | null>(null);

  const decline = useMutation({
    mutationFn: (request: AccountRequest) => remove(`/requests/${request.id}`),
    onSuccess: (_, request) => tell(`The request of ${request.name} was declined`),
    onError: complain,
    onSettled: () => {
      setDeclining(null);
      refresh("requests");
    },
  });

  if (error) return <Failure error={error} retry={() => void refetch()} />;
  // Someone else may answer while a dialog is open here.
  if (!data || (data.length === 0 && !approving && !declining)) return null;
  return (
    <section className="waiting" aria-labelledby="waiting-title">
      <h2 id="waiting-title">
        {data.length === 1 ? "1 person is asking for an account" : `${data.length} people are asking for an account`}
      </h2>
      <ul>
        {data.map((request) => (
          <li key={request.id}>
            <div>
              <strong>{request.name}</strong>
              {request.email && <span className="quiet small person-email">{request.email}</span>}
              {request.note && <p>{request.note}</p>}
              <span className="quiet small">
                Asked <Ago at={request.created_at} />. Code <span className="mono">{request.code}</span>
              </span>
            </div>
            <div className="actions">
              <Button slim look="primary" onClick={() => setApproving(request)}>
                Approve<span className="hidden"> {request.name}</span>
              </Button>
              <Button slim onClick={() => setDeclining(request)}>
                Decline<span className="hidden"> {request.name}</span>
              </Button>
            </div>
          </li>
        ))}
      </ul>
      <ApproveDialog request={approving} roles={roles} onClose={() => setApproving(null)} />
      <Confirm
        open={declining !== null}
        onOpenChange={(open) => !open && setDeclining(null)}
        title={`Decline the request of ${declining?.name ?? "this person"}?`}
        action="Decline"
        busy={decline.isPending}
        onConfirm={() => declining && decline.mutate(declining)}
      >
        <p>Their key and password will never work, and what they wrote is deleted. They can ask again.</p>
      </Confirm>
    </section>
  );
}

interface ApproveProps {
  request: AccountRequest | null;
  roles: Roles;
  onClose: () => void;
}

function ApproveDialog({ request, roles, onClose }: ApproveProps) {
  const approve = useMutation({
    mutationFn: ({ id, ...body }: { id: string; name: string; role: string }) =>
      post<Person>(`/requests/${id}/approve`, body),
    onSuccess: ({ name }) => {
      onClose();
      tell(`${name} can sign in now`);
    },
    onSettled: () => refresh("people", "requests"),
  });

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (request && !approve.isPending) {
      approve.mutate({ id: request.id, name: String(form.get("name")), role: String(form.get("role")) });
    }
  }

  return (
    <Dialog.Root
      open={request !== null}
      onOpenChange={(open) => {
        if (open) return;
        approve.reset();
        onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Backdrop className="scrim" />
        <Dialog.Popup className="dialog">
          <Dialog.Title>Approve this request</Dialog.Title>
          <Dialog.Description>
            Their key and password start working at once. Anyone can give any name, so check with them that their
            code is <strong className="mono">{request?.code}</strong>.
          </Dialog.Description>
          <form onSubmit={submit} className="stack">
            <div className="field">
              <label htmlFor="approve-name">Name</label>
              <input
                id="approve-name"
                name="name"
                className="input"
                defaultValue={request?.name}
                required
                maxLength={80}
                autoComplete="off"
              />
            </div>
            <fieldset className="field">
              <legend className="field-label">What they can do</legend>
              {roles.map((role) => (
                <label key={role.id} className="choice">
                  <input type="radio" name="role" value={role.id} defaultChecked={role.id === "reader"} />
                  <strong>{role.name}</strong>
                  <span className="hint">{role.can}</span>
                </label>
              ))}
            </fieldset>
            {approve.error && <Notice tone="bad">{approve.error.message}</Notice>}
            <div className="dialog-end">
              <Dialog.Close render={<Button>Cancel</Button>} />
              <Button type="submit" look="primary" busy={approve.isPending}>
                Approve
              </Button>
            </div>
          </form>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
