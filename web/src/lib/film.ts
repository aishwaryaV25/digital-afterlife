/**
 * The film of a year. It is worked out from the time alone, so any moment of it can be drawn. The clock is that of the
 * sound, so voices and pictures cannot drift apart, and both stop when somebody looks at another window.
 */

import { type Camera, chartPlaces, drawFar, drawNight, drawStar, lines, look, say, type Star, starsOf, writing } from "./sky";
import { type Day, inWords, level } from "./year";

export const WIDTH = 720;
export const HEIGHT = 1280;
const OPENING = 5;
const RISING = 2.5;
const ENDING = 6;
const MOST = 9;

export interface Scene {
  day: Day;
  star: Star;
  start: number;
  length: number;
  photo?: ImageBitmap;
  voice?: AudioBuffer;
}

export interface Film {
  year: number;
  count: number;
  stars: Star[];
  scenes: Scene[];
  length: number;
}

/** Spread over the whole year, and from each part of it the day that holds the most. */
export function choose(days: readonly Day[], most = MOST): Day[] {
  if (days.length <= most) return [...days];
  return Array.from({ length: most }, (_, part) => {
    const from = Math.floor((part * days.length) / most);
    const to = Math.floor(((part + 1) * days.length) / most);
    return days.slice(from, to).reduce((best, day) => {
      const more = level(day) - level(best) || Math.min(day.words.length, 160) - Math.min(best.words.length, 160);
      return more > 0 ? day : best;
    });
  });
}

/** Long enough to read, and to hear the beginning of a voice. */
export const lasts = (words: string, voice = 0) => Math.max(Math.min(8, Math.max(4, 2.5 + words.length / 18)), Math.min(12, voice && voice + 1));

export async function prepare(year: number, days: ReadonlyMap<string, Day>, sound: BaseAudioContext, told?: readonly Day[]): Promise<Film> {
  await document.fonts.ready;
  const inYear = [...days.values()].filter((day) => day.date.startsWith(`${year}`)).sort((a, b) => a.date.localeCompare(b.date));
  const stars = starsOf(year, days);
  let start = OPENING + RISING;
  const scenes: Scene[] = [];
  for (const day of told ?? choose(inYear)) {
    // A photo or a voice that cannot be read is left out, and the film goes on.
    const photo = day.photo && (await createImageBitmap(day.photo).catch(() => undefined));
    const voice = day.voice && (await sound.decodeAudioData(await day.voice.arrayBuffer()).catch(() => undefined));
    const length = lasts(day.words, voice?.duration);
    scenes.push({ day, star: stars.find(({ date }) => date === day.date)!, start, length, photo, voice });
    start += length;
  }
  return { year, count: inYear.length, stars, scenes, length: start + ENDING };
}

const smooth = (value: number) => {
  const part = Math.max(0, Math.min(1, value));
  return part * part * (3 - 2 * part);
};
const between = (from: number, to: number, part: number) => from + (to - from) * part;

/** Slowly around the whole sky, and close to a star while its day is told. */
function cameraAt({ scenes, length }: Film, time: number): Camera {
  const camera: Camera = { at: { x: 0, y: 0, z: 0 }, yaw: time * 0.09, pitch: 0.55, far: 2.5 };
  const scene = scenes.findLast(({ start }) => start <= time);
  if (!scene || time > length - ENDING + 1) return camera;
  const before = scenes[scenes.indexOf(scene) - 1];
  const part = smooth((time - scene.start) / 1.6);
  const from = before?.star ?? camera.at;
  const leaving = scene === scenes.at(-1) ? 1 - smooth((time - scene.start - scene.length + 0.6) / 1.6) : 1;
  const near = (before ? 1 : part) * leaving;
  // Between two stars it steps back a little, as one would to see where to go next.
  const back = before ? Math.sin(Math.PI * part) * 0.7 : 0;
  camera.at = {
    x: between(from.x, scene.star.x, part) * leaving,
    y: between(from.y, scene.star.y, part) * leaving,
    z: between(from.z, scene.star.z, part) * leaving,
  };
  camera.far = between(2.5, 0.62, near) + back;
  return camera;
}

const plans = new WeakMap<Film, { chart: { x: number; y: number }[]; end: { x: number; y: number }[] }>();

