import { CalendarPlusIcon, PlusIcon, TrashIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useSearch } from "@tanstack/react-router";
import { type ReactNode, type SyntheticEvent, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, type Asked, type Plan, post, put, type Recorded, remove, type Wishes } from "../api";
import { date } from "../lib/format";
import { dayAfter, GRACE, reminder, type Rules, SILENT, span } from "../lib/handover";
import { about, asked, asset as assetQuery, assets, LISTED, mine, people, plan as planQuery, queries, refresh, useMe } from "../live";
import { Bones, Button, Confirm, Failure, Heading, Notice, StateMark } from "../ui/kit";
import { TimeTravel } from "../ui/TimeTravel";
import { complain, tell, tellChange } from "../ui/toast";

interface Option {
  id: string;
  name: string;
}

interface Row {
  key: number;
  person: string;
  /** Empty for everything. */
  asset: string;
  /** Empty for the day they are gone. */
  opens_on: string;
}

interface Draft {
  silent: number;
  grace: number;
  helpers: string[];
  needed: number;
  rows: Row[];
}

export function PassOnPage() {
  const person = useMe();
  const vault = useQuery(about).data;
  return (
    <div className="page pass-on">
      <div className="page-head">
        <div>
          <Heading title="Pass your files on" />
          <p>
            Choose who gets your files one day. As long as you sign in now and then, they stay closed. If you stop, we wait,
            and then your people can open what you left them. You can also choose a date for a file. It opens on that day.
          </p>
        </div>
      </div>
      {person.role !== "reader" ? (
        <Mine />
      ) : vault?.demo_read_only ? (
        <Example />
      ) : (
        <p className="quiet">Your account can look at files but not add any, so there is nothing of yours to pass on.</p>
      )}
      <TrustedBy />
    </div>
  );
}

// --- for the people someone trusts ----------------------------------------------------------------------

function TrustedBy() {
  const person = useMe();
  const { data } = useQuery(asked);
  const [saying, setSaying] = useState<Asked | null>(null);
  const say = useMutation({
    mutationFn: ({ who, gone }: { who: Asked; gone: boolean }) =>
      gone ? put(`/trusted-by/${who.owner.id}`, undefined, person.id) : remove(`/trusted-by/${who.owner.id}`, person.id),
    onSuccess: (_, { who, gone }) => {
      setSaying(null);
      refresh("plans");
      tell(gone ? "Thank you. It is on record" : `You took it back. ${who.owner.name} is not counted as gone by you`);
    },
    onError: complain,
  });
  if (!data?.length) return null;
  return (
    <section className="stack" aria-labelledby="trusted-title">
      <h2 id="trusted-title">People who trust you</h2>
      <ul className="trusted">
        {data.map((who) => (
          <li key={who.owner.id}>
            <div>
              <strong>{who.owner.name}</strong>
              <p>{trustText(who)}</p>
            </div>
            {who.state !== "done" &&
              (who.mine ? (
                <Button busy={say.isPending} onClick={() => say.mutate({ who, gone: false })}>
                  Take it back<span className="hidden"> about {who.owner.name}</span>
                </Button>
              ) : (
                <Button onClick={() => setSaying(who)}>
                  Say that they are gone<span className="hidden">: {who.owner.name}</span>
                </Button>
              ))}
          </li>
        ))}
      </ul>
      <Confirm
        open={saying !== null}
        onOpenChange={(open) => !open && setSaying(null)}
        title={`Is ${saying?.owner.name} gone?`}
        action="Yes, say so"
        busy={say.isPending}
        onConfirm={() => saying && say.mutate({ who: saying, gone: true })}
      >
        <p>
          Do this only if you know that they have died, or can never sign in again. {saying?.owner.name} still gets time to
          sign in and stop it.
        </p>
        <p>It is written into the history that you said this. You can take it back.</p>
      </Confirm>
    </section>
  );
}

function trustText({ state, needed, said, mine: byMe, opens_at }: Asked): string {
  if (state === "done") return "Their files have been passed on.";
  if (state === "started") return `Their files go to their people on ${date(opens_at!)}, unless they sign in before that.`;
  const count = `${said} of the ${needed} needed ${said === 1 ? "has" : "have"} said so`;
  if (byMe) return `You said that they are gone. ${count}.`;
  return `They trust you to say so if they are gone.${said > 0 ? ` ${count}.` : ""}`;
}

// --- for the owner ----------------------------------------------------------------------------------------

const today = () => new Date().toISOString().slice(0, 10);
const empty = (key: number, asset = ""): Row => ({ key, person: "", asset, opens_on: "" });

