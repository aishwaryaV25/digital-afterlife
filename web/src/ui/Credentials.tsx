import { useId, useState } from "react";

import { Button } from "./kit";

interface PasswordFieldProps {
  name: string;
  label: string;
  hint?: string;
  /** Tells the browser's password manager whether to fill one in or to suggest one. */
  fresh?: boolean;
  wrong?: boolean;
}

export function PasswordField({ name, label, hint, fresh, wrong }: PasswordFieldProps) {
  const id = useId();
  const [shown, setShown] = useState(false);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="key-row">
        <input
          id={id}
          name={name}
          className="input"
          type={shown ? "text" : "password"}
          autoComplete={fresh ? "new-password" : "current-password"}
          autoCapitalize="none"
          spellCheck={false}
          maxLength={200}
          aria-invalid={wrong || undefined}
          aria-describedby={hint ? `${id}-hint` : undefined}
        />
        <Button onClick={() => setShown(!shown)}>
          {shown ? "Hide" : "Show"}
          <span className="hidden"> what is typed in {label}</span>
        </Button>
      </div>
      {hint && (
        <span className="hint" id={`${id}-hint`}>
          {hint}
        </span>
      )}
    </div>
  );
}

interface EmailFieldProps {
  value?: string | null;
  hint?: string;
  wrong?: boolean;
}

export function EmailField({ value, hint, wrong }: EmailFieldProps) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>Email address</label>
      <input
        id={id}
        name="email"
        className="input"
        type="email"
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        maxLength={254}
        defaultValue={value ?? ""}
        aria-invalid={wrong || undefined}
        aria-describedby={hint ? `${id}-hint` : undefined}
      />
      {hint && (
        <span className="hint" id={`${id}-hint`}>
          {hint}
        </span>
      )}
    </div>
  );
}

export const NEW_PASSWORD = "At least 12 characters. Four words that have nothing to do with each other work well.";
export const ONLY_A_NAME = "Only used to sign in. The vault never sends you anything.";

export const typed = (form: HTMLFormElement, name: string) => String(new FormData(form).get(name) ?? "");
