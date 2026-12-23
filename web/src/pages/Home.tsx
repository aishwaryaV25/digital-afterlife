import { Link } from "@tanstack/react-router";

import { Heading } from "../ui/kit";
import { Site, Start } from "../ui/Site";

const STEPS = [
  {
    title: "You add a file",
    text: "A photo, a document, or even an old program. Anything you would hate to lose.",
  },
  {
    title: "It is copied to several computers",
    text: "They stand in different places, so one fire or one broken disk cannot take them all.",
  },
  {
    title: "Every copy is checked, again and again",
    text: "If a copy is damaged or missing, it is replaced from a good one. Nobody has to notice first.",
  },
];

const FOR = [
  { title: "Families", text: "Photos, letters and recordings that should reach the grandchildren." },
  { title: "Researchers", text: "Data that must still be the same, and still be there, in twenty years." },
  { title: "Museums and archives", text: "Collections that have to outlive the software they were made with." },
];

const POLICIES = [
  { name: "Three copies", storage: "3 times the file", lose: "any two" },
  { name: "Five copies", storage: "5 times the file", lose: "any four" },
  { name: "Five pieces, of which three are enough", storage: "1.67 times the file", lose: "any two" },
];

const MORE = [
  {
    title: "Nobody can quietly change the past",
    text: "Everything that happens to a file is written in a signed history, which your own browser can check.",
  },
  {
    title: "Old programs can run again",
    text: "For Python programs it also keeps what they need, builds that again later, and checks that the result is the same.",
  },
  {
    title: "It warns about old file types",
    text: "Some files survive, but nothing can open them any more. Types at risk are marked early.",
  },
  {
    title: "Private unless you share",
    text: "You choose, person by person, who may see a file. You can take a file with you at any time.",
  },
];

const STORY = [
  "A picture is added. It is kept on three computers.",
  "One copy is damaged on purpose.",
  "The check finds the damaged copy and replaces it from a good one.",
  "Two of the five computers are switched off. The picture still opens.",
  "The history shows everything that happened.",
];

export function HomePage() {
  return (
    <Site>
      <section className="hero">
        <div className="hero-words">
          <Heading title="Keep your files safe, even when computers break" />
          <p>
            Disks fail and copies go bad without anyone noticing. Digital Afterlife keeps each file on several
            computers, checks every copy, and repairs the damaged ones by itself.
          </p>
          <Start />
          <Link to="/try" className="try-link">
            Or try it with your own file, right here
          </Link>
        </div>
        <figure id="video" className="film">
          <video controls playsInline preload="none" poster="/demo.jpg" width={1280} height={720} aria-label="Demo video, about one minute, without sound">
            <source src="/demo.mp4" type="video/mp4" />
          </video>
          <figcaption>
            <strong>Watch it lose a copy and repair it</strong>
            <span>
              About one minute, no sound needed. In the demo, five programs on one machine play the five computers.
            </span>
            <details className="more">
              <summary>Read it instead</summary>
              <ol>
                {STORY.map((part) => (
                  <li key={part}>{part}</li>
                ))}
              </ol>
            </details>
          </figcaption>
        </figure>
      </section>

      <section id="how" className="site-part" aria-labelledby="how-title">
        <h2 id="how-title">How it works</h2>
        <ol className="how-steps">
          {STEPS.map(({ title, text }) => (
            <li key={title}>
              <h3>{title}</h3>
              <p>{text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="site-part" aria-labelledby="for-title">
        <h2 id="for-title">Who it is for</h2>
        <ul className="more-list three">
          {FOR.map(({ title, text }) => (
            <li key={title}>
              <h3>{title}</h3>
              <p>{text}</p>
            </li>
          ))}
        </ul>
      </section>

      <section id="survives" className="site-part" aria-labelledby="survives-title">
        <div className="two-up">
          <div>
            <h2 id="survives-title">How much can break?</h2>
            <p>You choose for each file. More copies take more space and survive more.</p>
          </div>
          <table className="table stacks">
            <thead>
              <tr>
                <th scope="col">Kept as</th>
                <th scope="col">Space it takes</th>
                <th scope="col">Computers it can lose</th>
              </tr>
            </thead>
            <tbody>
              {POLICIES.map(({ name, storage, lose }) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  <td data-label="Space it takes">
                    <span>{storage}</span>
                  </td>
                  <td data-label="Computers it can lose">
                    <span>{lose}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="site-part" aria-labelledby="more-title">
        <h2 id="more-title">What else it does</h2>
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
          <h2 id="not-title">What it cannot do</h2>
          <ul className="plain-list">
            <li>It cannot bring back a file when too many of its copies are gone at the same time.</li>
            <li>It does not hide files from the people who run the computers they are kept on.</li>
            <li>It is a working prototype. Do not make it the only home of something you cannot lose.</li>
          </ul>
        </div>
      </section>

      <section className="site-end" aria-labelledby="end-title">
        <h2 id="end-title">See it for yourself</h2>
        <Start />
      </section>
    </Site>
  );
}