function draftOf(plan: Plan | null, file?: string): Draft {
  const rows = (plan?.gifts ?? []).map(
    (gift, key): Row => ({ key, person: gift.person.id, asset: gift.asset?.id ?? "", opens_on: gift.opens_on ?? "" }),
  );
  if (file && !rows.some(({ asset }) => asset === file)) rows.push(empty(rows.length, file));
  return {
    silent: plan?.silent_days ?? 180,
    grace: plan?.grace_days ?? 30,
    helpers: plan?.helpers.map(({ id }) => id) ?? [],
    needed: plan?.needed ?? 0,
    rows: rows.length ? rows : [empty(0)],
  };
}

const wishesOf = ({ silent, grace, helpers, needed, rows }: Draft, revision: number | null): Wishes => ({
  revision,
  silent_days: silent,
  grace_days: grace,
  needed: helpers.length ? needed : 0,
  helpers,
  gifts: rows.map(({ person, asset, opens_on }) => ({ person, asset: asset || null, opens_on: opens_on || null })),
});

function Mine() {
  const { file } = useSearch({ from: "/shell/pass-on" });
  const person = useMe();
  const { data: plan, error, refetch } = useQuery(planQuery);
  const everyone = useQuery(people).data;
  const files = useQuery(mine).data;
  // The list ends somewhere, but this file was chosen on its own page.
  const wanted = useQuery({ ...assetQuery(file ?? ""), enabled: Boolean(file), retry: false });
  const [version, setVersion] = useState(0);
  const start = () => setVersion((old) => old + 1);
  if (error) return <Failure error={error} retry={() => void refetch()} />;
  if (plan === undefined || !everyone || !files || (file && wanted.isPending)) return <Bones lines={6} />;
  const others: Option[] = everyone.filter(({ id, active }) => id !== person.id && active !== false);
  const known: Option[] = files.map(({ id, title }) => ({ id, name: title }));
  // Someone who was suspended, or a file beyond the first hundred, is still what the plan says.
  for (const one of [...(plan?.helpers ?? []), ...(plan?.gifts.map((gift) => gift.person) ?? [])]) {
    if (!others.some(({ id }) => id === one.id)) others.push({ id: one.id, name: one.name });
  }
  for (const { asset } of plan?.gifts ?? []) {
    if (asset && !known.some(({ id }) => id === asset.id)) known.push({ id: asset.id, name: asset.title });
  }
  if (others.length === 0) {
    return <Notice>There is nobody else here yet. Once an admin has added people, you can choose them here.</Notice>;
  }
  if (wanted.data?.owner === person.name && !wanted.data.withdrawn_at && !known.some(({ id }) => id === file)) {
    known.push({ id: wanted.data.id, name: wanted.data.title });
  }
  const chosen = file && known.some(({ id }) => id === file) ? file : undefined;
  if (file && !chosen) {
    // No form here. Without this file it would begin with everything, which is more than was meant.
    const unknown = wanted.error && !(wanted.error instanceof ApiError && wanted.error.status === 404);
    return (
      <>
        {plan && <Current plan={plan} faults={person.faults} />}
        {unknown ? (
          <Failure error={wanted.error} retry={() => void wanted.refetch()} />
        ) : (
          <Notice tone="warn">You cannot pass this file on. You can only do that with files that you own.</Notice>
        )}
        <div className="actions">
          <Link to="/pass-on" className="button">
            Go on without this file
          </Link>
        </div>
      </>
    );
  }
  return (
    <>
      {plan && <Current plan={plan} faults={person.faults} />}
      <Editor
        key={`${file} ${version}`}
        plan={plan}
        start={draftOf(plan, chosen)}
        others={others}
        files={known}
        more={files.length === LISTED}
        onOutdated={start}
      />
    </>
  );
}

