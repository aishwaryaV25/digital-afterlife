import { ListBulletsIcon, MagnifyingGlassIcon, PlusIcon, SquaresFourIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { type FormEvent, type PointerEvent, useEffect, useRef, useState } from "react";

import { type Listed, type Overview, post, type Reader, type Understanding } from "../api";
import { count, date, every, bytes as inBytes, many, plainFormat } from "../lib/format";
import { filtersFrom, today } from "../lib/search";
import { about, assets, overview, PAGE, useMe } from "../live";
import { Ago, Bones, Button, Copies, Failure, Heading, Notice } from "../ui/kit";
import { Cover } from "../ui/Cover";
import { Guide } from "../ui/Guide";
import { Missing } from "../ui/Missing";
import { Understood } from "../ui/Understood";
import { ask } from "../uploads";

const PLACE = "afterlife.files";
const VIEWS = [
  [false, "Pictures", SquaresFourIcon],
  [true, "List", ListBulletsIcon],
] as const;

function wasList(): boolean {
  try {
    return localStorage.getItem(PLACE) === "list";
  } catch {
    return false;
  }
}

function keepList(list: boolean): void {
  try {
    localStorage.setItem(PLACE, list ? "list" : "pictures");
  } catch {
    // Storage is blocked. The choice lasts until the page is left.
  }
}

function headline({ assets: total, states }: Overview): string {
  if (total === 0) return "Nothing is kept here yet";
  const trouble = states.weakened + states.unreadable;
  if (trouble === 0) return total === 1 ? "Your one file is safe" : `All ${count(total)} files are safe`;
  if (states.unreadable) return `${many(states.unreadable, "file")} cannot be read right now`;
  return `${count(trouble)} of ${many(total, "file")} ${trouble === 1 ? "needs" : "need"} repair`;
}

function LastRound({ data }: { data: Overview }) {
  const round = data.last_round;
  return (
    <p className="quiet">
      Every copy is read back and checked at least once every {every(data.audit_every_seconds)}.{" "}
      {round && (
        <>
          The last round ran <Ago at={round.at} />
          {round.damaged
            ? `, found ${many(round.damaged, "damaged copy", "damaged copies")} and repaired ${count(round.repaired)}.`
            : " and found no damage."}
          {round.unanswered > 0 && ` It could not check ${many(round.unanswered, "copy", "copies")}, because a computer did not answer.`}
        </>
      )}
    </p>
  );
}

export function VaultPage() {
  const { withdrawn = false, page = 0, ...filters } = useSearch({ from: "/shell/" });
  const navigate = useNavigate({ from: "/" });
  const person = useMe();
  const summary = useQuery(overview);
  const groq = useQuery(about).data?.groq;
  const { data, error, refetch, isPlaceholderData } = useQuery(assets(filters, withdrawn, page));
  // What the box holds: the question if there was one, or else the words.
  const said = filters.asked ?? filters.q ?? "";
  const [text, setText] = useState(said);
  const [asList, setAsList] = useState(wasList);

  const question = useMutation({
    mutationFn: (asked: string) => post<Understanding>("/ask", { question: asked, today: today(), groq: groq ?? false }),
  });
  // Whoever types on has changed their mind. An answer that comes after that is for a question nobody asks any more.
  const latest = useRef("");
  latest.current = text.trim();
  const waiting = question.isPending && question.variables === text.trim();
  const reader: Reader | undefined = question.variables === filters.asked ? question.data?.reader : undefined;

  function understand(event: FormEvent) {
    event.preventDefault();
    const asked = text.trim();
    if (!asked || waiting) return;
    question.mutate(asked, {
      onSuccess: ({ words, ...found }) => {
        if (latest.current !== asked) return;
        void navigate({ search: { ...filtersFrom({ ...found, q: words.join(" "), asked }), withdrawn: withdrawn || undefined } });
      },
    });
  }

  useEffect(() => setText(said), [said]);
  useEffect(() => {
    if (text.trim() === said || waiting) return;
    const timer = setTimeout(() => {
      void navigate({ search: { withdrawn: withdrawn || undefined, q: text.trim() || undefined }, replace: true });
    }, 250);
    return () => clearTimeout(timer);
  }, [text, said, waiting, withdrawn, navigate]);

  const pages = data ? Math.ceil(data.total / PAGE) : 0;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Heading title={summary.data ? headline(summary.data) : "Files"} />
          {summary.data && <LastRound data={summary.data} />}
        </div>
        {person.role !== "reader" && (
          <Button look="primary" onClick={() => ask(true)}>
            <PlusIcon weight="bold" aria-hidden />
            Add files
          </Button>
        )}
      </div>

      {summary.data && summary.data.missing > 0 && <Missing versions={summary.data.missing} />}
      {!said && !withdrawn && page === 0 && <Guide first={data?.items[0]} />}
      <search className="toolbar">
        <form className="ask" onSubmit={understand}>
          <label className="search">
            <span className="hidden">Search the files</span>
            <MagnifyingGlassIcon size={18} aria-hidden />
            <input
              className="input"
              type="search"
              placeholder="Search, or ask: photos from last month"
              maxLength={200}
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          <Button type="submit" busy={waiting} aria-describedby={groq ? "where-questions-go" : undefined}>
            Ask
          </Button>
        </form>
        <label className="toggle">
          <input
            type="checkbox"
            checked={withdrawn}
            onChange={(event) => void navigate({ search: { ...filters, withdrawn: event.target.checked || undefined } })}
          />
          Show deleted files
        </label>
        <div className="views" role="group" aria-label="Show the files as">
          {VIEWS.map(([list, label, Icon]) => (
            <button
              key={label}
              type="button"
              aria-pressed={asList === list}
              onClick={() => {
                setAsList(list);
                keepList(list);
              }}
            >
              <Icon size={18} aria-hidden />
              <span className="word">{label}</span>
            </button>
          ))}
        </div>
      </search>
      {groq && (
        <p className="quiet small" id="where-questions-go">
          <strong>Ask</strong> sends your question to Groq, an AI company, with today’s date, your name and the names of the people
          whose files you can see. The files stay here. Searching without <strong>Ask</strong> sends it nothing.
        </p>
      )}
      {question.error && question.variables === text.trim() && <Notice tone="bad">{question.error.message}</Notice>}
      {filters.asked && !waiting && (
        <Understood
          filters={filters}
          me={person.name}
          reader={reader}
          change={(changed) => void navigate({ search: { ...changed, withdrawn: withdrawn || undefined } })}
        />
      )}

      {waiting ? (
        <>
          <p role="status">Reading your question</p>
          <Bones lines={4} />
        </>
      ) : error ? (
        <Failure error={error} retry={() => void refetch()} />
      ) : !data ? (
        <Bones lines={6} />
      ) : data.items.length === 0 ? (
        <Nothing asked={Boolean(filters.asked)} searching={Boolean(said)} withdrawn={withdrawn} canAdd={person.role !== "reader"} />
      ) : (
        <>
          {asList ? <AssetTable items={data.items} dim={isPlaceholderData} /> : <Gallery items={data.items} dim={isPlaceholderData} />}
          {pages > 1 && (
            <nav className="pager" aria-label="Pages">
              <Button
                disabled={page === 0}
                onClick={() => void navigate({ search: (old) => ({ ...old, page: page - 1 || undefined }) })}
              >
                Newer
              </Button>
              <span>
                Page {count(page + 1)} of {count(pages)}
              </span>
              <Button
                disabled={page + 1 >= pages}
                onClick={() => void navigate({ search: (old) => ({ ...old, page: page + 1 }) })}
              >
                Older
              </Button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}

function Risk({ item }: { item: Listed }) {
  const { risk } = item.latest;
  if (item.withdrawn_at || !risk || risk === "low") return null;
  return <span className={`risk ${risk}`}>{risk === "high" ? "Hard to open in future" : "May be hard to open later"}</span>;
}

/** The cover leans towards the mouse, for those who do not mind movement. */
function tilt({ currentTarget, clientX, clientY, pointerType }: PointerEvent<HTMLElement>): void {
  if (pointerType !== "mouse" || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const { left, top, width, height } = currentTarget.getBoundingClientRect();
  currentTarget.style.setProperty("--tilt-x", (((clientX - left) / width) * 2 - 1).toFixed(2));
  currentTarget.style.setProperty("--tilt-y", (((clientY - top) / height) * 2 - 1).toFixed(2));
}

function level({ currentTarget }: PointerEvent<HTMLElement>): void {
  currentTarget.style.removeProperty("--tilt-x");
  currentTarget.style.removeProperty("--tilt-y");
}

/** Each file by what is in it. */
function Gallery({ items, dim }: { items: Listed[]; dim: boolean }) {
  return (
    <ul className="gallery" aria-busy={dim}>
      {items.map((item) => (
        <li
          key={item.id}
          className={item.withdrawn_at ? "file deleted" : "file"}
          onPointerMove={tilt}
          onPointerLeave={level}
        >
          {item.withdrawn_at ? <div className="cover" aria-hidden /> : <Cover item={item} />}
          <div className="file-words">
            <Link to="/asset/$id" params={{ id: item.id }} className="title">
              {item.title}
            </Link>
            <span className="quiet small">
              {!item.withdrawn_at && `${plainFormat(item.latest.format)}, `}
              {inBytes(item.latest.size)}
              {item.versions > 1 && `, ${many(item.versions, "version")}`}
            </span>
            <Copies health={item.health} />
            <Risk item={item} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function AssetTable({ items, dim }: { items: Listed[]; dim: boolean }) {
  return (
    <table className="table assets" aria-busy={dim}>
      <thead>
        <tr>
          <th scope="col">File</th>
          <th scope="col">Kind</th>
          <th scope="col" className="number">
            Size
          </th>
          <th scope="col">Good copies</th>
          <th scope="col">Added</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.id}>
            <td>
              <Link to="/asset/$id" params={{ id: item.id }} className="title">
                {item.title}
              </Link>
              <span className="quiet small">
                {item.latest.filename}
                {item.versions > 1 && `, ${many(item.versions, "version")}`}
              </span>
            </td>
            <td>
              {item.withdrawn_at ? "" : plainFormat(item.latest.format)}
              <Risk item={item} />
            </td>
            <td className="number">{inBytes(item.latest.size)}</td>
            <td>
              <Copies health={item.health} />
            </td>
            <td>{date(item.latest.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

interface NothingProps {
  asked: boolean;
  searching: boolean;
  withdrawn: boolean;
  canAdd: boolean;
}

function Nothing({ asked, searching, withdrawn, canAdd }: NothingProps) {
  if (asked) return <p className="empty">No file fits that. Check above what was looked for, and change it if it is wrong.</p>;
  if (searching) return <p className="empty">No file matches. Try fewer words or part of the file name. If it is a question, choose Ask.</p>;
  if (withdrawn) return <p className="empty">Nothing has been deleted.</p>;
  return (
    <p className="empty">
      {canAdd
        ? "Choose Add files, or drop some anywhere on this page. You will see where each copy lands."
        : "When someone shares a file with you, it will appear here."}
    </p>
  );
}
