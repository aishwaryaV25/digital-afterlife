/**
 * Pages that people keep: one HTML file with everything in it, no program and nothing from the internet, so that any
 * browser can show it for as long as there are browsers.
 */

import { inWords, months, weekday } from "./year";

export interface Photo {
  /** The photo itself, as a data address. */
  source: string;
  words: string;
}

export interface Memory {
  title: string;
  when: string;
  who: string;
  story: string;
  photos: readonly Photo[];
}

export interface Row {
  what: string;
  where: string;
  who: string;
}

const MARKS: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const safe = (text: string) => text.replace(/[&<>"']/g, (mark) => MARKS[mark]!);
const paragraphs = (text: string) =>
  text
    .trim()
    .split(/\n\s*\n/)
    .filter(Boolean)
    .map((part) => `<p dir="auto">${safe(part).replaceAll("\n", "<br>")}</p>`)
    .join("\n");

const STYLE = `
body { max-width: 44rem; margin: 0 auto; padding: 2rem 1.25rem 4rem; background: #fff; color: #12252e; font: 1.125rem/1.6 Georgia, serif; overflow-wrap: anywhere }
h1 { margin: 0; font-size: 2.25rem; line-height: 1.2 }
figure { margin: 2rem 0; break-inside: avoid }
img { display: block; max-width: 100%; max-height: 90vh }
figcaption, .facts, footer { color: #445963; font-size: 1rem }
table { width: 100%; margin-top: 2rem; border-collapse: collapse; text-align: start }
th, td { padding: .75rem .75rem .75rem 0; border-bottom: 1px solid #7f939d; text-align: start; vertical-align: top; white-space: pre-line }
tr { break-inside: avoid }
section { margin-top: 2.5rem; padding-top: 1.5rem; border-top: 1px solid #7f939d }
section h2 { margin: 0; font-size: 1.375rem }
audio { display: block; width: 100%; margin: 1rem 0 }
svg { display: block; width: 100%; margin: 2rem 0 }
footer { margin-top: 3rem }`;

function page(title: string, body: string): string {
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; media-src data:; style-src 'unsafe-inline'">
<title>${safe(title)}</title>
<style>${STYLE}
</style>
</head>
<body>
<main>
${body}
</main>
</body>
</html>
`;
}

export function memoryPage({ title, when, who, story, photos }: Memory, made: string): string {
  const facts = [when, who].map((text) => text.trim()).filter(Boolean);
  const pictures = photos.map(
    ({ source, words }) =>
      `<figure><img src="${safe(source)}" alt="${safe(words)}">${words ? `<figcaption dir="auto">${safe(words)}</figcaption>` : ""}</figure>`,
  );
  return page(
    title,
    [
      `<h1 dir="auto">${safe(title)}</h1>`,
      ...facts.map((text) => `<p class="facts" dir="auto">${safe(text)}</p>`),
      paragraphs(story),
      ...pictures,
      `<footer>Written down on ${safe(made)}.</footer>`,
    ].join("\n"),
  );
}

export interface BookDay {
  date: string;
  question: string;
  words: string;
  photo?: string;
  voice?: string;
}

/** A year to read, print and listen to. Each part also says in its attributes what it holds, so that it can be read back. */
export function yearPage(year: number, days: readonly BookDay[], made: string): string {
  const held = new Map(days.map((day) => [day.date, [day.words.trim(), day.photo, day.voice].filter(Boolean).length]));
  const first = weekday(`${year}-01-01`);
  const dots = months(year)
    .flat()
    .map((date, index) => {
      const place = first + index;
      const much = held.get(date) ?? 0;
      const dot = `<circle cx="${Math.floor(place / 7) * 12 + 6}" cy="${(place % 7) * 12 + 6}" r="4.5" fill="${["#dde4e8", "#8fb8dd", "#17599a", "#d99a00"][much]}"/>`;
      return much > 0 ? `<a href="#d${date}" aria-label="${inWords(date)}">${dot}</a>` : dot;
    });
  const parts = days.map(
    ({ date, question, words, photo, voice }) => `<section id="d${safe(date)}" data-date="${safe(date)}" data-question="${safe(question)}" data-words="${safe(words)}">
<h2>${safe(inWords(date))}</h2>
${question ? `<p class="facts">${safe(question)}</p>` : ""}
${paragraphs(words)}
${photo ? `<figure><img src="${safe(photo)}" alt="Photo of this day"></figure>` : ""}
${voice ? `<audio controls src="${safe(voice)}"></audio>` : ""}
</section>`,
  );
  return page(
    `My year ${year}`,
    `<h1>My year ${year}</h1>
<p class="facts">${days.length === 1 ? "1 day" : `${days.length} days`} with a memory.</p>
<svg viewBox="0 0 648 84">${dots.join("")}</svg>
${parts.join("\n")}
<footer>Saved on ${safe(made)}. To go on writing, open this file on the page “Your year” of Digital Afterlife.</footer>`,
  );
}

export function planPage(name: string, rows: readonly Row[], made: string): string {
  const title = name.trim() ? `Where everything is: ${name.trim()}` : "Where everything is";
  const lines = rows.map(({ what, where, who }) => `<tr>${[what, where, who].map((text) => `<td dir="auto">${safe(text)}</td>`).join("")}</tr>`);
  return page(
    title,
    `<h1 dir="auto">${safe(title)}</h1>
<p class="facts">As of ${safe(made)}. If there is a newer sheet, use that one.</p>
<table><thead><tr><th>What</th><th>Where it is</th><th>Who can help</th></tr></thead>
<tbody>
${lines.join("\n")}
</tbody></table>`,
  );
}

/** A name that every computer accepts. */
export const fileName = (title: string, fallback: string) =>
  `${
    title
      .trim()
      .replace(/[\\/:*?"<>|\p{Cc}]+/gu, " ")
      .replace(/\s+/g, " ")
      .replace(/^[. ]+|[. ]+$/g, "")
      .slice(0, 60)
      .trim() || fallback
  }.html`;
