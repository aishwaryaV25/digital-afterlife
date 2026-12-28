/**
 * One memory a day, kept in this browser and nowhere else. Because a browser can lose what it keeps, a whole year can be
 * saved as a book: a page that anyone can read, and from which everything can be brought back.
 */

export interface Day {
  /** "2026-12-28", as the calendar on the wall says it, whatever the time zone. */
  date: string;
  question: string;
  words: string;
  photo?: Blob;
  voice?: Blob;
  changed: number;
}

const LENGTH = 86_400_000;
const at = (date: string) => Date.parse(`${date}T00:00:00Z`);

export const today = () => new Date().toLocaleDateString("sv");
export const move = (date: string, days: number) => new Date(at(date) + days * LENGTH).toISOString().slice(0, 10);
export const isDate = (date: string) => /^\d{4}-\d\d-\d\d$/.test(date) && !Number.isNaN(at(date)) && move(date, 0) === date;
export const inWords = (date: string) => new Intl.DateTimeFormat("en", { dateStyle: "long", timeZone: "UTC" }).format(at(date));
/** Monday is 0. */
export const weekday = (date: string) => (new Date(at(date)).getUTCDay() + 6) % 7;
export const dayNumber = (date: string) => at(date) / LENGTH;

/** Every day of a year, month by month. */
export function months(year: number): string[][] {
  const all: string[][] = Array.from({ length: 12 }, () => []);
  for (let date = `${year}-01-01`; date.startsWith(`${year}`); date = move(date, 1)) all[Number(date.slice(5, 7)) - 1]!.push(date);
  return all;
}

/** How much a day holds: words, a photo, a voice. */
export const level = (day?: Day) => (day ? Number(day.words.trim() !== "") + Number(Boolean(day.photo)) + Number(Boolean(day.voice)) : 0);

export function holds(day?: Day): string {
  const parts = day ? [day.words.trim() && "words", day.photo && "a photo", day.voice && "a voice"].filter(Boolean) : [];
  return parts.length > 0 ? parts.join(", ") : "nothing yet";
}

/** Days in a row: the longest ever, and the one still going. Today may still be empty without ending it. */
export function rows(dates: Iterable<string>, now: string): { longest: number; current: number } {
  const filled = new Set(dates);
  let longest = 0;
  for (const date of filled) {
    if (filled.has(move(date, -1))) continue;
    let length = 1;
    while (filled.has(move(date, length))) length += 1;
    longest = Math.max(longest, length);
  }
  let current = 0;
  for (let date = filled.has(now) ? now : move(now, -1); filled.has(date); date = move(date, -1)) current += 1;
  return { longest, current };
}

/** The same day in other years, the latest first. */
export const sameDay = (days: Iterable<Day>, date: string) =>
  [...days].filter((day) => day.date !== date && day.date.slice(5) === date.slice(5)).sort((a, b) => b.date.localeCompare(a.date));

/* --- where it is kept ---------------------------------------------------------------------------------- */

const finished = <T>(request: IDBRequest<T>) =>
  new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error!);
  });

let opened: Promise<IDBDatabase> | undefined;

function open(): Promise<IDBDatabase> {
  opened ??= (async () => {
    const request = indexedDB.open("afterlife-year", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("days", { keyPath: "date" });
    return finished(request);
  })();
  // So that it can be tried again.
  opened.catch(() => (opened = undefined));
  return opened;
}

/** Finished only when the browser has really written it. */
async function write(work: (days: IDBObjectStore) => void): Promise<void> {
  const change = (await open()).transaction("days", "readwrite");
  work(change.objectStore("days"));
  await new Promise<void>((resolve, reject) => {
    change.oncomplete = () => resolve();
    change.onerror = change.onabort = () => reject(change.error!);
  });
}

export const readDays = async (): Promise<Day[]> => finished((await open()).transaction("days").objectStore("days").getAll());

/** A day with nothing in it is not kept. */
export const keepDays = (changed: readonly Day[]) =>
  write((days) => {
    for (const day of changed) {
      if (level(day) > 0) days.put(day);
      else days.delete(day.date);
    }
  });

export const forgetDays = () => write((days) => void days.clear());

/** Something made elsewhere on this website goes to what the day already holds. */
export function join(day: Day | undefined, more: Omit<Day, "changed">): Day {
  return {
    ...more,
    question: day?.question ?? more.question,
    words: [day?.words.trim(), more.words.trim()].filter(Boolean).join("\n\n"),
    photo: day?.photo ?? more.photo,
    voice: day?.voice ?? more.voice,
    changed: Date.now(),
  };
}

/* --- photos and the book ------------------------------------------------------------------------------- */

/** Smaller, so that a year fits. Drawing it again also leaves out the place where it was taken. */
export async function smaller(photo: Blob, most = 1600): Promise<Blob> {
  const image = await createImageBitmap(photo);
  const scale = Math.min(1, most / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(image.width * scale));
  canvas.height = Math.max(1, Math.round(image.height * scale));
  const pen = canvas.getContext("2d")!;
  pen.fillStyle = "#fff";
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close();
  return new Promise((resolve, reject) =>
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("The photo could not be drawn."))), "image/jpeg", 0.85),
  );
}

export const asText = (blob: Blob) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => reject(reader.error!);
    reader.readAsDataURL(blob);
  });

/** Not with fetch, which the rules of this website do not allow for such addresses. */
export function asBlob(address: string): Blob {
  const [, type, content] = /^data:([^;,]*);base64,(.*)$/s.exec(address)!;
  return new Blob([Uint8Array.from(atob(content!), (letter) => letter.charCodeAt(0))], { type });
}

/** Only the two kinds that this website puts into a book. */
export function fromText(address: string | null | undefined): Blob | undefined {
  if (!address || !/^data:(image\/jpeg|audio\/wav);base64,/.test(address)) return undefined;
  try {
    return asBlob(address);
  } catch {
    return undefined;
  }
}

/** The days in a book, or null if it is not one. Nothing in it is run or loaded. */
export function readBook(html: string): Day[] | null {
  const book = new DOMParser().parseFromString(html, "text/html");
  const days = [...book.querySelectorAll<HTMLElement>("section[data-date]")].map(
    (part): Day => ({
      date: part.dataset.date!,
      question: part.dataset.question ?? "",
      words: part.dataset.words ?? "",
      photo: fromText(part.querySelector("img")?.getAttribute("src")),
      voice: fromText(part.querySelector("audio")?.getAttribute("src")),
      changed: Date.now(),
    }),
  );
  const good = days.filter((day) => isDate(day.date) && level(day) > 0);
  return good.length > 0 ? good : null;
}
