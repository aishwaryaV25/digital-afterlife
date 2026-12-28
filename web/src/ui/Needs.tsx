import { Link } from "@tanstack/react-router";
import { useState } from "react";

const NEEDS = [
  {
    name: "Family photos",
    risk: "A lost phone takes years of pictures with it.",
    steps: [
      "Pick the twenty that you would miss most. Start with those.",
      "Write down who is on them. In fifty years nobody will remember.",
      "Give one piece to somebody who lives in another house.",
    ],
    ways: "They are small and nobody can take them again, so five copies are worth the space.",
  },
  {
    name: "Important papers",
    risk: "Certificates, contracts and property papers burn, get wet, or are simply not found.",
    steps: [
      "Take a clear photo of each page, in daylight, with all four corners.",
      "Keep the paper as well. An office may ask for the original.",
      "Give pieces only to people you trust, because they are not locked.",
    ],
    ways: "They are small and private. Five copies, shared with nobody unless you decide to.",
  },
  {
    name: "School and research",
    risk: "A thesis on one laptop is one spilled coffee away from being gone.",
    steps: [
      "Keep the data and the program that worked it out together.",
      "Add a new version after every important change. The old ones stay.",
      "Save tables as CSV too, which almost anything can open.",
    ],
    ways: "Data can be large. Five pieces take the least space and still survive losing two computers.",
  },
  {
    name: "A club or a museum",
    risk: "Old recordings and registers often have one keeper. What happens when they are gone?",
    steps: [
      "Begin with what is falling apart: tapes, films and loose pages.",
      "Say for each thing who made it, when, and who may see it.",
      "Let three people know how to get it back, and not only one.",
    ],
    ways: "Choose for each file. Large films as pieces, and the rare small things as five copies.",
  },
  {
    name: "A small business",
    risk: "Bills, customer lists and designs are gone with one virus or one stolen computer.",
    steps: [
      "Decide what you could not work without tomorrow. Keep that first.",
      "Put at least one computer outside the building.",
      "Try to bring a file back once a month. Only then do you know that it works.",
    ],
    ways: "Three copies are a good start, with a history that shows if anybody changed something.",
  },
] as const;

/** Advice for what the visitor has, instead of a list of what the project can do. */
export function Needs() {
  const [need, setNeed] = useState<(typeof NEEDS)[number]>(NEEDS[0]);
  return (
    <div className="needs">
      <fieldset>
        <legend className="hidden">What do you want to keep?</legend>
        {NEEDS.map((one) => (
          <label key={one.name}>
            <input type="radio" name="need" className="hidden" checked={one === need} onChange={() => setNeed(one)} />
            {one.name}
          </label>
        ))}
      </fieldset>
      <div className="advice" aria-live="polite" key={need.name}>
        <p className="risk-line">{need.risk}</p>
        <ol>
          {need.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        <p className="quiet">{need.ways}</p>
        <div className="start">
          <Link to="/keep" className="button primary large">
            Keep one file now
          </Link>
        </div>
      </div>
    </div>
  );
}