export function draw(pen: CanvasRenderingContext2D, film: Film, time: number) {
  let plan = plans.get(film);
  if (!plan) {
    plan = {
      chart: chartPlaces(film.year, { x: 40, y: 290, width: WIDTH - 80, height: 920 }),
      end: writing(String(film.year), film.stars.length, WIDTH, HEIGHT),
    };
    plans.set(film, plan);
  }
  drawNight(pen, WIDTH, HEIGHT);
  const camera = cameraAt(film, time);
  const rising = smooth((time - OPENING) / RISING);
  const ending = smooth((time - (film.length - ENDING) - 0.5) / 2);
  drawFar(pen, WIDTH, HEIGHT, camera.yaw, time, rising);
  const scene = film.scenes.find(({ start, length }) => time >= start && time < start + length);
  // The other stars step back while a day is told, so that its words can be read.
  const told = scene ? smooth((time - scene.start - 0.6) / 0.8) * (1 - smooth((time - scene.start - scene.length + 0.5) / 0.5)) : 0;
  film.stars.forEach((star, index) => {
    const lit = smooth((time - 0.8 - (index / film.stars.length) * (OPENING - 1.6)) / 0.35);
    const sky = look(star, camera, WIDTH, HEIGHT);
    const chart = plan.chart[index]!;
    const end = plan.end[index]!;
    // What is behind the camera comes from outside the picture.
    const there = sky.scale > 0 ? sky : { x: WIDTH / 2 + star.x * 4000, y: HEIGHT / 2 + star.y * 4000, scale: 300 };
    const x = between(between(chart.x, there.x, rising), end.x, ending);
    const y = between(between(chart.y, there.y, rising), end.y, ending);
    const inSky = Math.min(16, there.scale * (star.level > 0 ? 0.0105 : 0.004));
    const size = between(between(8.5, inSky, rising), 5.5, ending) * (star.level > 0 ? between(1, 1 + 0.6 * Math.sin(Math.PI * lit), 1 - rising) : 1);
    if (lit < 1 && star.level > 0) drawStar(pen, x, y, 8.5, 0);
    const away = star === scene?.star ? 1 : 1 - told * 0.65;
    const flat = Math.max(1 - rising, ending);
    // The year is written by all days, and those with a memory shine in it.
    drawStar(pen, x, y, size, star.level, away * (star.level > 0 ? lit : between(1, 0.6, rising)), flat > 0.5 ? 0.6 : 1);
  });

  const title = 1 - smooth((time - OPENING) / 0.8);
  say(pen, String(film.year), WIDTH / 2, 230, 150, { weight: 800, strength: smooth(time / 0.8) * title });
  for (const scene of film.scenes) tell(pen, scene, time - scene.start);
  const words = smooth((time - (film.length - ENDING) - 2.2) / 0.8);
  say(pen, film.count === 1 ? "1 day remembered" : `${film.count} days remembered`, WIDTH / 2, HEIGHT * 0.62, 50, { weight: 650, strength: words });
  say(pen, "Digital Afterlife", WIDTH / 2, HEIGHT * 0.67, 26, { color: "#a5b6bf", strength: words });
}

/** One day: its photo, its date and its words. */
function tell(pen: CanvasRenderingContext2D, { day, photo, voice, length }: Scene, time: number) {
  const strength = smooth((time - 0.9) / 0.6) * (1 - smooth((time - length + 0.5) / 0.5));
  if (time < 0 || time > length || strength <= 0) return;
  let y = 770;
  if (photo) {
    const scale = Math.min(600 / photo.width, 520 / photo.height);
    const [width, height] = [photo.width * scale, photo.height * scale];
    pen.save();
    pen.globalAlpha = strength;
    pen.translate(WIDTH / 2, 430 + (1 - strength) * 30);
    // Comes a little nearer the whole time, so that it does not stand still.
    pen.scale(1 + time * 0.006, 1 + time * 0.006);
    pen.beginPath();
    pen.roundRect(-width / 2, -height / 2, width, height, 14);
    pen.clip();
    pen.drawImage(photo, -width / 2, -height / 2, width, height);
    pen.restore();
  }
  say(pen, inWords(day.date), WIDTH / 2, y, 30, { color: "#ffcf5c", weight: 600, strength });
  y += 62;
  pen.font = `600 42px "Archivo Variable", "Segoe UI", system-ui, sans-serif`;
  const rows = lines(day.words, (line) => pen.measureText(line).width < WIDTH - 110, 6);
  rows.forEach((row, index) => say(pen, row, WIDTH / 2, y + index * 56, 42, { weight: 600, strength: strength * smooth((time - 1.1 - index * 0.35) / 0.6) }));
  if (voice) {
    // The voice as it was, not an invented wave.
    const sound = voice.getChannelData(0);
    const base = y + rows.length * 56 + 40;
    for (let bar = 0; bar < 48; bar += 1) {
      const from = Math.floor((bar / 48) * sound.length);
      let loud = 0;
      for (let step = 0; step < 60; step += 1) loud = Math.max(loud, Math.abs(sound[from + Math.floor((step / 60) * (sound.length / 48))] ?? 0));
      const heard = (time - 0.8) / voice.duration > bar / 48;
      pen.globalAlpha = strength * (heard ? 1 : 0.35);
      pen.fillStyle = "#7dbcf2";
      const tall = 4 + loud * 60;
      pen.fillRect(WIDTH / 2 - 216 + bar * 9, base - tall / 2, 5, tall);
    }
    pen.globalAlpha = 1;
  }
}

