/**
 * A page that opens locked files without this website. People keep it next to the locked file, perhaps for decades, so it
 * is a single file that needs nothing else. vite.open.config.ts puts it together from ../open-locked-file.html and this.
 */

import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/parts.css";
import "./styles/pages.css";
import "./styles/site.css";
import "./styles/pass-on.css";

import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";

import { canOpen } from "./lib/seal";
import { OpenLockedFile } from "./ui/Cards";

// The page begins with advice for when it does not work. That goes away only after a try shows that it does.
const root = document.getElementById("root")!;
const help = document.querySelector("details")!;
root.hidden = true;
help.open = false;
const show = (able: boolean) => {
  root.hidden = false;
  help.open = !able;
  if (able) flushSync(() => createRoot(root).render(<OpenLockedFile main />));
};
// It takes a moment. A browser that never finishes must not leave people with an empty page.
const late = setTimeout(show, 5000, false);
void canOpen().then((able) => {
  clearTimeout(late);
  show(able);
});
