import { MagnifyingGlassIcon, PlusIcon } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import type { Listed, Overview } from "../api";
import { count, date, every, bytes as inBytes, many, sentence } from "../lib/format";
import { assets, overview, PAGE, useMe } from "../live";
import { Ago, Bones, Button, Copies, Failure, Heading } from "../ui/kit";
import { Missing } from "../ui/Missing";
import { ask } from "../uploads";

function headline({ assets: total, states }: Overview): string {
  if (total === 0) return "Nothing is kept here yet";
  const trouble = states.weakened + states.unreadable;
  if (trouble === 0) return total === 1 ? "Your one asset is safe" : `All ${count(total)} assets are safe`;
  if (states.unreadable) return `${many(states.unreadable, "asset")} cannot be read right now`;
  return `${count(trouble)} of ${many(total, "asset")} ${trouble === 1 ? "needs" : "need"} repair`;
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
          {round.unanswered > 0 && ` It could not check ${many(round.unanswered, "copy", "copies")}, because a node did not answer.`}
        </>
      )}
    </p>
  );
}

export function VaultPage() {
  const { q = "", withdrawn = false, page = 0 } = useSearch({ from: "/shell/" });
  const navigate = useNavigate({ from: "/" });
  const person = useMe();
  const summary = useQuery(overview);
  const { data, error, refetch, isPlaceholderData } = useQuery(assets(q, withdrawn, page));
  const [text, setText] = useState(q);

  useEffect(() => setText(q), [q]);
  useEffect(() => {
    if (text.trim() === q) return;
    const timer = setTimeout(() => {
      void navigate({ search: { withdrawn: withdrawn || undefined, q: text.trim() || undefined }, replace: true });
    }, 250);
    return () => clearTimeout(timer);
  }, [text, q, withdrawn, navigate]);

  const pages = data ? Math.ceil(data.total / PAGE) : 0;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Heading title={summary.data ? headline(summary.data) : "Vault"} />
          {summary.data && <LastRound data={summary.data} />}
        </div>
        {person.role !== "reader" && (
          <Button look="primary" onClick={() => ask(true)}>
            <PlusIcon weight="bold" aria-hidden />
            Preserve files
          </Button>
        )}
      </div>

      {summary.data && summary.data.missing > 0 && <Missing versions={summary.data.missing} />}
      <search className="toolbar">
        <label className="search">
          <span className="hidden">Search the vault</span>
          <MagnifyingGlassIcon size={18} aria-hidden />
          <input
            className="input"
            type="search"
            placeholder="Title, file name, format or fingerprint"
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <label className="toggle">
          <input
            type="checkbox"
            checked={withdrawn}
            onChange={(event) =>
              void navigate({ search: { q: q || undefined, withdrawn: event.target.checked || undefined } })
            }
          />
          Show withdrawn
        </label>
      </search>

      {error ? (
        <Failure error={error} retry={() => void refetch()} />
      ) : !data ? (
        <Bones lines={6} />
      ) : data.items.length === 0 ? (
        <Nothing searching={Boolean(q)} withdrawn={withdrawn} canAdd={person.role !== "reader"} />
      ) : (
        <>
          <AssetTable items={data.items} dim={isPlaceholderData} />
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

function AssetTable({ items, dim }: { items: Listed[]; dim: boolean }) {
  return (
    <table className="table assets" aria-busy={dim}>
      <thead>
        <tr>
          <th scope="col">Asset</th>
          <th scope="col">Format</th>
          <th scope="col" className="number">
            Size
          </th>
          <th scope="col">Intact</th>
          <th scope="col">Preserved</th>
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
              {item.withdrawn_at ? "" : item.latest.format}
              {!item.withdrawn_at && item.latest.risk && item.latest.risk !== "low" && (
                <span className={`risk ${item.latest.risk}`}>{sentence(item.latest.risk)} format risk</span>
              )}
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

function Nothing({ searching, withdrawn, canAdd }: { searching: boolean; withdrawn: boolean; canAdd: boolean }) {
  if (searching) return <p className="empty">No asset matches. Try fewer words, or part of the file name.</p>;
  if (withdrawn) return <p className="empty">Nothing has been withdrawn.</p>;
  return (
    <p className="empty">
      {canAdd
        ? "Choose Preserve files, or drop some anywhere on this page. You will see where each copy lands."
        : "When someone shares an asset with you, it will appear here."}
    </p>
  );
}
