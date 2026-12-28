import { type ChangeEvent, type DragEvent, useEffect, useState } from "react";

interface FileButtonProps {
  label: string;
  many?: boolean;
  /** Everything in a folder, also in the folders inside it. */
  folder?: boolean;
  accept?: string;
  plain?: boolean;
  busy?: boolean;
  onFiles: (files: File[]) => void;
}

export function FileButton({ label, many, folder, accept, plain, busy, onFiles }: FileButtonProps) {
  function pick(event: ChangeEvent<HTMLInputElement>) {
    const files = [...(event.target.files ?? [])];
    event.target.value = "";
    if (files.length > 0) onFiles(files);
  }
  return (
    <label className={plain ? "button large file-button" : "button primary large file-button"}>
      {label}
      <input
        type="file"
        className="hidden"
        multiple={many}
        accept={accept}
        disabled={busy}
        onChange={pick}
        {...(folder ? { webkitdirectory: "" } : {})}
      />
    </label>
  );
}

/** Files can be dropped anywhere on a part of the page. */
export const dropped = (onFiles: (files: File[]) => void) => ({
  onDragOver: (event: DragEvent) => event.preventDefault(),
  onDrop: (event: DragEvent) => {
    event.preventDefault();
    if (event.dataTransfer.files.length > 0) onFiles([...event.dataTransfer.files]);
  },
});

/** Something made here, ready to be saved. */
export function useAddress(content: string, type: string): string | undefined {
  const [address, setAddress] = useState<string>();
  useEffect(() => {
    const made = URL.createObjectURL(new Blob([content], { type }));
    setAddress(made);
    return () => URL.revokeObjectURL(made);
  }, [content, type]);
  return address;
}

interface FieldProps {
  label: string;
  value: string;
  example?: string;
  long?: boolean;
  onChange: (value: string) => void;
}

export function Field({ label, value, example, long, onChange }: FieldProps) {
  const shared = { className: "input", dir: "auto", value, placeholder: example };
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {long ? (
        <textarea {...shared} rows={6} onChange={(event) => onChange(event.target.value)} />
      ) : (
        <input {...shared} onChange={(event) => onChange(event.target.value)} />
      )}
    </label>
  );
}
