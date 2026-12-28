import { DownloadSimpleIcon } from "@phosphor-icons/react";
import { useEffect, useState } from "react";

import { StateMark } from "./kit";

interface RebuiltProps {
  name: string;
  type: string;
  content: Uint8Array<ArrayBuffer>;
  /** Undefined until it is known. */
  same: boolean | undefined;
}

/** A file made from pieces, to look at and to take away. */
export function Rebuilt({ name, type, content, same }: RebuiltProps) {
  const [address, setAddress] = useState<string>();
  useEffect(() => {
    const made = URL.createObjectURL(new Blob([content], { type }));
    setAddress(made);
    return () => URL.revokeObjectURL(made);
  }, [content, type]);
  if (!address) return null;
  return (
    <figure className="rebuilt">
      {type.startsWith("image/") && <img src={address} alt={`${name}, rebuilt from the pieces`} />}
      {type === "text/plain" && content.length < 2000 && <pre>{new TextDecoder().decode(content)}</pre>}
      <figcaption>
        {same !== undefined && (
          <StateMark tone={same ? "good" : "bad"}>
            {same ? "Exactly the same as your original" : "Not the same as your original"}
          </StateMark>
        )}
        <a href={address} download={name}>
          <DownloadSimpleIcon size={16} aria-hidden /> Download the rebuilt file
        </a>
      </figcaption>
    </figure>
  );
}
