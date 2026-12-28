import { Link } from "@tanstack/react-router";
import { useState } from "react";

const QUESTIONS = [
  {
    ask: "Are your most important files in at least two places?",
    next: "Make a second copy today. Begin with one file that you could never replace.",
    to: "/keep",
    link: "Keep one file now",
  },
  {
    ask: "Is one of those places outside your home?",
    next: "Two copies in one house burn together. Give a piece to somebody who lives elsewhere.",
    to: "/keep",
    link: "Make pieces to give away",
  },
  {
    ask: "Did you open one of the copies in the last year?",
    next: "A copy nobody has opened is only a hope. Compare it with the original.",
    to: "/check",
    link: "Check your copy",
  },
  {
    ask: "Does somebody else know where they are?",
    next: "If something happens to you, nobody will look in the right drawer. Write it down.",
    to: "/plan",
    link: "Write the sheet",
  },
] as const;

/** Four questions, and then the one thing to do next. A list of everything that is wrong helps nobody. */
export function SelfTest() {
  const [answers, setAnswers] = useState<Record<number, boolean>>({});
  const done = Object.keys(answers).length;
  const good = Object.values(answers).filter(Boolean).length;
  const first = QUESTIONS.find((_, at) => answers[at] === false);
  return (
    <div className="self-test">
      <ol>
        {QUESTIONS.map(({ ask }, at) => (
          <li key={ask}>
            <fieldset>
              <legend>{ask}</legend>
              {[true, false].map((yes) => (
                <label key={String(yes)}>
                  <input
                    type="radio"
                    className="hidden"
                    name={`question-${at}`}
                    checked={answers[at] === yes}
                    onChange={() => setAnswers((old) => ({ ...old, [at]: yes }))}
                  />
                  {yes ? "Yes" : "No, or not sure"}
                </label>
              ))}
            </fieldset>
          </li>
        ))}
      </ol>
      <div className="result" role="status">
        <p className="score" aria-hidden>
          {QUESTIONS.map(({ ask }, at) => (
            <span key={ask} className={answers[at] === undefined ? "" : answers[at] ? "yes" : "no"} />
          ))}
        </p>
        {done < QUESTIONS.length ? (
          <p className="risk-line">{done === 0 ? "Answer four questions. It takes half a minute." : `${QUESTIONS.length - done} to go.`}</p>
        ) : first ? (
          <>
            <p className="risk-line">
              {good} of {QUESTIONS.length}. Here is what to do first.
            </p>
            <p>{first.next}</p>
            <div className="start">
              <Link to={first.to} className="button primary large">
                {first.link}
              </Link>
            </div>
          </>
        ) : (
          <>
            <p className="risk-line">All four. Your files are in good hands.</p>
            <p>Now save the stories too, while there is somebody who remembers them.</p>
            <div className="start">
              <Link to="/memory" className="button primary large">
                Save a memory
              </Link>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
