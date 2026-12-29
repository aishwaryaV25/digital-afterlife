import { Dialog } from "@base-ui/react/dialog";
import { DownloadSimpleIcon, KeyIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { type SyntheticEvent, useState } from "react";

import { getBytes, post, type Recovery } from "../api";
import { dateTime, many } from "../lib/format";
import { about, queries, recovery } from "../live";
import { Ago, Bones, Button, Confirm, Failure, Notice, StateMark } from "../ui/kit";
import { SecretDialog } from "../ui/SecretDialog";
import { complain } from "../ui/toast";

/** For admins: what it would take to start again without this vault. */
export function RecoverySection({ nodes }: { nodes: number }) {
  const { data, error, refetch } = useQuery(recovery);
  const name = useQuery(about).data?.name;
  const [made, setMade] = useState<{ key: string; recipient: string } | null>(null);
  const [replacing, setReplacing] = useState(false);
  const [trying, setTrying] = useState(false);

  const make = useMutation({
    // What this returns is kept for a while, so the key is not in it.
    mutationFn: async () => {
      const { key, issued, ...state } = await post<Recovery & { key: string; issued: string }>("/recovery/key");
      setMade({ key, recipient: issued });
      return state;
    },
    onSuccess: (state) => {
      queries.setQueryData(recovery.queryKey, state);
      setReplacing(false);
    },
    onError: complain,
  });
  const confirm = useMutation({
    mutationFn: (recipient: string) => post<Recovery>("/recovery/key/confirm", { recipient }),
    onSuccess: (state) => queries.setQueryData(recovery.queryKey, state),
    onError: (error) => {
      complain(error);
      void refetch();
    },
  });

  return (
    <section className="stack recovery" aria-labelledby="recovery">
      <h2 id="recovery">If this vault is lost</h2>
      <p className="quiet">
        The computers keep every file and the whole history, but do not know who anyone is. That, and the key this vault signs
        with, is in a small recovery kit. Every computer holds it, and only your recovery key opens it. With the key and
        enough computers everything comes back, and everyone can sign in as before.
      </p>
      {error ? (
        <Failure error={error} retry={() => void refetch()} />
      ) : !data ? (
        <Bones lines={2} />
      ) : data.recipient === null && data.waiting === null ? (
        <>
          <Notice tone="warn">There is no recovery key yet. If this vault were lost now, nobody could sign in again.</Notice>
          <div className="actions">
            <Button look="primary" busy={make.isPending} onClick={() => make.mutate()}>
              <KeyIcon size={18} aria-hidden />
              Make a recovery key
            </Button>
          </div>
        </>
      ) : (
        <>
          {data.waiting && !made && (
            <Notice tone="warn">
              <p>
                A new recovery key was made, but nobody has said that they have it.
                {data.recipient && " The old one still works."}
              </p>
              <div className="actions">
                <Button onClick={() => setTrying(true)}>I have it</Button>
                <Button busy={make.isPending} onClick={() => make.mutate()}>
                  Make another
                </Button>
              </div>
            </Notice>
          )}
          {data.recipient && !data.waiting && !data.withstands_quantum && (
            <Notice>
              Your recovery key works, but it is of an older kind. A future quantum computer could open a kit that someone
              copied today. Replace the key to get one that is made to withstand that.
            </Notice>
          )}
          <p>
            <StateMark tone={data.enough ? "good" : "warn"}>
              {data.nodes.length} of {many(nodes, "computer")} {data.nodes.length === 1 ? "holds" : "hold"} the newest kit
              {!data.enough && ", which is too few to rely on. If you have an older key, keep it until enough do"}
            </StateMark>
            {data.confirmed_at && (
              <span className="quiet small block">
                Last confirmed <Ago at={data.confirmed_at} />
              </span>
            )}
          </p>
          <div className="actions">
            <Button onClick={() => setTrying(true)}>
              <KeyIcon size={18} aria-hidden />
              Try my recovery key
            </Button>
            {data.made_at && (
              <a className="button" href="/api/recovery/kit" download>
                <DownloadSimpleIcon size={18} aria-hidden />
                Download the kit
              </a>
            )}
            {!data.waiting && (
              <Button look="plain" onClick={() => setReplacing(true)}>
                Replace the key
              </Button>
            )}
          </div>
        </>
      )}

      <Confirm
        open={replacing}
        onOpenChange={setReplacing}
        title="Replace the recovery key?"
        action="Replace key"
        busy={make.isPending}
        onConfirm={() => make.mutate()}
      >
        <p>
          You get a new key, which is shown only once. The key you have now stops being useful as soon as you say that you
          have saved the new one.
        </p>
      </Confirm>
      <TryDialog open={trying} onOpenChange={setTrying} waiting={data?.waiting ?? null} confirm={confirm.mutateAsync} />
      <SecretDialog
        secret={made?.key ?? null}
        label="Recovery key"
        title="Your recovery key"
        paper={{
          title: `Recovery key of ${name ?? "this vault"}`,
          text: (
            <>
              <p>Made on {dateTime(new Date().toISOString())}. Keep this away from the vault, and from anyone who should not have it.</p>
              <p>If the vault is lost, set one up on another computer with the name above and the same storage computers.</p>
              <p>Then run “afterlife recover” and enter the key. Spaces do not matter.</p>
              <p>The computers answer only to their own secrets, so keep the vault’s settings with this page.</p>
            </>
          ),
        }}
        onClose={() => setMade(null)}
        onSaved={() => made && confirm.mutate(made.recipient)}
      >
        <p>
          Print it or write it down, and keep it somewhere else. It is shown only now, and the vault does not keep it.
          Whoever has it and can reach the computers can rebuild this vault.
        </p>
      </SecretDialog>
    </section>
  );
}

interface TryDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The key that nobody has confirmed yet. Typing it is the proof. */
  waiting: string | null;
  confirm: (recipient: string) => Promise<Recovery>;
}

