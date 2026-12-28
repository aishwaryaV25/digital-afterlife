import { FlameIcon, ImageIcon, ScrollIcon } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import type { Listed } from "../api";
import { about } from "../live";
import { Button } from "./kit";

const PLACE = "afterlife.guide";

function wasHidden(): boolean {
  try {
    return localStorage.getItem(PLACE) === "hidden";
  } catch {
    return false;
  }
}

/** Where to start, for someone who opens the demonstration for the first time. */
export function Guide({ first }: { first: Listed | undefined }) {
  const vault = useQuery(about).data;
  const [hidden, setHidden] = useState(wasHidden);
  if (!vault?.demo || !first || hidden) return null;

  function hide() {
    setHidden(true);
    try {
      localStorage.setItem(PLACE, "hidden");
    } catch {
      // Storage is blocked. It comes back with the next visit.
    }
  }

  return (
    <section className="guide" aria-labelledby="guide-title">
      <div className="guide-head">
        <div>
          <h2 id="guide-title">New here? Try these three</h2>
          <p>
            {vault.demo_read_only
              ? "These are made-up sample files. Look at anything you like. You cannot break it."
              : "These are made-up sample files, so break things freely."}{" "}
            <Link to="/welcome" hash="video">
              Watch the one-minute video
            </Link>
          </p>
        </div>
        <Button look="plain" slim onClick={hide}>
          Hide this
        </Button>
      </div>
      <ol>
        <li>
          <Link to="/asset/$id" params={{ id: first.id }}>
            <ImageIcon size={28} aria-hidden />
            Open a file
          </Link>
          <p>See what is inside, and every place it is kept.</p>
        </li>
        <li>
          <Link to="/map">
            <FlameIcon size={28} aria-hidden />
            Break a computer
          </Link>
          <p>Only pretend. See which files would survive.</p>
        </li>
        <li>
          <Link to="/ledger">
            <ScrollIcon size={28} aria-hidden />
            Check the history
          </Link>
          <p>Your browser proves that nobody changed the past.</p>
        </li>
      </ol>
    </section>
  );
}
