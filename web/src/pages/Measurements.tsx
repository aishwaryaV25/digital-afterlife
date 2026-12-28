import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";

import type { Measurements, Timing } from "../api";
import { dateTime, duration, many } from "../lib/format";
import { measurements } from "../live";
import { Bones, Code, Failure, Heading, Tip, Wide } from "../ui/kit";

type Policy = Measurements["policies"][number];
type Metric = "store_ms" | "read_ms" | "repair_missing_ms" | "repair_corrupt_ms";

const METRICS: { id: Metric; name: string }[] = [
  { id: "store_ms", name: "Store a file" },
  { id: "read_ms", name: "Read it back" },
  { id: "repair_missing_ms", name: "Replace a missing copy" },
  { id: "repair_corrupt_ms", name: "Replace a damaged copy" },
];

const times = (value: number) => `${Number.isInteger(value) ? value : value.toFixed(2)} times`;

/** The measured overhead of the largest file, where a few spare bytes no longer matter. */
function overhead(policy: Policy): number {
  const all = Object.values(policy.sizes);
  return all.reduce((largest, item) => (item.size > largest.size ? item : largest)).overhead;
}

function headline({ policies }: Measurements): string {
  const coded = policies.find((policy) => policy.k > 1);
  const match = coded && policies.find((policy) => policy.k === 1 && policy.survival.survived === coded.survival.survived);
  if (!coded || !match) return "What each way of storing costs";
  const saved = Math.round((1 - overhead(coded) / overhead(match)) * 100);
  return `Pieces survive as much as ${match.label.toLowerCase()}, in ${saved}% less space`;
}

export function MeasurementsPage() {
  const { data, error, refetch } = useQuery(measurements);
  if (error) {
    return (
      <div className="page">
        <Heading title="Measurements" />
        <Failure error={error} retry={() => void refetch()} />
      </div>
    );
  }
  if (data === undefined) {
    return (
      <div className="page">
        <Bones lines={8} />
      </div>
    );
  }
  if (data === null) {
    return (
      <div className="page">
        <Heading title="Nothing measured yet" />
        <p>Run this where the vault is installed. It takes about a minute, and the results appear here.</p>
        <Code label="Command">afterlife bench</Code>
      </div>
    );
  }
  return (
    <div className="page measurements">
      <div className="page-head">
        <div>
          <Heading title={headline(data)} />
          <p className="quiet">
            Measured {dateTime(data.measured_at)} on {data.machine.system} with {many(data.machine.processors, "processor")}.
            All {data.nodes} computers ran on that one computer, so these times leave out any real network.
          </p>
        </div>
      </div>
      <Space policies={data.policies} />
      <Survival policies={data.policies} nodes={data.nodes} />
      <Timings data={data} />
    </div>
  );
}