/* --- sound --------------------------------------------------------------------------------------------- */

/** These five sound well together in any order. */
const NOTES = [0, 2, 4, 7, 9];
const tone = (step: number) => 220 * 2 ** ((NOTES[step % 5]! + 12 * Math.floor(step / 5)) / 12);

/** Quiet notes made here, so nobody's music is borrowed, and above them the voices. */
export function play(film: Film, sound: AudioContext, out: AudioNode, begin: number) {
  const note = (when: number, height: number, loud: number, long: number) => {
    const string = sound.createOscillator();
    const volume = sound.createGain();
    string.type = "triangle";
    string.frequency.value = height;
    volume.gain.setValueAtTime(0, begin + when);
    volume.gain.linearRampToValueAtTime(loud, begin + when + Math.min(0.02 + long * 0.2, 1));
    volume.gain.exponentialRampToValueAtTime(0.0001, begin + when + long);
    string.connect(volume).connect(out);
    string.start(begin + when);
    string.stop(begin + when + long);
  };
  // One note for a lit day, but never so many that it becomes noise.
  const lit = film.stars.map((star, index) => ({ ...star, index })).filter((star) => star.level > 0);
  const every = Math.max(1, Math.ceil(lit.length / 32));
  lit.filter((_, at) => at % every === 0).forEach((star, at) => note(0.8 + (star.index / film.stars.length) * (OPENING - 1.6), tone((at * 3) % 13 + 5), 0.05 + star.level * 0.015, 0.9));
  for (let time = OPENING, turn = 0; time < film.length - 1; time += 4, turn += 1) {
    const spoken = film.scenes.some(({ voice, start, length }) => voice && start < time + 4 && start + length > time);
    for (const part of [0, 2, 4]) note(time + part * 0.12, tone(((turn * 2) % 5) + part) / 2, spoken ? 0.018 : 0.06, Math.min(5, film.length - time));
  }
  for (const { voice, start, length } of film.scenes) {
    if (!voice) continue;
    const source = sound.createBufferSource();
    const volume = sound.createGain();
    source.buffer = voice;
    volume.gain.setValueAtTime(1, begin + start + length - 0.8);
    volume.gain.linearRampToValueAtTime(0, begin + start + length - 0.1);
    source.connect(volume).connect(out);
    source.start(begin + start + 0.8, 0, length - 0.8);
  }
}

/** For people who have no dots yet. The page says that it is an example. */
export function example(year: number): { days: Map<string, Day>; told: Day[] } {
  const stories: Record<string, string> = {
    "01-14": "Grandfather showed me how to sharpen a pencil with a knife.",
    "03-08": "The whole street without light. We sat on the roof and counted stars.",
    "05-21": "She laughed so hard that the tea came out of her nose.",
    "08-02": "First rain. Everybody stopped working and went to the door.",
    "11-09": "I found the letter he wrote before I was born.",
  };
  const days = new Map<string, Day>();
  for (let index = 0; index < 340; index += 1) {
    const date = new Date(Date.UTC(year, 0, 1 + index)).toISOString().slice(0, 10);
    const much = (index * 7919 + index * index * 31) % 11;
    const words = stories[date.slice(5)];
    if (!words && much < 5) continue;
    const something = new Blob();
    days.set(date, { date, question: "", words: words ?? ".", changed: 0, photo: words || much > 7 ? something : undefined, voice: words || much > 9 ? something : undefined });
  }
  return { days, told: [...days.values()].filter(({ date }) => stories[date.slice(5)]) };
}
