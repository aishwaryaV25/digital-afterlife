import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex, utf8ToBytes } from "@noble/hashes/utils.js";
import { useEffect, useState } from "react";

import { Bands } from "./Bands";
import { Button } from "./kit";

const COPIES = 5;
const REPAIR_AFTER = 2200;

function fingerprint(text: string, damagedAt?: number): string {
  const bytes = utf8ToBytes(text);
  if (damagedAt !== undefined) {
    const place = damagedAt % bytes.length;
    bytes[place] = bytes[place]! ^ 1;
  }
  return bytesToHex(sha256(bytes));
}

/** The idea of the whole system, to play with. The fingerprints are real and computed here in the browser. */
export function FiveCopies() {
  const [text, setText] = useState("Keep this safe.");
  const [damaged, setDamaged] = useState<ReadonlySet<number>>(new Set());
  const [said, setSaid] = useState("Damage a copy and see what happens.");
  const lost = damaged.size === COPIES;

  useEffect(() => {
    if (damaged.size === 0 || lost) return;
    const timer = setTimeout(() => {
      setDamaged(new Set());
      setSaid(
        damaged.size === 1
          ? "The damaged copy was replaced from one that still matched."
          : `${damaged.size} damaged copies were replaced from one that still matched.`,
      );
    }, REPAIR_AFTER);
    return () => clearTimeout(timer);
  }, [damaged, lost]);

  function damage(copy: number) {
    const next = new Set(damaged).add(copy);
    setDamaged(next);
    setSaid(
      next.size === COPIES
        ? "Every copy is damaged, so there is nothing left to repair from. More copies in more places make that unlikely."
        : `One bit of copy ${copy + 1} changed, and its whole fingerprint with it. It is being repaired.`,
    );
  }

  function restart(next: string) {
    setText(next);
    setDamaged(new Set());
    setSaid(next ? "Damage a copy and see what happens." : "Type something first.");
  }

  return (
    <figure className="five">
      <div className="field">
        <label htmlFor="five-text">Something worth keeping</label>
        <input
          id="five-text"
          className="input"
          value={text}
          maxLength={200}
          autoComplete="off"
          onChange={(event) => restart(event.target.value)}
        />
      </div>
      <ol className="five-copies">
        {Array.from({ length: COPIES }, (_, copy) => {
          const broken = damaged.has(copy);
          return (
            <li key={copy}>
              <div className={broken ? "lane broken" : "lane"}>
                {text && (
                  <Bands
                    key={broken ? "broken" : "whole"}
                    digest={fingerprint(text, broken ? copy : undefined)}
                    changed={broken}
                  />
                )}
              </div>
              <Button slim busy={broken && !lost} disabled={!text || lost} onClick={() => damage(copy)}>
                {lost ? "Lost" : broken ? "Repairing" : "Damage"}
                <span className="hidden"> copy {copy + 1}</span>
              </Button>
            </li>
          );
        })}
      </ol>
      <figcaption>
        <span role="status">{said}</span>
        {lost && (
          <Button slim onClick={() => restart(text)}>
            Start again
          </Button>
        )}
      </figcaption>
    </figure>
  );
}
