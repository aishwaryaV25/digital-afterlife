import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";

import type { Asset, Comparison, Moved } from "../../api";
import { bytes, many, short } from "../../lib/format";
import { comparison } from "../../live";
import { Bands } from "../../ui/Bands";
import { Bones, Failure, Wide } from "../../ui/kit";

export function Compare({ asset }: { asset: Asset }) {
  const [newest, previous] = asset.versions;
  const [older, setOlder] = useState(previous!.number);
  const [newer, setNewer] = useState(newest!.number);
  const { data, error, refetch } = useQuery(comparison(asset.id, older, newer));
  return (
    <section className="stack">
      <h2>What changed</h2>
      <div className="between">
        <Pick label="From" value={older} onChange={setOlder} asset={asset} />
        <Pick label="To" value={newer} onChange={setNewer} asset={asset} />
      </div>
      {error ? (
        <Failure error={error} retry={() => void refetch()} />
      ) : data ? (
        <Difference data={data} asset={asset} />
      ) : (
        <Bones lines={4} />
      )}
    </section>
  );
}

interface PickProps {
  label: string;
  value: number;
  onChange: (value: number) => void;
  asset: Asset;
}

function Pick({ label, value, onChange, asset }: PickProps) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="input" value={value} onChange={(event) => onChange(Number(event.target.value))}>
        {asset.versions.map((version) => (
          <option key={version.number} value={version.number}>
            Version {version.number}
          </option>
        ))}
      </select>
    </div>
  );
}

function Difference({ data, asset }: { data: Comparison; asset: Asset }) {
  if (data.identical) {
    return <p>{data.old === data.new ? "Choose two different versions." : "The content is the same, bit for bit."}</p>;
  }
  const digest = (number: number) => asset.versions.find((version) => version.number === number)!.sha256;
  const { file, format, environment, files, text } = data;
  const moved = [...(environment?.runtimes ?? []), ...(environment?.dependencies ?? [])];
  return (
    <div className="stack" aria-live="polite">
      <div className="fingerprints" aria-hidden>
        {[data.old, data.new].map((number) => (
          <div key={number} className="lane">
            <Bands digest={digest(number)} />
          </div>
        ))}
      </div>
      <dl className="facts across">
        {file.size && <Was name="Size" old={bytes(file.size[0])} now={bytes(file.size[1])} />}
        {file.name && <Was name="File name" old={file.name[0]} now={file.name[1]} />}
        {format && <Was name="Format" old={format[0]} now={format[1]} />}
        {file.sha256 && <Was name="Fingerprint" old={short(file.sha256[0])} now={short(file.sha256[1])} />}
      </dl>
      {moved.length > 0 && <MovedTable rows={moved} />}
      {environment && environment.findings.gone.length > 0 && (
        <Listing title="No longer a concern" items={environment.findings.gone.map((item) => item.message)} />
      )}
      {environment && environment.findings.new.length > 0 && (
        <Listing title="New concerns" items={environment.findings.new.map((item) => item.message)} />
      )}
      {files && <FileChanges files={files} />}
      {text && <TextChanges text={text} />}
      {!files && !text && (
        <p className="quiet">These files are not text or a readable archive, so only their facts can be compared.</p>
      )}
    </div>
  );
}

function Was({ name, old, now }: { name: string; old: string; now: string }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>
        <del>
          <span className="hidden">Was </span>
          {old}
        </del>{" "}
        <ins>
          <span className="hidden">Now </span>
          {now}
        </ins>
      </dd>
    </div>
  );
}

function MovedTable({ rows }: { rows: Moved[] }) {
  return (
    <Wide label="What it needs to run">
      <table className="table">
        <caption>What it needs to run</caption>
        <thead>
          <tr>
            <th scope="col">Name</th>
            <th scope="col">Before</th>
            <th scope="col">After</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.name}>
              <td>{row.name}</td>
              <td>{row.old ?? <span className="quiet">Not needed</span>}</td>
              <td>{row.new ?? <span className="quiet">No longer needed</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Wide>
  );
}

function Listing({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <h3>{title}</h3>
      <ul className="bullets">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function FileChanges({ files }: { files: NonNullable<Comparison["files"]> }) {
  const groups = [
    { name: "Changed", items: files.changed },
    { name: "Added", items: files.added },
    { name: "Removed", items: files.removed },
  ].filter((group) => group.items.length > 0);
  return (
    <div className="stack">
      <p>
        {groups.length === 0 ? "Every file inside is the same. Only the packaging differs. " : ""}
        {many(files.unchanged, "file")} inside {files.unchanged === 1 ? "is" : "are"} unchanged.
        {files.not_listed > 0 && ` ${many(files.not_listed, "more change")} not listed.`}
      </p>
      {groups.map((group) => (
        <div key={group.name}>
          <h3>{group.name}</h3>
          <ul className="mono">
            {group.items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

const KINDS: Record<string, { className: string; said: string }> = {
  "+": { className: "added", said: "Added: " },
  "-": { className: "removed", said: "Removed: " },
  "@": { className: "place", said: "" },
};

/** "@@ -3,5 +3,5 @@" says where this part starts in the newer file, after the plus. */
const place = (header: string) => `From line ${/\+(\d+)/.exec(header)?.[1] ?? "1"}`;

function TextChanges({ text }: { text: NonNullable<Comparison["text"]> }) {
  if (text.lines.length === 0) return <p>The words are the same. Only line endings or spacing at the end differ.</p>;
  return (
    <div>
      <h3>Line by line</h3>
      <div className="diff" role="region" aria-label="Changed lines" tabIndex={0}>
        {text.lines.map((line, index) => {
          const kind = KINDS[line.kind];
          return (
            <div key={index} className={kind?.className}>
              <span aria-hidden>{line.kind === "@" ? "" : line.kind}</span>
              <span className="hidden">{kind?.said}</span>
              {line.kind === "@" ? place(line.text) : line.text || "\u00a0"}
            </div>
          );
        })}
      </div>
      {text.not_shown > 0 && <p className="quiet small">{many(text.not_shown, "more line")} not shown.</p>}
    </div>
  );
}
