import { Link } from "@tanstack/react-router";

import { Facts } from "../ui/Facts";
import { Film } from "../ui/Film";
import { Needs } from "../ui/Needs";
import { SelfTest } from "../ui/SelfTest";
import { Site, Start } from "../ui/Site";
import { Story } from "../ui/Story";
import { Strength } from "../ui/Strength";
import { Tools } from "../ui/Tools";

const TROUBLES = [
  {
    what: "A disk breaks",
    answer: "The file still opens from another computer. The lost copy is made again by itself.",
  },
  {
    what: "A copy goes bad, and nobody notices",
    answer: "Every file has a fingerprint. Copies are compared with it again and again, and a bad one is replaced.",
  },
  {
    what: "The computer that runs it all is lost",
    answer: "The others still have everything. With the recovery key that you wrote down, a new one takes over.",
  },
  {
    what: "Someone changes something in secret",
    answer: "Everything that happens to a file goes into a signed history. Your own browser can check that it is still true.",
  },
  {
    what: "Nothing opens this type of file any more",
    answer: "File types that are dying out are marked early, while there is still a program to convert them.",
  },
  {
    what: "An old program no longer starts",
    answer: "For Python programs it also keeps what they need, builds that again, and checks that the result is the same.",
  },
];

const ANSWERS = [
  {
    question: "Is a cloud drive not enough?",
    answer:
      "It is a good second copy. But it follows what you do: a file you delete or spoil is soon gone or spoiled there too. And if you lose the account, you lose the copy.",
  },
  {
    question: "What does it cost?",
    answer: "Nothing. The code is open, so anybody can run it, change it, or check that it does what it says.",
  },
  {
    question: "Can a file still be lost?",
    answer: "Yes, if too many computers with a copy fail before new copies are made. Above you can see how many that is.",
  },
  {
    question: "Who can see my files?",
    answer:
      "Only you, until you share one with somebody. But whoever runs the computers could read what is stored on them. If they should not, lock the file first, under “Lock a file” at the top.",
  },
  {
    question: "Who gets my files when I am gone?",
    answer:
      "The people you choose. If you stop signing in for months, we wait a while longer, and then they can open what you left them. If you sign in meanwhile, nothing opens.",
  },
  {
    question: "Can I get my files out again?",
    answer: "Yes, at any time, and exactly as they went in. They are not locked into this project.",
  },
  {
    question: "Can I delete something?",
    answer: "Yes. The content is deleted from every computer. The history keeps only the fact that there was a file.",
  },
  {
    question: "Are there really five computers?",
    answer: "In the demo, five separate programs on one machine play them. Set up for real, each runs on its own computer.",
  },
  {
    question: "Should I trust it with my only copy?",
    answer: "Not yet. It is a working prototype. Keep another copy of anything you cannot lose.",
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
      <Story />

      <section id="tools" className="site-part" aria-labelledby="tools-title">
        <div className="lead">
          <h2 id="tools-title">Start with something small, today</h2>
          <p>All of this is free, needs no account, and happens on your own device. Your files and memories are sent nowhere.</p>
        </div>
        <Tools />
      </section>

      <section className="site-part" aria-labelledby="test-title">
        <h2 id="test-title">How safe are your files right now?</h2>
        <SelfTest />
      </section>

      <section className="site-part" aria-labelledby="facts-title">
        <div className="lead">
          <h2 id="facts-title">What most people learn too late</h2>
          <p>Losing files is normal. These numbers say how normal, and what to do about it.</p>
        </div>
        <Facts />
      </section>

      <section className="site-part" aria-labelledby="needs-title">
        <div className="lead">
          <h2 id="needs-title">What do you want to keep?</h2>
          <p>Everybody has something that must not get lost. Choose yours.</p>
        </div>
        <Needs />
      </section>

      <section id="video" className="site-part" aria-labelledby="video-title">
        <h2 id="video-title">Watch the real thing do it</h2>
        <figure className="film">
          <Film />
          <figcaption>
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

      <section id="survives" className="site-part" aria-labelledby="survives-title">
        <div className="lead">
          <h2 id="survives-title">How much can break?</h2>
          <p>You decide for each file. Choose a way to keep it, then switch computers off and see if it still opens.</p>
        </div>
        <Strength />
      </section>

      <section className="site-part" aria-labelledby="troubles-title">
        <div className="lead">
          <h2 id="troubles-title">What can go wrong, and what happens then</h2>
          <p>Broken disks are only one way to lose a file.</p>
        </div>
        <dl className="troubles">
          {TROUBLES.map(({ what, answer }) => (
            <div key={what}>
              <dt>{what}</dt>
              <dd>{answer}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="site-part" aria-labelledby="answers-title">
        <h2 id="answers-title">Straight answers</h2>
        <ul className="more-list">
          {ANSWERS.map(({ question, answer }) => (
            <li key={question}>
              <h3>{question}</h3>
              <p>{answer}</p>
            </li>
          ))}
        </ul>
      </section>

      <section className="site-end" aria-labelledby="end-title">
        <h2 id="end-title">See it for yourself</h2>
        <Start />
        <p>
          Or <Link to="/try">try it with your own file</Link>. That happens in your browser, and the file never leaves your
          device.
        </p>
      </section>
    </Site>
  );
}
