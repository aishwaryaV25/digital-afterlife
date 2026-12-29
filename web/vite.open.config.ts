import { createHash } from "node:crypto";

import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const PAGE = "open-locked-file.html";

const allow = (text: string) => `'sha256-${createHash("sha256").update(text).digest("base64")}'`;

/**
 * Moves the script and the styles into the page, so that one file is all there is to keep. The page also forbids itself
 * every connection. So nothing can leave it, whatever is in the file that somebody opens.
 */
function oneFile(): Plugin {
  return {
    name: "one-file",
    enforce: "post",
    generateBundle: {
      order: "post",
      handler(_, bundle) {
        const { [PAGE]: page, ...rest } = bundle;
        const parts = Object.values(rest);
        const code = parts.flatMap((part) => (part.type === "chunk" ? part.code : []));
        const styles = parts.flatMap((part) => (part.type === "asset" && part.fileName.endsWith(".css") ? String(part.source) : []));
        if (page?.type !== "asset" || code.length !== 1 || styles.length !== 1 || parts.length !== 2) {
          this.error(`${PAGE} must be made of one script and one style sheet, not of ${Object.keys(rest).join(", ")}`);
        }
        // Inside a page, these two would end the script or hide what follows. In JavaScript they mean the same as before.
        const script = code[0]!.replace(/<\/(script)/gi, "<\\/$1").replaceAll("<!--", "\\x3C!--").trim();
        const style = styles[0]!.trim();
        const policy = `default-src 'none'; script-src ${allow(script)}; style-src ${allow(style)}; img-src blob:; base-uri 'none'; form-action 'none'`;
        // Each has to be there once. If one were not, the page would lack its rules or its script, and nobody would notice.
        page.source = [
          [/\s*<script\b[^>]*\bsrc=[^>]*><\/script>/, ""],
          [/\s*<link\b[^>]*\brel="stylesheet"[^>]*>/, ""],
          [/(?<=<meta charset="utf-8" \/>)/, `\n    <meta http-equiv="Content-Security-Policy" content="${policy}" />`],
          [/(?=<\/head>)/, `  <style>${style}</style>\n  `],
          [/(?=<\/body>)/, `  <script>${script}</script>\n  `],
        ].reduce((text, [place, content]) => {
          const [before, after, more] = text.split(place!);
          if (after === undefined || more !== undefined) this.error(`${PAGE} must have one place for ${place}`);
          return `${before}${content}${after}`;
        }, String(page.source));
        for (const { fileName } of parts) delete bundle[fileName];
      },
    },
  };
}

/** Runs after the build of the website, and adds the page to it. */
export default defineConfig({
  plugins: [react(), oneFile()],
  publicDir: false,
  build: {
    target: "es2020",
    emptyOutDir: false,
    modulePreload: false,
    // Otherwise the styles would be inside the script, and the page's own rules would refuse them.
    cssCodeSplit: false,
    rolldownOptions: { input: PAGE, output: { format: "iife" } },
  },
});
