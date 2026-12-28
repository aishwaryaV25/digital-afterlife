import { CaretDownIcon, GlobeIcon } from "@phosphor-icons/react";
import { useDeferredValue, useEffect, useId, useRef, useState } from "react";

import { find, LANGUAGES, RIGHT_TO_LEFT } from "../lib/languages";

interface LanguagePickerProps {
  code: string;
  /** "Language" and the question above the search, in the current language. */
  label: string;
  ask: string;
  onPick: (code: string) => void;
}

/** Finds a language by its name, or by the country or Indian state where it is read. */
export function LanguagePicker({ code, label, ask, onPick }: LanguagePickerProps) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const { languages, places } = find(useDeferredValue(typed));
  const id = useId();
  const opener = useRef<HTMLButtonElement>(null);
  const search = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (open) search.current?.focus();
  }, [open]);

  function close() {
    setOpen(false);
    setTyped("");
    opener.current?.focus();
  }

  const choice = (one: string) => (
    <button
      key={one}
      type="button"
      className="tongue"
      lang={one}
      dir={RIGHT_TO_LEFT.has(one) ? "rtl" : "ltr"}
      aria-pressed={one === code}
      onClick={() => {
        onPick(one);
        close();
      }}
    >
      {LANGUAGES[one]}
    </button>
  );

  return (
    <div className="languages" onKeyDown={(event) => event.key === "Escape" && open && close()}>
      <button
        ref={opener}
        type="button"
        className="button large"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => (open ? close() : setOpen(true))}
      >
        <GlobeIcon size={20} aria-hidden />
        {label}: {LANGUAGES[code]}
        <CaretDownIcon size={16} aria-hidden />
      </button>
      <div id={id} className="languages-list" hidden={!open}>
        <label htmlFor={`${id}-search`}>{ask}</label>
        <input
          ref={search}
          id={`${id}-search`}
          type="search"
          className="input"
          autoComplete="off"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
        {languages.length > 0 && <div className="tongues">{languages.map(choice)}</div>}
        {places.length > 0 && (
          <ul lang="en" dir="ltr">
            {places.map(({ name, here, missing }) => (
              <li key={name}>
                <strong>{name}</strong>
                {here.length > 0 && <div className="tongues">{here.map(choice)}</div>}
                {missing.length > 0 && <p className="quiet">Not here yet: {missing.join(", ")}</p>}
              </li>
            ))}
          </ul>
        )}
        {(places.some(({ missing }) => missing.length > 0) || languages.length + places.length === 0) && (
          <p lang="en" dir="ltr">
            Your language is not here yet? Your browser can often translate this page: look for “Translate” in its menu.
          </p>
        )}
      </div>
    </div>
  );
}
