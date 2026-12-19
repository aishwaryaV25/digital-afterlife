import { FiveCopies } from "../ui/FiveCopies";
import { Heading } from "../ui/kit";
import { Site, Start } from "../ui/Site";

const STEPS = [
  {
    title: "It goes to several places",
    text: "A file is copied to three or five storage nodes, or cut into five coded pieces of which any three are enough. They are spread over different places.",
  },
  {
    title: "Every copy is read back",
    text: "On a schedule, each copy is read from its disk and compared with the SHA-256 fingerprint taken when the file arrived.",
  },
  {
    title: "Damage is repaired",
    text: "A copy that no longer matches is replaced from the ones that do. If a node stays away too long, its copies are rebuilt on another.",
  },
  {
    title: "All of it is written down",
    text: "Every event goes into a signed history that the storage nodes vouch for. Your own browser can check it.",
  },
];

const POLICIES = [
  { name: "Three copies", storage: "3 times the file", lose: "any two" },
  { name: "Five copies", storage: "5 times the file", lose: "any four" },
  { name: "Five coded pieces", storage: "1.67 times the file", lose: "any two" },
];

const MORE = [
  {
    title: "Software that still runs",
    text: "It records what a Python program needs, rebuilds that environment later, and compares the output with the original.",
  },
  {
    title: "Formats that are fading",
    text: "Each file's format is identified, and those at risk of becoming unreadable are marked.",
  },
  {
    title: "A copy to take with you",
    text: "Export a file with its whole history as one zip. The checker inside needs none of this software.",
  },
  {
    title: "Private unless you share",
    text: "Files are shared person by person. Withdrawing one deletes its content from every node and keeps only the record.",
  },
];

export function HomePage() {
  return (
    <Site>
      <section className="hero">
        <div className="hero-words">
          <Heading title="Files that outlast the disks they sit on" />
          <p>
            Digital Afterlife keeps several copies of every file, checks them, and repairs the ones that go bad. It can
            lose disks, machines and even its own database, and still give your files back unchanged.
          </p>
          <Start />
        </div>
        <FiveCopies />
      </section>

      <section id="how" className="site-part" aria-labelledby="how-title">
        <h2 id="how-title">What happens to a file</h2>
        <ol className="how-steps">
          {STEPS.map(({ title, text }) => (
            <li key={title}>
              <h3>{title}</h3>
              <p>{text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section id="survives" className="site-part" aria-labelledby="survives-title">
        <div className="two-up">
          <div>
            <h2 id="survives-title">How much it can lose</h2>
            <p>
              You choose for each file. Whatever you choose, a file that does not match its fingerprint is never served.
            </p>
          </div>
          <table className="table stacks">
            <thead>
              <tr>
                <th scope="col">Kept as</th>
                <th scope="col">Storage used</th>
                <th scope="col">Nodes it can lose</th>
              </tr>
            </thead>
            <tbody>
              {POLICIES.map(({ name, storage, lose }) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  <td data-label="Storage used">
                    <span>{storage}</span>
                  </td>
                  <td data-label="Nodes it can lose">
                    <span>{lose}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="site-part" aria-labelledby="more-title">
        <h2 id="more-title">More than copies</h2>
        <ul className="more-list">
          {MORE.map(({ title, text }) => (
            <li key={title}>
              <h3>{title}</h3>
              <p>{text}</p>
            </li>
          ))}
        </ul>
      </section>

      <section className="site-part" aria-labelledby="not-title">
        <div className="two-up">
          <h2 id="not-title">What it does not promise</h2>
          <ul className="plain-list">
            <li>It cannot bring back a file once too many of its copies are gone at the same time.</li>
            <li>It does not hide files from the people who run the storage nodes. They can read what is on their disks.</li>
            <li>It is a working prototype. Do not make it the only home of something you cannot lose.</li>
          </ul>
        </div>
      </section>

      <section className="site-end" aria-labelledby="end-title">
        <h2 id="end-title">See it lose a disk and carry on</h2>
        <Start />
      </section>
    </Site>
  );
}
