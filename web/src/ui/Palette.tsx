import { Autocomplete } from "@base-ui/react/autocomplete";
import { Dialog } from "@base-ui/react/dialog";
import { FileIcon, type Icon, MagnifyingGlassIcon } from "@phosphor-icons/react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { assets } from "../live";

export interface Command {
  id: string;
  label: string;
  hint?: string;
  Icon: Icon;
  run: () => void;
}

interface PaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  groups: { label: string; items: Command[] }[];
}

const MAC = /Mac|iPhone|iPad/.test(navigator.userAgent);
export const SHORTCUT = MAC ? "⌘K" : "Ctrl K";

/** Opens from anywhere with Ctrl K, also while typing. */
export function useShortcut(open: () => void): void {
  useEffect(() => {
    const pressed = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || !(MAC ? event.metaKey : event.ctrlKey) || event.altKey || event.shiftKey) return;
      event.preventDefault();
      open();
    };
    addEventListener("keydown", pressed);
    return () => removeEventListener("keydown", pressed);
  }, [open]);
}

export function Palette({ open, onOpenChange, groups }: PaletteProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="scrim" />
        <Dialog.Popup className="dialog palette" aria-label="Search and commands">
          <Search groups={groups} done={() => onOpenChange(false)} />
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function useSettled(value: string): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), 150);
    return () => clearTimeout(timer);
  }, [value]);
  return settled;
}

function Search({ groups, done }: Pick<PaletteProps, "groups"> & { done: () => void }) {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const typed = text.trim();
  const asked = useSettled(typed);
  const { data, isPlaceholderData } = useQuery(assets({ q: asked }, false, 0));
  const answered = data !== undefined && !isPlaceholderData && asked === typed;
  const words = typed.toLowerCase().split(/\s+/);
  const matches = (text: string) => words.every((word) => text.toLowerCase().includes(word));

  // Until the answer to what was typed arrives, the previous one stays, but only where it fits. Otherwise pressing Enter
  // quickly would open something else.
  const found = (data?.items ?? []).filter((item) => answered || matches(`${item.title} ${item.latest.filename}`));
  const files = found.slice(0, typed ? 8 : 4).map(
    (item): Command => ({
      id: item.id,
      label: item.title,
      hint: item.latest.filename,
      Icon: FileIcon,
      run: () => void navigate({ to: "/asset/$id", params: { id: item.id }, search: {} }),
    }),
  );
  const matching = groups.map(({ label, items }) => ({
    label,
    items: items.filter((item) => matches(item.label)),
  }));
  const ofFiles = { label: typed ? "Files" : "Newest files", items: files };
  // Files arrive later than the rest. Below it, they do not push away what is about to be chosen.
  const shown = (typed ? [...matching, ofFiles] : [ofFiles, ...matching]).filter(({ items }) => items.length);

  return (
    <Autocomplete.Root
      inline
      open
      mode="none"
      autoHighlight="always"
      items={shown}
      value={text}
      onValueChange={(value, { reason }) => {
        // Choosing something would otherwise write its name into the box while the dialog closes.
        if (reason !== "item-press") setText(value);
      }}
      itemToStringValue={(item: Command) => item.label}
    >
      <label className="palette-search">
        <MagnifyingGlassIcon size={20} aria-hidden />
        <Autocomplete.Input aria-label="Search files, pages and actions" placeholder="Find a file, a page or an action" />
      </label>
      <Autocomplete.Empty className="palette-empty">
        {answered ? "Nothing matches. Try fewer words, or part of a file name." : "Searching"}
      </Autocomplete.Empty>
      <Autocomplete.List className="palette-list">
        {(group: (typeof shown)[number]) => (
          <Autocomplete.Group key={group.label} items={group.items}>
            <Autocomplete.GroupLabel className="popup-label">{group.label}</Autocomplete.GroupLabel>
            <Autocomplete.Collection>
              {({ id, label, hint, Icon, run }: Command) => (
                <Autocomplete.Item
                  key={id}
                  value={{ id, label, hint, Icon, run }}
                  className="item"
                  onClick={() => {
                    done();
                    run();
                  }}
                >
                  <Icon size={18} aria-hidden />
                  <span className="palette-name">{label}</span>
                  {hint && <span className="quiet small">{hint}</span>}
                </Autocomplete.Item>
              )}
            </Autocomplete.Collection>
          </Autocomplete.Group>
        )}
      </Autocomplete.List>
    </Autocomplete.Root>
  );
}
