/** Who may do what. The vault enforces this; here it is only said in words. */

import type { Role } from "../api";

export const ROLES: { id: Role; name: string; can: string }[] = [
  { id: "archivist", name: "Archivist", can: "Preserves files, manages their own, and shares them." },
  { id: "reader", name: "Reader", can: "Sees and downloads only what is shared with them." },
  { id: "admin", name: "Admin", can: "Sees everything, runs checks and drills, and manages people." },
];

/** An answer that is not simply yes or no is a few words. */
export const ABILITIES: { what: string; reader: string | boolean; archivist: string | boolean; admin: string | boolean }[] = [
  { what: "Open and download files", reader: "Only shared ones", archivist: "Own and shared ones", admin: "All" },
  { what: "Check the history of the vault", reader: true, archivist: true, admin: true },
  { what: "Add files", reader: false, archivist: true, admin: true },
  { what: "Share or delete files", reader: false, archivist: "Only their own", admin: "All" },
  { what: "Let people in, or suspend them", reader: false, archivist: false, admin: true },
  { what: "Help someone who forgot their password", reader: false, archivist: false, admin: true },
  { what: "Make the recovery key", reader: false, archivist: false, admin: true },
];
