import { Link } from "@tanstack/react-router";

import type { Asset } from "../../api";
import { bytes, dateTime } from "../../lib/format";
import { Copies, Wide } from "../../ui/kit";
import { Compare } from "./Compare";

export function VersionsPanel({ asset, shown }: { asset: Asset; shown: number }) {
  const latest = asset.versions[0]!.number;
  return (
    <section className="stack">
      <p className="quiet">
        Each version keeps its own original. Adding one never changes or replaces those before it.
      </p>
      <Wide label="Versions">
        <table className="table stacks">
          <thead>
            <tr>
              <th scope="col">Version</th>
              <th scope="col">What changed</th>
              <th scope="col" className="number">
                Size
              </th>
              <th scope="col">Intact</th>
              <th scope="col">
                <span className="hidden">Download</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {asset.versions.map((version) => (
              <tr key={version.number} aria-current={version.number === shown || undefined}>
                <td>
                  <Link
                    from="/asset/$id"
                    to="."
                    search={{ version: version.number === latest ? undefined : version.number }}
                    className="title"
                  >
                    Version {version.number}
                  </Link>
                  <span className="quiet small">
                    {dateTime(version.created_at)} by {version.created_by}
                  </span>
                </td>
                <td>{version.note || <span className="quiet">{version.number === 1 ? "First version" : "No note"}</span>}</td>
                <td className="number" data-label="Size">
                  <span>{bytes(version.size)}</span>
                </td>
                <td data-label="Intact">
                  <Copies health={version.health} />
                </td>
                <td>
                  <a href={`/api/assets/${asset.id}/versions/${version.number}/content`} download>
                    Download
                    <span className="hidden"> version {version.number}</span>
                  </a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Wide>
      {asset.versions.length > 1 && <Compare asset={asset} />}
    </section>
  );
}
