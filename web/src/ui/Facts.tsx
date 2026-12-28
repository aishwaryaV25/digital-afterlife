/** Each number was read at its source on 28 December 2026. */
const FACTS = [
  {
    number: "1 in 74",
    dots: { all: 74, lost: 1 },
    title: "Disks stop, even in the best places",
    text: "Of about 344,000 hard disks that one large storage company watched in 2025, 1.36% failed within the year. Yours has nobody watching it.",
    advice: "Never let one disk hold the only copy.",
    source: "Backblaze, Drive Stats for 2025",
    href: "https://www.backblaze.com/blog/backblaze-drive-stats-for-2025/",
  },
  {
    number: "38 of 100",
    dots: { all: 100, lost: 38 },
    title: "The web forgets",
    text: "Of the web pages that existed in 2013, 38% were gone ten years later. A link is not a copy.",
    advice: "Save pages that matter to you as a file.",
    source: "Pew Research Center, 2024",
    href: "https://www.pewresearch.org/data-labs/2024/05/17/when-online-content-disappears/",
  },
  {
    number: "5 to 10 years",
    title: "That is how long some discs last",
    text: "It is the average for rewritable DVDs. Other recordable discs last from 10 to more than 100 years, depending on what they are made of.",
    advice: "Copy old discs now, while they can still be read.",
    source: "Canadian Conservation Institute, Notes 19/1",
    href: "https://www.canada.ca/en/conservation-institute/services/conservation-preservation-publications/canadian-conservation-institute-notes/longevity-recordable-cds-dvds.html",
  },
  {
    number: "5 to 7 years",
    title: "Then move to something new",
    text: "Storage gets old, and so do the plugs that connect it. That is when a Library of Congress article says to copy a collection to a new kind.",
    advice: "Write the year on every disk and stick.",
    source: "Library of Congress, The Signal, 2013",
    href: "https://blogs.loc.gov/thesignal/2013/07/what-people-are-asking-about-personal-digital-archiving-part-2/",
  },
  {
    number: "3, 2, 1",
    title: "The rule that professionals use",
    text: "Three copies, on two different kinds of storage, with one of them somewhere else. The cyber security agency of the United States recommends it too.",
    advice: "Count yours for the one file you would miss most.",
    source: "CISA, Back Up Business Data",
    href: "https://www.cisa.gov/back-business-data",
  },
];

export function Facts() {
  return (
    <ul className="facts-list">
      {FACTS.map(({ number, dots, title, text, advice, source, href }) => (
        <li key={title}>
          <div>
            <p className="number">{number}</p>
            {dots && (
              <p className="dots" aria-hidden>
                {Array.from({ length: dots.all }, (_, at) => (
                  // Spread out, because they do not fail in a row. 29 shares no factor with 74 or 100, so the count is right.
                  <span key={at} className={(at * 29 + 40) % dots.all < dots.lost ? "lost" : ""} />
                ))}
              </p>
            )}
          </div>
          <div>
            <h3>{title}</h3>
            <p>{text}</p>
            <p className="do">{advice}</p>
            <a href={href} className="small">
              {source}
            </a>
          </div>
        </li>
      ))}
    </ul>
  );
}
