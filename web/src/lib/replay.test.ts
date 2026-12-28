import { expect, test } from "vitest";

import type { LedgerEvent } from "../api";
import { replay } from "./replay";

let seq = 0;
const entry = (type: string, data: Record<string, unknown> = {}): LedgerEvent => ({
  seq: seq++, leaf: "", entry: "", at: "2026-12-28T00:00:00Z", type, actor: "", asset: "a", data,
});

test("a copy is damaged, found and made again", () => {
  const events = [
    entry("asset.created"),
    entry("version.added", { object_id: 1, nodes: ["node-1", "node-3", "node-10"] }),
    entry("drill.run", { node: "node-3", action: "corrupt" }),
    entry("fragment.damaged", { object_id: 1, node: "node-3", found: "corrupt" }),
    entry("fragment.repaired", { object_id: 1, node: "node-3", sources: ["node-1"] }),
  ];
  // Whatever order they come in.
  const { computers, moments } = replay(events.toReversed());
  expect(computers).toEqual(["node-1", "node-3", "node-10"]);
  expect(moments.map(({ held }) => held["node-3"])).toEqual([undefined, "good", "bad", "bad", "good"]);
  expect(moments.at(-1)!.made).toEqual({ from: "node-1", to: "node-3" });
});

test("a lost computer's copy moves to another one", () => {
  const { computers, moments } = replay([
    entry("version.added", { object_id: 1, nodes: ["node-1", "node-2"] }),
    entry("drill.run", { node: "node-2", action: "offline" }),
    entry("fragment.moved", { object_id: 1, node: "node-4", previous_node: "node-2", sources: ["node-1"] }),
    entry("drill.run", { node: "node-2", action: "online" }),
  ]);
  expect(computers).toEqual(["node-1", "node-2", "node-4"]);
  expect(moments[1]!.off).toEqual(["node-2"]);
  expect(moments[2]!.held).toEqual({ "node-1": "good", "node-4": "good" });
  expect(moments[3]!.off).toEqual([]);
});

test("damage to an older version does not touch the newest", () => {
  const { moments } = replay([
    entry("version.added", { object_id: 1, nodes: ["node-1"] }),
    entry("version.added", { object_id: 2, nodes: ["node-1"] }),
    entry("fragment.damaged", { object_id: 1, node: "node-1", found: "missing" }),
    entry("asset.withdrawn"),
  ]);
  expect(moments[2]!.held).toEqual({ "node-1": "good" });
  expect(moments[3]!.held).toEqual({});
});
