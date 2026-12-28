import { ArrowRightIcon } from "@phosphor-icons/react";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

/** Everything that works for anyone, without an account. Also at the foot of every page. */
export const TOOLS = [
  {
    to: "/year",
    name: "Light up your year",
    text: "One small memory a day: words, a photo or a voice. Each day becomes a dot, and the year becomes a film.",
    picture: <Lit />,
  },
  {
    to: "/keep",
    name: "Keep a file",
    text: "Cut it into five pieces and give them to five places. Any three bring it back. In 34 languages.",
    picture: <Pieces />,
  },
  {
    to: "/seal",
    name: "Lock a file",
    text: "Give five people a card with 20 words. Any three open it together. Fewer cannot.",
    picture: <Cards />,
  },
  {
    to: "/check",
    name: "Check a folder",
    text: "Find what is damaged, missing or there twice, and see if your backup is complete.",
    picture: <Checked />,
  },
  {
    to: "/memory",
    name: "Save a memory",
    text: "Photos, names and the story behind them, in one page that opens anywhere.",
    picture: <Remembered />,
  },
  {
    to: "/plan",
    name: "Tell your family",
    text: "One sheet that says where everything is, and who can help.",
    picture: <Written />,
  },
  {
    to: "/try",
    name: "Break something",
    text: "Destroy computers that hold your photo, and see if it survives.",
    picture: <Broken />,
  },
] as const;

export function Tools() {
  return (
    <ul className="tools">
      {TOOLS.map(({ to, name, text, picture }) => (
        <li key={to}>
          <Link to={to}>
            {picture}
            <span>
              <strong>
                {name} <ArrowRightIcon size={20} aria-hidden />
              </strong>
              <span>{text}</span>
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

const Picture = ({ children }: { children: ReactNode }) => (
  <svg viewBox="0 0 240 120" aria-hidden>
    {children}
  </svg>
);

/** Not real days, only a pattern: a year that fills up. */
function Lit() {
  return (
    <svg viewBox="0 0 416 112" aria-hidden>
      {Array.from({ length: 26 * 7 }, (_, at) => {
        const much = (at * 7919 + at * at * 31) % 11;
        return (
          <circle
            key={at}
            className={at > 150 || much < 4 ? "empty" : much < 7 ? "faint" : much < 10 ? "whole" : "sun"}
            cx={8 + Math.floor(at / 7) * 16}
            cy={8 + (at % 7) * 16}
            r="5.5"
          />
        );
      })}
    </svg>
  );
}

/** One photo, cut into five strips. Two are lost. */
function Pieces() {
  return (
    <Picture>
      {[0, 1, 2, 3, 4].map((at) => (
        <rect key={at} className={at === 1 || at === 4 ? "lost" : "whole"} x={22 + at * 41} y={at % 2 ? 26 : 14} width="32" height="80" rx="3" />
      ))}
    </Picture>
  );
}

/** Five cards. Three have come together. */
function Cards() {
  return (
    <Picture>
      {[0, 1, 2, 3, 4].map((at) => (
        <g key={at} transform={`translate(${17 + at * 42} ${at % 2 ? 34 : 14})`}>
          <rect className={at % 2 ? "lost" : "blank"} width="38" height="68" rx="3" />
          {at % 2 === 0 && <path className="line" d="M8 14 H30 M8 27 H24 M8 40 H30 M8 53 H20" />}
        </g>
      ))}
    </Picture>
  );
}

/** Many files, and the one that is not what it was. */
function Checked() {
  return (
    <Picture>
      {Array.from({ length: 24 }, (_, at) => (
        <rect key={at} className={at === 13 ? "bad" : at === 20 ? "lost" : "whole"} x={26 + (at % 8) * 24} y={20 + Math.floor(at / 8) * 29} width="18" height="22" rx="2" />
      ))}
    </Picture>
  );
}

function Remembered() {
  return (
    <Picture>
      <rect className="blank" x="62" y="8" width="116" height="104" rx="3" />
      <rect className="whole" x="72" y="18" width="96" height="52" />
      <circle className="sun" cx="146" cy="33" r="7" />
      <path className="hill" d="M72 70 L100 42 L118 58 L132 48 L168 70 Z" />
      <path className="line" d="M72 82 H168 M72 92 H150 M72 102 H128" />
    </Picture>
  );
}

function Written() {
  return (
    <Picture>
      <rect className="blank" x="50" y="10" width="140" height="100" rx="3" />
      {[0, 1, 2, 3].map((row) => (
        <g key={row}>
          <circle className={row === 3 ? "sun" : "hill"} cx="66" cy={29 + row * 21} r="5" />
          <path className="line" d={`M80 ${29 + row * 21} H${[134, 120, 140, 126][row]} M150 ${29 + row * 21} H176`} />
        </g>
      ))}
    </Picture>
  );
}

function Broken() {
  return (
    <Picture>
      {[0, 1, 2].map((at) => (
        <g key={at} transform={at === 1 ? "rotate(9 120 100)" : undefined}>
          <rect className={at === 1 ? "lost" : "box"} x={40 + at * 58} y="14" width="44" height="92" rx="4" />
          {[0, 1, 2, 3].map((slot) => (
            <path key={slot} className={at === 1 ? "bad-line" : "light"} d={`M${64 + at * 58} ${32 + slot * 19} h12`} />
          ))}
        </g>
      ))}
    </Picture>
  );
}