function Space({ policies }: { policies: Policy[] }) {
  const most = Math.max(...policies.map(overhead));
  return (
    <section>
      <h2>Space taken, compared with the file itself</h2>
      <dl className="bars">
        {policies.map((policy) => (
          <div key={policy.id}>
            <dt>{policy.label}</dt>
            <dd>
              <i aria-hidden style={{ width: `${(overhead(policy) / most) * 100}%` }} />
              <span>{times(overhead(policy))}</span>
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Survival({ policies, nodes }: { policies: Policy[]; nodes: number }) {
  const losses = Array.from({ length: nodes }, (_, index) => index + 1);
  return (
    <section>
      <h2>Reading a 1 MB file while computers are lost one by one</h2>
      <Wide label="Reading while computers are lost">
        <table className="table survival">
          <thead>
            <tr>
              <th scope="col">Stored as</th>
              {losses.map((lost) => (
                <th key={lost} scope="col">
                  {lost} lost
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {policies.map((policy) => (
              <tr key={policy.id}>
                <th scope="row">{policy.label}</th>
                {losses.map((lost) => {
                  const step = policy.survival.steps.find((item) => item.lost === lost);
                  // Once a file cannot be read, losing more nodes does not bring it back.
                  const read = step?.read_ms ?? null;
                  return (
                    <td key={lost}>
                      <span className={read === null ? "cell gone" : "cell"}>
                        {read === null ? "Not readable" : duration(read)}
                      </span>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </Wide>
    </section>
  );
}

function niceStep(largest: number): number {
  const rough = largest / 3;
  const power = 10 ** Math.floor(Math.log10(rough));
  return ([1, 2, 5, 10].find((step) => step * power >= rough) ?? 10) * power;
}

function Timings({ data }: { data: Measurements }) {
  const [metric, setMetric] = useState<Metric>("read_ms");
  const id = useId();
  const sizes = Object.keys(data.policies[0]?.sizes ?? {});
  return (
    <section>
      <div className="panel-head">
        <div>
          <h2>Time taken</h2>
          <p className="quiet">
            The dot is the middle of {data.repeats} runs, and the line reaches from the fastest to the slowest. Each size
            has its own scale.
          </p>
        </div>
        <div className="field">
          <label htmlFor={id}>To do what</label>
          <select id={id} className="input" value={metric} onChange={(event) => setMetric(event.target.value as Metric)}>
            {METRICS.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="plots">
        {sizes.map((size) => (
          <Plot key={size} size={size} metric={metric} policies={data.policies} />
        ))}
      </div>
      <details className="more">
        <summary>All the numbers</summary>
        <Numbers policies={data.policies} sizes={sizes} />
      </details>
    </section>
  );
}

function Plot({ size, metric, policies }: { size: string; metric: Metric; policies: Policy[] }) {
  const rows = policies.flatMap((policy) => {
    const timing = policy.sizes[size]?.[metric];
    return timing ? [{ policy, timing }] : [];
  });
  const step = niceStep(Math.max(...rows.map(({ timing }) => timing.high), 1));
  const top = Math.ceil(Math.max(...rows.map(({ timing }) => timing.high), 1) / step) * step;
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, index) => index * step);
  const at = (value: number) => `${(value / top) * 100}%`;
  return (
    <figure className="plot">
      <figcaption>{size} file</figcaption>
      <div className="plot-rows">
        {rows.map(({ policy, timing }) => (
          <div key={policy.id} className="plot-row">
            <span>{policy.label}</span>
            <Tip text={said(timing)}>
              <button type="button" className="track" aria-label={`${policy.label}: ${said(timing)}`}>
                {ticks.map((tick) => (
                  <i key={tick} className="grid" style={{ left: at(tick) }} />
                ))}
                <i className="range" style={{ left: at(timing.low), width: at(timing.high - timing.low) }} />
                <i className="dot" style={{ left: at(timing.median) }} />
              </button>
            </Tip>
          </div>
        ))}
        <div className="plot-row axis" aria-hidden>
          <span />
          <span className="track">
            {ticks.map((tick) => (
              <span key={tick} style={{ left: at(tick) }}>
                {tick === top ? `${tick.toLocaleString("en")} ms` : tick.toLocaleString("en")}
              </span>
            ))}
          </span>
        </div>
      </div>
    </figure>
  );
}

const said = ({ median, low, high }: Timing) =>
  `${duration(median)}, between ${duration(low)} and ${duration(high)}`;

function Numbers({ policies, sizes }: { policies: Policy[]; sizes: string[] }) {
  return (
    <Wide label="All the numbers">
      <table className="table">
        <thead>
          <tr>
            <th scope="col">Stored as</th>
            <th scope="col">File</th>
            {METRICS.map((metric) => (
              <th key={metric.id} scope="col">
                {metric.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {policies.flatMap((policy) =>
            sizes.map((size) => {
              const row = policy.sizes[size];
              return (
                row && (
                  <tr key={policy.id + size}>
                    <th scope="row">{policy.label}</th>
                    <td>{size}</td>
                    {METRICS.map((metric) => (
                      <td key={metric.id}>
                        {duration(row[metric.id].median)}
                        <span className="quiet small block">
                          {duration(row[metric.id].low)} to {duration(row[metric.id].high)}
                        </span>
                      </td>
                    ))}
                  </tr>
                )
              );
            }),
          )}
        </tbody>
      </table>
    </Wide>
  );
}
