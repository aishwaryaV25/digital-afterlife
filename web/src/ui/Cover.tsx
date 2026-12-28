import { useQuery } from "@tanstack/react-query";
import { type CSSProperties, useEffect, useRef, useState } from "react";

import type { Listed } from "../api";
import { fetchChecked } from "../lib/content";
import { frontOf, loudness, trend } from "../lib/cover";
import { plainFormat } from "../lib/format";
import { readText } from "../lib/preview";
import { Bands } from "./Bands";

const BARS = 56;
const TYPES: Record<string, string> = { "PNG picture": "image/png", "JPEG picture": "image/jpeg", "GIF picture": "image/gif" };

/** The front of a file: the picture itself, the shape of a sound, the curve in a table, or its fingerprint. */
export function Cover({ item }: { item: Listed }) {
  const { latest } = item;
  const kind = plainFormat(latest.format);
  const front = item.health.state === "unreadable" ? "stripes" : frontOf(kind, latest.size);
  const place = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    // Only what somebody is about to see is fetched.
    const watch = new IntersectionObserver(([entry]) => entry!.isIntersecting && setNear(true), { rootMargin: "200px" });
    watch.observe(place.current!);
    return () => watch.disconnect();
  }, []);
  const { data, error } = useQuery({
    queryKey: ["cover", latest.sha256],
    queryFn: () => fetchChecked(`/assets/${item.id}/versions/${latest.number}/content`, latest.sha256),
    enabled: near && front !== "stripes",
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });

  let inside = front === "stripes" || error ? <Stripes digest={latest.sha256} /> : null;
  if (data) {
    if (front === "picture") inside = <Picture content={data} type={TYPES[kind] ?? "image/png"} digest={latest.sha256} />;
    if (front === "sound") inside = <Sound peaks={loudness(data, BARS)} digest={latest.sha256} />;
    if (front === "table") inside = <Curve line={trend(readText(data).text, 90)} digest={latest.sha256} />;
    if (front === "words") inside = <p className="cover-words">{readText(data).text.slice(0, 420)}</p>;
  }
  return (
    <div ref={place} className={`cover ${front}`} aria-hidden>
      {inside}
    </div>
  );
}

function Stripes({ digest }: { digest: string }) {
  return (
    <div className="cover-stripes">
      <Bands digest={digest} />
    </div>
  );
}

function Picture({ content, type, digest }: { content: Uint8Array<ArrayBuffer>; type: string; digest: string }) {
  const [address, setAddress] = useState<string>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const made = URL.createObjectURL(new Blob([content], { type }));
    setAddress(made);
    return () => URL.revokeObjectURL(made);
  }, [content, type]);
  if (failed) return <Stripes digest={digest} />;
  return address ? <img src={address} alt="" onError={() => setFailed(true)} /> : null;
}

function Sound({ peaks, digest }: { peaks: number[] | null; digest: string }) {
  if (!peaks) return <Stripes digest={digest} />;
  return (
    <div className="cover-sound">
      {peaks.map((peak, index) => (
        <i key={index} style={{ "--loud": peak } as CSSProperties} />
      ))}
    </div>
  );
}

function Curve({ line, digest }: { line: number[] | null; digest: string }) {
  if (!line) return <Stripes digest={digest} />;
  const points = line.map((value, index) => `${((index / (line.length - 1)) * 100).toFixed(2)},${(52 - value * 40).toFixed(2)}`).join(" ");
  return (
    <svg viewBox="0 0 100 60" preserveAspectRatio="none">
      <polygon points={`0,60 ${points} 100,60`} />
      <polyline points={points} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}
