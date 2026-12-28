import { DownloadSimpleIcon } from "@phosphor-icons/react";
import { Link } from "@tanstack/react-router";
import { useMemo, useState } from "react";

import { date } from "../lib/format";
import { fileName, planPage, type Row } from "../lib/paper";
import { Field, useAddress } from "../ui/files";
import { Button, Heading, Notice } from "../ui/kit";
import { Site } from "../ui/Site";

/** To begin with, because an empty sheet is hard to fill. */
const ROWS = ["House and property papers", "Bank and insurance", "Birth and marriage certificates", "Family photos", "Who to call first"];
const EXAMPLES = ["Blue folder, top shelf of the cupboard", "Which bank and branch. No numbers", "Locker at the bank", "Disk in the desk, copy at my sister’s", "Name and phone number"];

/** One sheet that tells the family where to look. */
export function PlanPage() {
  const [name, setName] = useState("");
  const [rows, setRows] = useState<Row[]>(ROWS.map((what) => ({ what, where: "", who: "" })));
  const change = (at: number, part: Partial<Row>) => setRows((old) => old.map((row, index) => (index === at ? { ...row, ...part } : row)));
  const filled = useMemo(() => rows.filter(({ where, who }) => where.trim() || who.trim()), [rows]);
  const address = useAddress(useMemo(() => planPage(name, filled, date(new Date().toISOString())), [name, filled]), "text/html");
  return (
    <Site>
      <div className="try">
        <div className="hero-words">
          <Heading title="Would your family find it?" />
          <p>
            The best backup is worth nothing if you are the only one who knows about it. Write down where things are, print
            the sheet, and give it to someone you trust. It is made on your device and sent nowhere.
          </p>
        </div>
        <Notice tone="warn">Do not write passwords, PINs or account numbers here. Say where to find them.</Notice>
        <form className="plan" onSubmit={(event) => event.preventDefault()}>
          <Field label="Whose things are these?" example="Name" value={name} onChange={setName} />
          <ol>
            {rows.map((row, index) => (
              <li key={index}>
                <fieldset>
                  <legend className="hidden">Line {index + 1}</legend>
                  <Field label="What" value={row.what} onChange={(what) => change(index, { what })} />
                  <Field label="Where it is" example={EXAMPLES[index]} value={row.where} onChange={(where) => change(index, { where })} />
                  <Field label="Who can help" value={row.who} onChange={(who) => change(index, { who })} />
                </fieldset>
              </li>
            ))}
          </ol>
          <div className="start">
            {filled.length > 0 && (
              <a className="button primary large" href={address} download={fileName(name && `Where everything is ${name}`, "Where everything is")}>
                <DownloadSimpleIcon size={18} aria-hidden /> Save the sheet
              </a>
            )}
            <Button className="large" onClick={() => setRows((old) => [...old, { what: "", where: "", who: "" }])}>
              Add a line
            </Button>
          </div>
          <p className="quiet">
            {filled.length > 0
              ? "Open the saved sheet to print it. Lines without a place or a person are left out."
              : "Fill in a place or a person, and you can save the sheet."}
          </p>
        </form>
        <section className="keep-part" aria-labelledby="plan-know">
          <h2 id="plan-know">Good to know</h2>
          <ul className="more-list">
            <li>
              <h3>Two people, not one</h3>
              <p>Give it to two people who do not live together. One of them may be travelling, or in the same accident.</p>
            </li>
            <li>
              <h3>Look at it once a year</h3>
              <p>The date is on the sheet. Throw the old one away when you make a new one.</p>
            </li>
            <li>
              <h3>It is not a will</h3>
              <p>It says where things are, and not who gets them. For that, ask someone who knows the law where you live.</p>
            </li>
            <li>
              <h3>Say what the photos are</h3>
              <p>
                For the pictures that matter, <Link to="/memory">write down the story</Link> as well.
              </p>
            </li>
          </ul>
        </section>
      </div>
    </Site>
  );
}