/** What is in force, whatever is being changed below. */
function Current({ plan, faults }: { plan: Plan; faults: boolean }) {
  const person = useMe();
  // The plan that was there when they asked for it. The question must not end up being about a newer one.
  const [removing, setRemoving] = useState<number | null>(null);
  const drop = useMutation({
    mutationFn: (revision: number) => remove<Recorded>(`/plan?revision=${revision}`, person.id),
    onSuccess: (done) => {
      setRemoving(null);
      queries.setQueryData(planQuery.queryKey, null);
      refresh("plans");
      tellChange("Your plan is gone. Nothing will be passed on", done);
    },
    onError: (error) => {
      setRemoving(null);
      refresh("plans"); // It may have been changed in another window.
      complain(error);
    },
  });
  const pass = useMutation({
    mutationFn: () => post<Plan>("/plan/drill", { days: 30 }, person.id),
    onSuccess: () => refresh("plans", "assets"),
    onError: complain,
  });
  return (
    <div className="plan-now">
      <div>
        {plan.state === "done" && !plan.gave ? (
          <StateMark tone="off">The wait was over on {date(plan.done_at!)}, but there was no file left to pass on. To start over, save the plan again</StateMark>
        ) : plan.state === "done" ? (
          <StateMark tone="off">Your files went to your people on {date(plan.done_at!)}. To start over, save the plan again. To take a file back, open it and choose Sharing</StateMark>
        ) : plan.state === "started" ? (
          <StateMark tone="warn">Your files go to your people on {date(plan.opens_at!)}, unless you say that you are here</StateMark>
        ) : (
          <StateMark tone="good">Your plan is on. If you do not sign in again, the waiting time begins on {date(plan.silent_at)}</StateMark>
        )}
        {plan.missing > 0 && (
          <p className="hint">
            {plan.missing === 1 ? "One gift is for a file" : `${plan.missing} gifts are for files`} that this archive has not found
            again since it was restored. {plan.missing === 1 ? "It stays" : "They stay"} in your plan.
          </p>
        )}
      </div>
      <div className="actions">
        <Remind silent={plan.silent_days} />
        {faults && plan.state !== "done" && (
          <Button slim busy={pass.isPending} onClick={() => pass.mutate()}>
            Test: let 30 days really pass
          </Button>
        )}
        <Button slim look="plain" onClick={() => setRemoving(plan.revision)}>
          <TrashIcon size={16} aria-hidden />
          Remove the plan
        </Button>
      </div>
      <Confirm
        open={removing !== null}
        onOpenChange={(open) => !open && setRemoving(null)}
        title="Remove your plan?"
        action="Remove it"
        busy={drop.isPending}
        onConfirm={() => removing !== null && drop.mutate(removing)}
      >
        <p>Your files stay, and nobody gets them when you are gone. What was passed on already stays shared.</p>
      </Confirm>
    </div>
  );
}

/** This archive cannot send mail. A calendar can remind people instead. */
function Remind({ silent }: { silent: number }) {
  function save() {
    const text = reminder(silent, `${location.origin}/pass-on`, new Date());
    const address = URL.createObjectURL(new Blob([text], { type: "text/calendar" }));
    const link = Object.assign(document.createElement("a"), { href: address, download: "sign-in-reminder.ics" });
    link.click();
    setTimeout(() => URL.revokeObjectURL(address), 1000);
  }
  return (
    <Button slim onClick={save}>
      <CalendarPlusIcon size={16} aria-hidden />
      Remind me in my calendar
    </Button>
  );
}

interface EditorProps {
  plan: Plan | null;
  start: Draft;
  others: Option[];
  files: Option[];
  /** Whether there are more files than the list shows. */
  more?: boolean;
  /** Nothing can be saved in the demo that everyone shares. */
  example?: boolean;
  onOutdated?: () => void;
}

