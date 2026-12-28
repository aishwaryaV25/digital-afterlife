import { getBytes } from "../api";
import { fingerprint } from "./proof";

/** The bytes of a file, if they are the right ones. */
export async function fetchChecked(path: string, sha256: string): Promise<Uint8Array<ArrayBuffer>> {
  const content = await getBytes(path);
  if ((await fingerprint(new Blob([content]))) !== sha256) {
    throw new Error("What arrived here does not match the fingerprint of this file, so it is not shown.");
  }
  return content;
}
