import { SparkleIcon } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import type { FormEvent } from "react";

import type { Reader } from "../api";
import { type Filters, filtersFrom, inWords, KINDS } from "../lib/search";
import { owners } from "../live";
import { Button } from "./kit";

interface UnderstoodProps {
  filters: Filters;
  me: string;
  /** Unknown after the page was loaded again. */
  reader: Reader | undefined;
  change: (filters: Filters) => void;
}

const READ_BY: Record<Reader, string> = {
  model: "A small AI model of this vault read your question. It can be wrong.",
  rules: "Simple rules for English read your question. They can be wrong.",
};

/** What a question was taken to mean, and a way to put it right. */
export function Understood({ filters, me, reader, change }: UnderstoodProps) {
  const seen = useQuery(owners).data ?? [];
  const { q, kind, by, since, until, asked } = filters;
  const people = by && !seen.includes(by) ? [...seen, by] : seen;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    change({ ...filtersFrom(Object.fromEntries(new FormData(event.currentTarget))), ...(asked && { asked }) });
  }

  return (
    <section className="understood" aria-label="What is looked for">
      <p role="status">
        <SparkleIcon size={18} weight="fill" aria-hidden />
        <strong>{inWords(filters, me)}</strong>
      </p>
      {reader && <p className="quiet small">{READ_BY[reader]}</p>}
      <details>
        <summary>Not what you meant? Change it</summary>
        {/* Filled in anew whenever the search changes, and otherwise left to whoever is typing. */}
        <form key={JSON.stringify(filters)} onSubmit={submit}>
          <label>
            Words
            <input className="input" type="text" name="q" defaultValue={q} maxLength={200} />
          </label>
          <label>
            Kind
            <select className="input" name="kind" defaultValue={kind ?? ""}>
              <option value="">Any</option>
              {Object.entries(KINDS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            From
            <select className="input" name="by" defaultValue={by ?? ""} key={people.length}>
              <option value="">Anyone</option>
              {people.map((name) => (
                <option key={name} value={name}>
                  {name === me ? "You" : name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Added from
            <input className="input" type="date" name="since" defaultValue={since} />
          </label>
          <label>
            Up to
            <input className="input" type="date" name="until" defaultValue={until} />
          </label>
          <Button type="submit">Search</Button>
        </form>
      </details>
    </section>
  );
}
