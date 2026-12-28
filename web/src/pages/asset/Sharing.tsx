import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { type Asset, put, type Recorded, remove } from "../../api";
import { people, refresh } from "../../live";
import { Button } from "../../ui/kit";
import { complain, tell, tellChange } from "../../ui/toast";

export function SharingPanel({ asset }: { asset: Asset }) {
  const everyone = useQuery(people).data ?? [];
  const [chosen, setChosen] = useState("");
  const shared = new Set(asset.shared_with.map((person) => person.id));
  const others = everyone.filter(
    (person) => !shared.has(person.id) && person.name !== asset.owner && person.active !== false && person.role !== "admin",
  );

  const change = useMutation({
    mutationFn: async ({ id, allow }: { id: string; allow: boolean }) => {
      const path = `/assets/${asset.id}/readers/${id}`;
      return allow ? void (await put(path)) : remove<Recorded>(path);
    },
    onSuccess: (done) => {
      setChosen("");
      refresh("assets");
      if (done) tellChange("No longer shared", done);
      else tell("Shared");
    },
    onError: complain,
  });

  return (
    <section className="stack">
      <p>
        Only {asset.owner}, the admins and the people below can see this asset. They can read and download every
        version, but not change anything.
      </p>
      {asset.shared_with.length > 0 && (
        <ul className="people">
          {asset.shared_with.map((person) => (
            <li key={person.id}>
              {person.name}
              <Button slim busy={change.isPending} onClick={() => change.mutate({ id: person.id, allow: false })}>
                Stop sharing<span className="hidden"> with {person.name}</span>
              </Button>
            </li>
          ))}
        </ul>
      )}
      {others.length > 0 ? (
        <form
          className="field"
          onSubmit={(event) => {
            event.preventDefault();
            if (chosen) change.mutate({ id: chosen, allow: true });
          }}
        >
          <label htmlFor="reader">Share with</label>
          <div className="key-row">
            <select id="reader" className="input" value={chosen} onChange={(event) => setChosen(event.target.value)}>
              <option value="">Choose someone</option>
              {others.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
            <Button type="submit" disabled={!chosen} busy={change.isPending}>
              Share
            </Button>
          </div>
        </form>
      ) : (
        <p className="quiet">Everyone here can already see it.</p>
      )}
      <p>
        Should someone get it later?{" "}
        <Link to="/pass-on" search={{ file: asset.id }}>
          Choose who gets it one day
        </Link>
      </p>
    </section>
  );
}
