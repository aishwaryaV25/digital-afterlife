import { Dialog } from "@base-ui/react/dialog";
import { CheckIcon, CopyIcon, PrinterIcon } from "@phosphor-icons/react";
import { type ReactNode, useState } from "react";

import { Button } from "./kit";
import { complain } from "./toast";

interface SecretDialogProps {
  /** Shown while there is one. */
  secret: string | null;
  label: string;
  title: string;
  children: ReactNode;
  /** What a printed page says above and below the secret. */
  paper?: { title: string; text: ReactNode };
  onClose: () => void;
  /** Only when they say so. The dialog can also be closed without. */
  onSaved?: () => void;
}

/** Shows something that is never shown again. */
export function SecretDialog({ secret, label, title, children, paper, onClose, onSaved }: SecretDialogProps) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(secret ?? "");
      setCopied(true);
    } catch {
      complain("The browser did not allow copying. Select the key and copy it yourself.");
    }
  }

  return (
    <Dialog.Root
      open={secret !== null}
      // A stray click must not throw the key away.
      disablePointerDismissal
      onOpenChange={(open) => {
        if (open) return;
        setCopied(false);
        onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Backdrop className="scrim" />
        <Dialog.Popup className="dialog">
          <Dialog.Title>{title}</Dialog.Title>
          <Dialog.Description render={<div />}>{children}</Dialog.Description>
          <div className="key-row">
            <input
              className="input mono"
              aria-label={label}
              readOnly
              value={secret ?? ""}
              onFocus={(event) => event.target.select()}
            />
            <Button onClick={() => void copy()}>
              {copied ? <CheckIcon size={18} aria-hidden /> : <CopyIcon size={18} aria-hidden />}
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
          <div className="dialog-end">
            {paper && (
              <Button onClick={() => window.print()}>
                <PrinterIcon size={18} aria-hidden />
                Print it
              </Button>
            )}
            <Dialog.Close
              render={
                <Button look="primary" onClick={onSaved}>
                  I have saved it
                </Button>
              }
            />
          </div>
          {paper && (
            <div className="paper-sheet">
              <h1>{paper.title}</h1>
              <p className="paper-secret">{secret?.match(/^AGE-SECRET-KEY-(?:PQ-)?1|.{1,6}/g)?.map((group, index) => <span key={index}>{group}</span>)}</p>
              {paper.text}
            </div>
          )}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