function Editor({ plan, start, others, files, more, example, onOutdated }: EditorProps) {
  const person = useMe();
  const [draft, setDraft] = useState(start);
  // What is being changed here, and how it looked before that. Another window may save something newer meanwhile.
  const [from, setFrom] = useState({ revision: plan?.revision ?? null, draft: start });
  const newer = plan ? from.revision === null || plan.revision > from.revision : from.revision !== null;
  const next = useRef(start.rows.length);
  const change = (some: Partial<Draft>) => setDraft((old) => ({ ...old, ...some }));
  const changeRow = (key: number, some: Partial<Row>) =>
    change({ rows: draft.rows.map((row) => (row.key === key ? { ...row, ...some } : row)) });

  const save = useMutation({
    mutationFn: (said: Draft) => put<{ revision: number } & Recorded>("/plan", wishesOf(said, from.revision), person.id),
    onSuccess: async ({ revision, recorded }, said) => {
      setFrom({ revision, draft: said });
      tellChange("Saved. Your plan is on", { recorded });
      refresh("people", "assets");
      await queries.refetchQueries({ queryKey: planQuery.queryKey });
    },
    // If it was changed in another window, this finds out how. What was entered here stays.
    onError: () => refresh("plans"),
  });
  const outdated = !example && newer && !save.isPending;
  const untouched = draft === from.draft;
  useEffect(() => {
    if (outdated && untouched) onOutdated?.();
  }, [outdated, untouched, onOutdated]);

  const rules = useMemo((): Rules => {
    const name = (list: Option[], id: string) => list.find((one) => one.id === id)?.name;
    return {
      silent_days: draft.silent,
      grace_days: draft.grace,
      gifts: draft.rows.map(({ person, asset, opens_on }) => ({
        person: name(others, person) ?? "Someone",
        what: name(files, asset) ?? null,
        opens_on: opens_on || null,
      })),
    };
  }, [draft, others, files]);

  function trust(id: string, yes: boolean) {
    const helpers = yes ? [...draft.helpers, id] : draft.helpers.filter((one) => one !== id);
    // Two rather than one, as long as there are two. One person can be wrong.
    const needed = yes ? Math.max(draft.needed, Math.min(2, helpers.length)) : Math.min(draft.needed, helpers.length);
    change({ helpers, needed });
  }

  return (
    <div className="handover">
      <TimeTravel rules={rules} needed={draft.helpers.length ? draft.needed : 0} />
      <form
        className="plan-form"
        onSubmit={(event: SyntheticEvent) => {
          event.preventDefault();
          if (!example && !save.isPending && !outdated) save.mutate(draft);
        }}
      >
        <Part number={1} title="Who gets what?">
          <ul className="gifts">
            {draft.rows.map((row, index) => (
              <Gift
                key={row.key}
                row={row}
                label={`${index + 1}`}
                others={others}
                files={files}
                onChange={(some) => changeRow(row.key, some)}
                onRemove={
                  draft.rows.length > 1 ? () => change({ rows: draft.rows.filter(({ key }) => key !== row.key) }) : undefined
                }
              />
            ))}
          </ul>
          <Button slim onClick={() => change({ rows: [...draft.rows, empty(next.current++)] })}>
            <PlusIcon size={16} aria-hidden />
            Add someone
          </Button>
          {more && <p className="hint">Only your newest {LISTED} files are listed. For another one, open it and choose Sharing.</p>}
        </Part>
        <Part number={2} title="When should we think that you are gone?">
          <Spans label="If I have not signed in for" value={draft.silent} choices={SILENT} onChange={(silent) => change({ silent })} />
          <fieldset className="field">
            <legend className="field-label">Or if people you trust say so. You can leave this empty</legend>
            <div className="trust-list">
              {others.map(({ id, name }) => (
                <label key={id} className="choice">
                  <input type="checkbox" checked={draft.helpers.includes(id)} onChange={(event) => trust(id, event.target.checked)} />
                  {name}
                </label>
              ))}
            </div>
          </fieldset>
          {draft.helpers.length > 0 && (
            <div className="field">
              <label htmlFor="needed">How many of them have to agree?</label>
              <select id="needed" className="input" value={draft.needed} onChange={(event) => change({ needed: Number(event.target.value) })}>
                {draft.helpers.map((_, index) => (
                  <option key={index} value={index + 1}>
                    {howMany(index + 1, draft.helpers.length)}
                  </option>
                ))}
              </select>
            </div>
          )}
        </Part>
        <Part number={3} title="How long should we wait after that?">
          <Spans
            label="Wait for"
            hint="If you sign in during this time, it stops, and the files stay closed. A file with a date still opens on its day."
            value={draft.grace}
            choices={GRACE}
            onChange={(grace) => change({ grace })}
          />
        </Part>
        {outdated && !untouched ? (
          <Notice tone="warn">
            Your plan has changed since you began, maybe in another window. What you entered here is not saved.{" "}
            <Button slim onClick={onOutdated}>
              Show me the new one
            </Button>
          </Notice>
        ) : (
          save.error && <Notice tone="bad">{save.error.message}</Notice>
        )}
        {example ? (
          <Notice>This is an example. Everything works, but this demo keeps nothing, so there is no save button.</Notice>
        ) : (
          <Button type="submit" look="primary" className="large" busy={save.isPending} disabled={outdated}>
            {plan ? "Save changes" : "Turn it on"}
          </Button>
        )}
        <details className="more">
          <summary>Good to know</summary>
          <ul className="bullets">
            <li>Your people can then read and download the files. They cannot change or delete them.</li>
            <li>We do not tell anyone in advance. Tell them yourself, so that they know where to look.</li>
            <li>We cannot send you emails. Let your calendar remind you to sign in.</li>
            <li>
              An admin of this archive can read every file at any time. <Link to="/seal">Lock a file with cards</Link> before
              you add it if they should not.
            </li>
            <li>Days on which the archive was switched off do not count against you.</li>
          </ul>
        </details>
      </form>
    </div>
  );
}

