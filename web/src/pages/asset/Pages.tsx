import { getDocument, GlobalWorkerOptions, type PDFDocumentProxy } from "pdfjs-dist";
import worker from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { useEffect, useRef, useState } from "react";

import { count } from "../../lib/format";
import { Bones, Button, Notice } from "../../ui/kit";

GlobalWorkerOptions.workerSrc = worker;

/** A PDF as pictures of its pages. Scripts and forms in it are never run. */
export default function Pages({ content, name }: { content: Uint8Array<ArrayBuffer>; name: string }) {
  const [document, setDocument] = useState<PDFDocumentProxy | null>(null);
  const [number, setNumber] = useState(1);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    // It takes the bytes away with it, so give it some of its own.
    const loading = getDocument({ data: content.slice(), enableXfa: false, useWasm: false, stopAtErrors: false });
    loading.promise.then(setDocument, () => setFailed(true));
    return () => void loading.destroy();
  }, [content]);

  if (failed) return <Notice tone="warn">The file is intact, but this browser cannot show it. Download it to open it elsewhere.</Notice>;
  if (!document) return <Bones lines={6} />;
  return (
    <>
      <Page document={document} number={number} name={name} />
      {document.numPages > 1 && (
        <nav className="pager" aria-label="Pages of this document">
          <Button disabled={number === 1} onClick={() => setNumber(number - 1)}>
            Previous page
          </Button>
          <span aria-live="polite">
            Page {count(number)} of {count(document.numPages)}
          </span>
          <Button disabled={number === document.numPages} onClick={() => setNumber(number + 1)}>
            Next page
          </Button>
        </nav>
      )}
    </>
  );
}

function Page({ document, number, name }: { document: PDFDocumentProxy; number: number; name: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  /** What became of which page. While it is about another one, nothing is known about this one yet. */
  const [result, setResult] = useState<{ number: number; text: string | null }>({ number: 0, text: "" });
  const text = result.number === number ? result.text : "";
  useEffect(() => {
    let stopped = false;
    // The page before must not be seen under the number of this one. Setting the width clears it.
    if (canvas.current) canvas.current.width = Math.max(1, canvas.current.width);
    let stop = () => {};
    void (async () => {
      const page = await document.getPage(number);
      const words = await page.getTextContent();
      if (stopped || !canvas.current) return;
      setResult({ number, text: words.items.map((item) => ("str" in item ? item.str + (item.hasEOL ? "\n" : "") : "")).join("") });
      const viewport = page.getViewport({ scale: (900 / page.getViewport({ scale: 1 }).width) * Math.min(devicePixelRatio, 2) });
      canvas.current.width = viewport.width;
      canvas.current.height = viewport.height;
      const drawing = page.render({ canvas: canvas.current, viewport });
      stop = () => drawing.cancel();
      await drawing.promise;
    })().catch(() => {
      // Turning to another page stops the drawing of this one, which is no failure.
      if (!stopped) setResult({ number, text: null });
    });
    return () => {
      stopped = true;
      stop();
    };
  }, [document, number]);
  return (
    <>
      {text === null && <Notice tone="warn">This browser cannot show page {count(number)}. Download the file to see it.</Notice>}
      <canvas
        ref={canvas}
        className="preview paper"
        role="img"
        aria-label={`Page ${number} of ${name}`}
        hidden={text === null}
      />
      {text?.trim() && (
        <details className="more small">
          <summary>Text of this page</summary>
          <p className="page-text">{text}</p>
        </details>
      )}
    </>
  );
}