function TryDialog({ open, onOpenChange, waiting, confirm }: TryDialogProps) {
  const attempt = useMutation({
    mutationFn: async (key: string) => {
      // Only now, because few people ever need it.
      const { openKit, recipientOf } = await import("../lib/kit");
      const recipient = await recipientOf(key);
      const isNew = recipient === waiting;
      const opened = await openKit(await getBytes(`/recovery/kit${isNew ? `?recipient=${recipient}` : ""}`), key);
      // Only now that it was seen to work.
      return { ...opened, confirmed: isNew ? await confirm(recipient) : null };
    },
    gcTime: 0,
  });

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    attempt.mutate(String(new FormData(event.currentTarget).get("key")));
  }

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        attempt.reset();
        onOpenChange(next);
      }}
    >
      <Dialog.Portal>
        <Dialog.Backdrop className="scrim" />
        <Dialog.Popup className="dialog">
          <Dialog.Title>Try your recovery key</Dialog.Title>
          <Dialog.Description>
            Type it from the paper. Your browser opens the newest kit with it and sends the key nowhere.
          </Dialog.Description>
          <form onSubmit={submit} className="stack">
            <div className="field">
              <label htmlFor="recovery-key">Recovery key</label>
              <textarea
                id="recovery-key"
                name="key"
                className="input mono"
                rows={3}
                required
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
              />
            </div>
            {attempt.error && <Notice tone="bad">{attempt.error.message}</Notice>}
            {attempt.data && (
              <div role="status">
                <StateMark tone="good">It works</StateMark>
                <p className="quiet small">
                  The kit was made {dateTime(attempt.data.made_at)} and brings back{" "}
                  {many(attempt.data.people, "person", "people")}.
                  {attempt.data.confirmed && " From now on this is the key that counts. "}
                  {attempt.data.confirmed &&
                    (attempt.data.confirmed.enough
                      ? "You can throw away any older one."
                      : "Keep any older one until this page says that enough computers have the kit.")}
                </p>
              </div>
            )}
            <div className="dialog-end">
              <Dialog.Close render={<Button>Close</Button>} />
              <Button type="submit" look="primary" busy={attempt.isPending}>
                Try it
              </Button>
            </div>
          </form>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
