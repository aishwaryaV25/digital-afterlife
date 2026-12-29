import { Menu } from "@base-ui/react/menu";
import { ArrowsClockwiseIcon, DotsThreeIcon, WrenchIcon } from "@phosphor-icons/react";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { type Asset, type Copy, type Finding, post, type Version } from "../../api";
import { bytes, computer, computers, list, many, sentence, short } from "../../lib/format";
import { queries, refresh, useMe } from "../../live";
import { Bands } from "../../ui/Bands";
import { Ago, Button, StateMark } from "../../ui/kit";
import { complain, tell } from "../../ui/toast";

/** How long a check's result stays on screen before the live state, which may already be repaired, returns. */
const HOLD_MS = 5000;

interface Shown {
  copy: Copy;
  outcome: "intact" | "corrupt" | "missing" | "unreachable" | "pending";
  found: string | null;
  /** The check found damage, and the vault has put it right since. */
  healed: boolean;
}

interface Checked {
  findings: Finding[];
  /** Whether the copies shown beside them were fetched after the check. */
  current: boolean;
}

function merge(copies: Copy[], checked: Checked | null): Shown[] {
  return copies.map((copy) => {
    const live = copy.reachable ? copy.state : "unreachable";
    const finding = checked?.findings.find((item) => item.position === copy.position && item.node === copy.node);
    if (!finding) return { copy, outcome: live, found: live === "corrupt" ? copy.found_sha256 : null, healed: false };
    // A node that did not answer may simply be back. Only damage can have been repaired.
    const damaged = finding.outcome === "corrupt" || finding.outcome === "missing";
    const healed = checked!.current && damaged && live === "intact";
    return { copy, outcome: finding.outcome, found: finding.actual, healed };
  });
}

function verdict(shown: Shown[], k: number): string {
  const bad = shown.filter((item) => item.outcome !== "intact");
  if (bad.length === 0) return k === 1 ? "Every copy matches the original." : "Every piece matches its record.";
  const was = bad.every((item) => item.healed);
  const words = {
    corrupt: was ? "did not match" : "does not match",
    missing: was ? "was missing" : "is missing",
    pending: "is being written",
  };
  const parts = bad.map(({ copy, outcome }) =>
    outcome === "unreachable" ? `${computer(copy.node)} is not answering` : `the one on ${computer(copy.node)} ${words[outcome as "corrupt"]}`,
  );
  if (was) return `${sentence(list(parts))}. The vault has already put that right.`;
  const good = shown.length - bad.length;
  const readable = good >= k ? "The file can still be read in full." : "What is left here is not enough to read the file.";
  return `${sentence(list(parts))}. ${readable}`;
}

export function CopiesPanel({ asset, version }: { asset: Asset; version: Version }) {
  const person = useMe();
  const { k, n } = asset.policy;
  const [checked, setChecked] = useState<Checked | null>(null);
  const path = `/assets/${asset.id}/versions/${version.number}`;

  useEffect(() => {
    if (!checked?.current) return;
    const timer = setTimeout(() => setChecked(null), HOLD_MS);
    return () => clearTimeout(timer);
  }, [checked]);

  const verify = useMutation({
    mutationFn: () => post<{ findings: Finding[] }>(`${path}/verify`),
    onSuccess: async ({ findings }) => {
      setChecked({ findings, current: false });
      refresh("assets");
      await queries.refetchQueries({ queryKey: ["asset", asset.id] });
      setChecked({ findings, current: true });
    },
    onError: complain,
  });
  const repair = useMutation({
    mutationFn: () => post<{ restored: { node: string }[]; waiting: number[] }>(`${path}/repair`),
    onSuccess: ({ restored, waiting }) => {
      setChecked(null);
      refresh("assets");
      if (restored.length) tell("Repaired", `Restored on ${computers(restored.map((item) => item.node))}.`);
      else if (waiting.length) tell("Nothing to repair yet", "The missing copies are on computers that do not answer.");
      else tell("Nothing to repair", "Every copy is already intact.");
    },
    onError: complain,
  });

  const shown = merge(version.copies, checked);
  const broken = shown.some((item) => !item.healed && (item.outcome === "corrupt" || item.outcome === "missing"));
  return (
    <section>
      <div className="panel-head">
        <p aria-live="polite">{verdict(shown, k)}</p>
        <div className="actions">
          {asset.can_manage && person.role !== "reader" && broken && (
            <Button busy={repair.isPending} onClick={() => repair.mutate()}>
              {!repair.isPending && <WrenchIcon size={18} aria-hidden />}
              Repair now
            </Button>
          )}
          <Button busy={verify.isPending} onClick={() => verify.mutate()}>
            {!verify.isPending && <ArrowsClockwiseIcon size={18} aria-hidden />}
            Check every {k === 1 ? "copy" : "piece"}
          </Button>
        </div>
      </div>

      <ul className="copies">
        {shown.map((item) => (
          <CopyRow
            key={item.copy.position}
            item={item}
            justChecked={Boolean(checked)}
            drill={person.faults ? { asset: asset.id, version: version.number } : null}
          />
        ))}
      </ul>

      {version.stored && <Kept size={version.size} stored={version.stored} />}
      <p className="quiet small">
        {k === 1
          ? `Each row is a fingerprint taken from what that computer holds. Copies of one file have the same fingerprint, so the rows should look the same.`
          : `This file is cut into ${k} pieces with ${many(n - k, "extra piece")} computed from them. Any ${k} rebuild it. The pieces differ, so their fingerprints do too. A piece that changes shows what it should have been above what it is.`}
      </p>
    </section>
  );
}

