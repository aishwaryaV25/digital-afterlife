/** Small parts used on every page. */

import { AlertDialog } from "@base-ui/react/alert-dialog";
import { Tooltip } from "@base-ui/react/tooltip";
import {
  CheckCircleIcon,
  CircleNotchIcon,
  InfoIcon,
  MinusCircleIcon,
  WarningCircleIcon,
  WarningIcon,
} from "@phosphor-icons/react";
import { type ComponentProps, type ReactElement, type ReactNode, useEffect, useRef, useState } from "react";

import type { Health } from "../api";
import { ApiError } from "../api";
import type { Tone } from "../lib/events";
import { ago, dateTime, healthText, TONE } from "../lib/format";

interface ButtonProps extends ComponentProps<"button"> {
  look?: "primary" | "danger" | "plain";
  slim?: boolean;
  square?: boolean;
  busy?: boolean;
}

export function Button({ look, slim, square, busy, className, children, onClick, ...rest }: ButtonProps) {
  const classes = ["button", look, slim && "slim", square && "square", className].filter(Boolean).join(" ");
  return (
    <button
      type="button"
      className={classes}
      aria-busy={busy || undefined}
      // Stays focusable while busy, so the keyboard does not lose its place.
      onClick={busy ? undefined : onClick}
      {...rest}
    >
      {busy && <CircleNotchIcon className="spin" aria-hidden />}
      {children}
    </button>
  );
}

const ICONS = { good: CheckCircleIcon, warn: WarningIcon, bad: WarningCircleIcon, off: MinusCircleIcon };

export function StateMark({ tone, children }: { tone: Tone; children: ReactNode }) {
  const Icon = ICONS[tone];
  return (
    <span className={`state ${tone}`}>
      <Icon size={18} weight="fill" aria-hidden />
      {children}
    </span>
  );
}

/** One small block per copy, then the same thing in words. */
export function Copies({ health }: { health: Health }) {
  if (health.state === "withdrawn") return <StateMark tone="off">Withdrawn</StateMark>;
  return (
    <span className="state">
      <span className={`marks ${health.state}`} aria-hidden>
        {Array.from({ length: health.n }, (_, index) => (
          <i key={index} className={index < health.good ? "" : "gone"} />
        ))}
      </span>
      {healthText(health)}
    </span>
  );
}

export function HealthMark({ health }: { health: Health }) {
  const words = {
    safe: "Safe",
    weakened: "Weakened, still readable",
    unreadable: "Not readable right now",
    withdrawn: "Withdrawn",
  };
  return <StateMark tone={TONE[health.state]}>{words[health.state]}</StateMark>;
}

export function Notice({ tone = "info", children }: { tone?: "info" | "warn" | "bad"; children: ReactNode }) {
  const Icon = { info: InfoIcon, warn: WarningIcon, bad: WarningCircleIcon }[tone];
  return (
    <div className={`notice ${tone}`} role={tone === "bad" ? "alert" : undefined}>
      <Icon size={20} weight="fill" aria-hidden />
      <div>{children}</div>
    </div>
  );
}

export function Failure({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <div className="empty">
      <Notice tone="bad">{error.message}</Notice>
      {retry && !(error instanceof ApiError && error.status === 404) && <Button onClick={retry}>Try again</Button>}
    </div>
  );
}

export function Bones({ lines = 5 }: { lines?: number }) {
  return (
    <div role="status" style={{ display: "grid", gap: "1.375rem", paddingBlock: "1rem" }}>
      <span className="hidden">Loading</span>
      {Array.from({ length: lines }, (_, index) => (
        <span key={index} className="bone" style={{ width: `${92 - ((index * 17) % 40)}%` }} />
      ))}
    </div>
  );
}

/** Something too wide for a narrow window. It scrolls by itself, with the keyboard too. */
export function Wide({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="scroll" role="region" aria-label={label} tabIndex={0}>
      {children}
    </div>
  );
}

/** Text to read or copy exactly as it is. */
export function Code({ label, children }: { label: string; children: string }) {
  return (
    <pre className="command" role="region" aria-label={label} tabIndex={0}>
      {children}
    </pre>
  );
}

export function Tip({ text, children }: { text: string; children: ReactElement }) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger render={children} />
      <Tooltip.Portal>
        <Tooltip.Positioner sideOffset={6}>
          <Tooltip.Popup className="tip">{text}</Tooltip.Popup>
        </Tooltip.Positioner>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

let clock = Date.now();
const watchers = new Set<() => void>();
setInterval(() => {
  clock = Date.now();
  for (const watcher of watchers) watcher();
}, 5000);

/** "2 minutes ago", kept up to date, with the exact time on hover. */
export function Ago({ at }: { at: string }) {
  const [now, setNow] = useState(() => Math.max(clock, Date.now()));
  useEffect(() => {
    const update = () => setNow(clock);
    watchers.add(update);
    return () => void watchers.delete(update);
  }, []);
  return (
    <time dateTime={at} title={dateTime(at)}>
      {ago(at, Math.max(now, Date.parse(at)))}
    </time>
  );
}

/** The page heading. Takes focus after navigation so that a screen reader announces where it has landed. */
export function Heading({ title, children }: { title: string; children?: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    document.title = `${title} | Digital Afterlife`;
  }, [title]);
  useEffect(() => {
    if (document.activeElement === document.body || document.activeElement?.closest(".rail")) {
      heading.current?.focus({ preventScroll: true });
    }
  }, []);
  return (
    <h1 ref={heading} tabIndex={-1}>
      {children ?? title}
    </h1>
  );
}

interface ConfirmProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  action: string;
  busy?: boolean;
  onConfirm: () => void;
  children: ReactNode;
}

export function Confirm({ open, onOpenChange, title, action, busy, onConfirm, children }: ConfirmProps) {
  return (
    <AlertDialog.Root open={open} onOpenChange={onOpenChange}>
      <AlertDialog.Portal>
        <AlertDialog.Backdrop className="scrim" />
        <AlertDialog.Popup className="dialog">
          <AlertDialog.Title>{title}</AlertDialog.Title>
          <AlertDialog.Description render={<div />}>{children}</AlertDialog.Description>
          <div className="dialog-end">
            <AlertDialog.Close render={<Button>Cancel</Button>} />
            <Button look="danger" busy={busy ?? false} onClick={onConfirm}>
              {action}
            </Button>
          </div>
        </AlertDialog.Popup>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
