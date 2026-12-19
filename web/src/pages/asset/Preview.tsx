import { DownloadSimpleIcon, SealCheckIcon } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { lazy, type ReactNode, Suspense, useEffect, useState } from "react";

import { type Asset, getBytes, type Version } from "../../api";
import { bytes as inBytes } from "../../lib/format";
import { type Kind, kindOf, MOST_BYTES, readRows, readText } from "../../lib/preview";
import { fingerprint } from "../../lib/proof";
import { Bones, Code, Failure, Notice, Wide } from "../../ui/kit";

// Large, and needed by few.
const Pages = lazy(() => import("./Pages"));
const ROWS = 200;

async function fetchChecked(path: string, sha256: string): Promise<Uint8Array<ArrayBuffer>> {
  const content = await getBytes(path);
  if ((await fingerprint(new Blob([content]))) !== sha256) {
    throw new Error("What arrived here does not match the fingerprint of this file, so it is not shown.");
  }
  return content;
}

export function PreviewPanel({ asset, version }: { asset: Asset; version: Version }) {
  const type = version.format?.media_type || version.media_type;
  const kind = kindOf(type) ?? kindOf(version.media_type);
  const path = `/assets/${asset.id}/versions/${version.number}/content`;
  const fits = version.size <= MOST_BYTES;
  const { data, error, refetch } = useQuery({
    queryKey: ["content", version.sha256, path],
    queryFn: () => fetchChecked(path, version.sha256),
    enabled: kind !== null && fits,
    staleTime: Number.POSITIVE_INFINITY,
    // A file can be large. Do not keep it once the tab is closed.
    gcTime: 0,
    retry: false,
  });

  if (!kind || !fits) {
    return (
      <div className="empty">
        <p>
          {kind
            ? `This file is ${inBytes(version.size)}, which is too large to show here.`
            : "Browsers cannot show this kind of file."}{" "}
          Download it to open it in a program that can.
        </p>
        <a className="button" href={`/api${path}`} download>
          <DownloadSimpleIcon size={18} aria-hidden />
          Download
        </a>
      </div>
    );
  }
  if (error) return <Failure error={error} retry={() => void refetch()} />;
  if (!data) return <Bones lines={6} />;
  return (
    <section className="stack">
      <p className="state good">
        <SealCheckIcon size={18} weight="fill" aria-hidden />
        Your browser took the fingerprint of what arrived, and it matches.
      </p>
      <Shown kind={kind} type={type} content={data} name={version.filename} />
    </section>
  );
}

interface ShownProps {
  kind: Kind;
  type: string;
  content: Uint8Array<ArrayBuffer>;
  name: string;
}

function Shown({ kind, type, content, name }: ShownProps) {
  if (kind === "pdf") {
    return (
      <Suspense fallback={<Bones lines={6} />}>
        <Pages content={content} name={name} />
      </Suspense>
    );
  }
  if (kind === "text" || kind === "table") return <Words asTable={kind === "table"} content={content} name={name} />;
  return <Media kind={kind} type={type} content={content} name={name} />;
}

function Media({ kind, type, content, name }: ShownProps) {
  const [address, setAddress] = useState<string>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const made = URL.createObjectURL(new Blob([content], { type }));
    setAddress(made);
    return () => URL.revokeObjectURL(made);
  }, [content, type]);
  if (failed) return <Notice tone="warn">The file is intact, but this browser cannot show it. Download it to open it elsewhere.</Notice>;
  if (!address) return null;
  const common = { src: address, onError: () => setFailed(true), "aria-label": name };
  // An SVG shown as a picture runs no scripts and loads nothing from elsewhere.
  if (kind === "image") return <img className="preview" alt={name} src={address} onError={() => setFailed(true)} />;
  return kind === "audio" ? <audio controls {...common} /> : <video className="preview" controls {...common} />;
}

function Words({ asTable, content, name }: { asTable: boolean; content: Uint8Array<ArrayBuffer>; name: string }) {
  const { text, cut } = readText(content);
  const table = asTable ? readRows(text, ROWS + 1) : null;
  const [head, ...rows] = table?.rows ?? [];
  let shown: ReactNode = <Code label={name}>{text}</Code>;
  if (head && rows.length && head.length > 1) {
    shown = (
      <Wide label={name}>
        <table className="table sheet">
          <thead>
            <tr>
              {head.map((cell, index) => (
                <th key={index} scope="col">
                  {cell}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index}>
                {row.map((cell, column) => (
                  <td key={column}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </Wide>
    );
  }
  return (
    <>
      {shown}
      {(cut || table?.cut) && <p className="quiet small">Only the beginning is shown. The download has all of it.</p>}
    </>
  );
}