function howMany(needed: number, all: number): string {
  if (needed === 1) return all === 1 ? "This one person is enough" : "Any one of them is enough";
  if (needed === all) return needed === 2 ? "Both" : `All ${needed}`;
  return `Any ${needed} of them`;
}

function Part({ number, title, children }: { number: number; title: string; children: ReactNode }) {
  return (
    <section className="plan-part" aria-labelledby={`part-${number}`}>
      <h2 id={`part-${number}`}>
        <span className="plan-number" aria-hidden>
          {number}
        </span>
        {title}
      </h2>
      {children}
    </section>
  );
}

interface SpansProps {
  label: string;
  hint?: string;
  value: number;
  choices: number[];
  onChange: (days: number) => void;
}

function Spans({ label, hint, value, choices, onChange }: SpansProps) {
  const all = choices.includes(value) ? choices : [...choices, value].sort((a, b) => a - b);
  const id = `span-${choices[0]}`;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="input" value={value} onChange={(event) => onChange(Number(event.target.value))}>
        {all.map((days) => (
          <option key={days} value={days}>
            {span(days)}
          </option>
        ))}
      </select>
      {hint && <p className="hint">{hint}</p>}
    </div>
  );
}

interface GiftProps {
  row: Row;
  label: string;
  others: Option[];
  files: Option[];
  onChange: (some: Partial<Row>) => void;
  onRemove: (() => void) | undefined;
}

function Gift({ row, label, others, files, onChange, onRemove }: GiftProps) {
  const [dated, setDated] = useState(row.opens_on !== "");
  const name = (what: string) => `${what}, gift ${label}`;
  return (
    <li>
      <select
        className="input"
        aria-label={name("Who")}
        required
        value={row.person}
        onChange={(event) => onChange({ person: event.target.value })}
      >
        <option value="">Choose someone</option>
        {others.map((one) => (
          <option key={one.id} value={one.id}>
            {one.name}
          </option>
        ))}
      </select>
      <select
        className="input"
        aria-label={name("What")}
        value={row.asset}
        onChange={(event) => {
          if (!event.target.value) setDated(false);
          onChange({ asset: event.target.value, ...(!event.target.value && { opens_on: "" }) });
        }}
      >
        <option value="">gets everything I have</option>
        {files.map((one) => (
          <option key={one.id} value={one.id}>
            gets “{one.name}”
          </option>
        ))}
      </select>
      <select
        className="input"
        aria-label={name("When")}
        value={dated ? "date" : "gone"}
        onChange={(event) => {
          setDated(event.target.value === "date");
          onChange({ opens_on: "" });
        }}
      >
        <option value="gone">when I am gone</option>
        <option value="date" disabled={!row.asset}>
          {row.asset ? "on a date" : "on a date (choose one file first)"}
        </option>
      </select>
      {dated && (
        <input
          type="date"
          className="input"
          aria-label={name("Date")}
          required
          min={dayAfter(new Date(), 1).toISOString().slice(0, 10)}
          value={row.opens_on}
          onChange={(event) => onChange({ opens_on: event.target.value })}
        />
      )}
      {onRemove && (
        <Button slim look="plain" onClick={onRemove}>
          <TrashIcon size={16} aria-hidden />
          Remove<span className="hidden"> gift {label}</span>
        </Button>
      )}
    </li>
  );
}

// --- for visitors of a demo that keeps nothing --------------------------------------------------------------

const FAMILY: Option[] = [
  { id: "maya", name: "Maya, my daughter" },
  { id: "tom", name: "Tom, my brother" },
  { id: "ines", name: "Ines, my friend" },
];

function Example() {
  const files = useQuery(assets({}, false, 0)).data?.items.map(({ id, title }) => ({ id, name: title }));
  if (!files) return <Bones lines={6} />;
  const birthday = `${Number(today().slice(0, 4)) + 5}-06-01`;
  const start: Draft = {
    silent: 180,
    grace: 30,
    helpers: ["tom", "ines"],
    needed: 2,
    rows: [
      { key: 0, person: "maya", asset: "", opens_on: "" },
      { key: 1, person: "tom", asset: files[0]?.id ?? "", opens_on: "" },
      { key: 2, person: "ines", asset: files.at(-1)?.id ?? "", opens_on: files.length ? birthday : "" },
    ],
  };
  return <Editor plan={null} start={start} others={FAMILY} files={files} example />;
}
