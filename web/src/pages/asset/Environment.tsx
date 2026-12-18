import type { Asset, Version } from "../../api";
import { count, list, sentence } from "../../lib/format";
import { Notice, Wide } from "../../ui/kit";
import { RebuildSection } from "./Rebuild";

/** What an archived software project needs in order to run again, read from its own files. */
export function EnvironmentPanel({ asset, version }: { asset: Asset; version: Version }) {
  if (!version.environment) return null;
  const { runtimes, dependencies, containers, vendored, findings } = version.environment;
  const risks = findings.filter((finding) => finding.level === "risk");
  const notes = findings.filter((finding) => finding.level === "note");
  return (
    <section className="stack">
      <p>
        Read from the project&rsquo;s own files when it was preserved. Nothing in the archive was run, so this is what
        the project says about itself.
      </p>

      {risks.length > 0 && (
        <Notice tone="warn">
          <strong>{risks.length === 1 ? "One thing" : `${count(risks.length)} things`} may stop it from running later</strong>
          <ul className="bullets">
            {risks.map((risk) => (
              <li key={risk.code + risk.message}>{risk.message}</li>
            ))}
          </ul>
        </Notice>
      )}

      {runtimes.length > 0 && (
        <div>
          <h2>Runs on</h2>
          <p>{list([...new Set(runtimes.map((runtime) => `${sentence(runtime.name)} ${runtime.version}`))])}</p>
        </div>
      )}

      {dependencies.length > 0 && (
        <div>
          <h2>Depends on</h2>
          <Wide label="What it depends on">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Package</th>
                  <th scope="col">Version</th>
                  <th scope="col">Fixed by</th>
                  <th scope="col">Declared in</th>
                </tr>
              </thead>
              <tbody>
                {dependencies.map((item) => (
                  <tr key={`${item.ecosystem}/${item.name}/${item.version}/${item.source}`}>
                    <td>
                      {item.name} <span className="quiet">({sentence(item.ecosystem)})</span>
                    </td>
                    <td>{item.version ?? <span className="quiet">Any</span>}</td>
                    <td>
                      {item.pinned ? (item.sha256.length ? "Version and checksum" : "Version only") : "Nothing, it may drift"}
                    </td>
                    <td className="mono">{item.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Wide>
        </div>
      )}

      {vendored.length > 0 && (
        <div>
          <h2>Carried inside the archive</h2>
          <ul>
            {vendored.map((file) => (
              <li key={file.path} className="mono">
                {file.path}
              </li>
            ))}
          </ul>
        </div>
      )}

      {containers.length > 0 && (
        <div>
          <h2>Container images</h2>
          <ul>
            {containers.map((container) => (
              <li key={container.path}>
                <span className="mono">{container.base_images.join(", ") || "scratch"}</span>
                <span className="quiet">
                  {" "}
                  in {container.path}, {container.pinned ? "fixed by digest" : "not fixed by digest"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <RebuildSection asset={asset} version={version} />

      {notes.length > 0 && (
        <ul className="bullets quiet">
          {notes.map((note) => (
            <li key={note.code + note.message}>{note.message}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