function Kept({ size, stored }: { size: number; stored: NonNullable<Version["stored"]> }) {
  const smaller = stored.size < size * 0.95;
  const since = stored.since ? `version ${stored.since}` : "an earlier version";
  return (
    <p className="small">
      {stored.only_changes
        ? `Only what changed since ${since} is stored: ${bytes(stored.size)} instead of ${bytes(size)}. The two are checked and repaired together.`
        : smaller
          ? `This file is stored in ${bytes(stored.size)} instead of ${bytes(size)}, without losing anything.`
          : "This file does not get smaller, so it is stored at its full size."}
      {stored.encrypted && " It is encrypted."}
    </p>
  );
}

interface RowProps {
  item: Shown;
  justChecked: boolean;
  drill: { asset: string; version: number } | null;
}

function CopyRow({ item: { copy, outcome, found }, justChecked, drill }: RowProps) {
  return (
    <li className="copy">
      <div className="copy-where">
        <strong>{sentence(computer(copy.node))}</strong>
        <span className="quiet small">{copy.zone ?? "No longer configured"}</span>
      </div>
      <div className={`lane ${outcome}`}>
        {outcome === "corrupt" ? (
          <>
            <Bands digest={copy.sha256} />
            {found && <Bands key={found} digest={found} changed />}
          </>
        ) : outcome === "intact" ? (
          <Bands digest={copy.sha256} />
        ) : (
          <span>{{ missing: "Nothing here", unreachable: "No answer", pending: "Being written" }[outcome]}</span>
        )}
      </div>
      <div className="copy-state">
        <Verdict outcome={outcome} />
        <span className="quiet small">
          {outcome === "corrupt" && found ? (
            <>
              Found <span className="mono">{short(found)}</span>
            </>
          ) : justChecked ? (
            "Checked just now"
          ) : copy.checked_at ? (
            <>
              Checked <Ago at={copy.checked_at} />
            </>
          ) : (
            "Not checked yet"
          )}
        </span>
      </div>
      {drill && <DrillMenu node={copy.node} disabled={outcome !== "intact"} {...drill} />}
    </li>
  );
}

function Verdict({ outcome }: { outcome: Shown["outcome"] }) {
  switch (outcome) {
    case "intact":
      return <StateMark tone="good">Intact</StateMark>;
    case "corrupt":
      return <StateMark tone="warn">Damaged</StateMark>;
    case "missing":
      return <StateMark tone="bad">Missing</StateMark>;
    case "unreachable":
      return <StateMark tone="off">Unreachable</StateMark>;
    default:
      return <StateMark tone="off">Being written</StateMark>;
  }
}

function DrillMenu({ node, asset, version, disabled }: { node: string; asset: string; version: number; disabled: boolean }) {
  const drill = useMutation({
    mutationFn: (action: "corrupt" | "delete") => post(`/nodes/${node}/drill`, { action, asset, version }),
    onSuccess: (_, action) => {
      tell(
        action === "corrupt" ? `One bit changed on ${computer(node)}` : `Copy deleted from ${computer(node)}`,
        "The vault has not been told. Check every copy, or wait for the next round to find it.",
      );
    },
    onError: complain,
  });
  return (
    <Menu.Root>
      <Menu.Trigger className="button plain square slim" aria-label={`Practise damage on ${computer(node)}`} disabled={disabled}>
        <DotsThreeIcon size={20} weight="bold" aria-hidden />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner sideOffset={4} align="end">
          <Menu.Popup className="popup">
            <Menu.Group>
              <Menu.GroupLabel className="popup-label">Test on {computer(node)}</Menu.GroupLabel>
              <Menu.Item className="item" onClick={() => drill.mutate("corrupt")}>
                Change one bit of this copy
              </Menu.Item>
              <Menu.Item className="item danger" onClick={() => drill.mutate("delete")}>
                Delete this copy
              </Menu.Item>
            </Menu.Group>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}
