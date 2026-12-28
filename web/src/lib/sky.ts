/**
 * A year as stars. Drawn with the plain 2D canvas, so that it also works on computers without a graphics card, and so
 * that the same drawing can be a film, a sky to turn, and a picture to share.
 */

import { type Day, level, months, weekday } from "./year";

export interface Point {
  x: number;
  y: number;
  z: number;
}

export interface Star extends Point {
  date: string;
  level: number;
}

export interface Camera {
  at: Point;
  yaw: number;
  pitch: number;
  far: number;
}

export interface Seen {
  x: number;
  y: number;
  /** How big something is there. Zero means behind the camera. */
  scale: number;
}

const COLORS = ["#2b3f4b", "#4f82ad", "#7dbcf2", "#ffcf5c"];
export const NIGHT = "#0b161d";
const FONT = `"Archivo Variable", "Segoe UI", system-ui, sans-serif`;

/** Always the same for the same number, so that a star stays where it was yesterday. */
const chance = (seed: number) => {
  const value = Math.sin(seed * 127.1 + 311.7) * 43_758.5453;
  return value - Math.floor(value);
};

/** A spiral from the first day in the middle to the last one outside. */
export function starsOf(year: number, days: ReadonlyMap<string, Day>): Star[] {
  const dates = months(year).flat();
  return dates.map((date, index) => {
    const part = index / dates.length;
    const turn = part * Math.PI * 4.4 + chance(index) * 0.5;
    const away = 0.18 + part * 0.95 + (chance(index + 400) - 0.5) * 0.16;
    return { date, level: level(days.get(date)), x: Math.cos(turn) * away, y: (chance(index + 800) - 0.5) * 0.42, z: Math.sin(turn) * away };
  });
}

export function look(point: Point, { at, yaw, pitch, far }: Camera, width: number, height: number): Seen {
  const x = point.x - at.x;
  const y = point.y - at.y;
  const z = point.z - at.z;
  const side = x * Math.cos(yaw) - z * Math.sin(yaw);
  const deep = x * Math.sin(yaw) + z * Math.cos(yaw);
  const up = y * Math.cos(pitch) - deep * Math.sin(pitch);
  const distance = far + y * Math.sin(pitch) + deep * Math.cos(pitch);
  if (distance < 0.08) return { x: 0, y: 0, scale: 0 };
  const scale = Math.min(width, height) / distance;
  return { x: width / 2 + side * scale, y: height / 2 + up * scale, scale };
}

/* --- drawing ------------------------------------------------------------------------------------------- */

const glows = new Map<number, HTMLCanvasElement>();

/** A soft light, drawn once for each colour, because blurring hundreds of stars again and again is slow. */
function glow(kind: number): HTMLCanvasElement {
  let light = glows.get(kind);
  if (!light) {
    light = document.createElement("canvas");
    light.width = light.height = 64;
    const pen = light.getContext("2d")!;
    // Falls off quickly at first and then slowly, as light does.
    const fade = pen.createRadialGradient(32, 32, 0, 32, 32, 32);
    fade.addColorStop(0, `${COLORS[kind]}cc`);
    fade.addColorStop(0.2, `${COLORS[kind]}55`);
    fade.addColorStop(0.5, `${COLORS[kind]}16`);
    fade.addColorStop(1, `${COLORS[kind]}00`);
    pen.fillStyle = fade;
    pen.fillRect(0, 0, 64, 64);
    glows.set(kind, light);
  }
  return light;
}

export function drawStar(pen: CanvasRenderingContext2D, x: number, y: number, size: number, kind: number, strength = 1, shine = 1) {
  if (size <= 0 || strength <= 0) return;
  const wide = size * (3 + kind) * shine;
  pen.globalAlpha = Math.min(1, strength);
  if (kind > 0 && shine > 0) pen.drawImage(glow(kind), x - wide, y - wide, wide * 2, wide * 2);
  pen.fillStyle = COLORS[kind]!;
  pen.beginPath();
  pen.arc(x, y, size, 0, Math.PI * 2);
  pen.fill();
  if (kind > 0 && shine === 1) {
    // White in the middle, which makes a dot a star.
    pen.fillStyle = "#ffffff";
    pen.globalAlpha = Math.min(1, strength) * 0.8;
    pen.beginPath();
    pen.arc(x, y, size * 0.45, 0, Math.PI * 2);
    pen.fill();
  }
  pen.globalAlpha = 1;
}

export function drawNight(pen: CanvasRenderingContext2D, width: number, height: number) {
  pen.fillStyle = NIGHT;
  pen.fillRect(0, 0, width, height);
}

/** Far stars that are nobody's day. They hardly move, which makes the near ones look near. */
export function drawFar(pen: CanvasRenderingContext2D, width: number, height: number, turn: number, time: number, strength = 1) {
  pen.fillStyle = "#c9dcea";
  for (let index = 0; index < 260; index += 1) {
    const x = (((chance(index + 2000) - turn * 0.12) % 1) + 1) % 1;
    const twinkle = 0.65 + 0.35 * Math.sin(time * (0.6 + chance(index + 2600) * 1.6) + index);
    const size = 0.5 + chance(index + 2900) ** 4 * 1.7;
    pen.globalAlpha = strength * twinkle * (0.15 + 0.5 * chance(index + 2300));
    pen.fillRect(x * width, chance(index + 3200) * height, size, size);
  }
  pen.globalAlpha = 1;
}

/** Where each day of the chart is, with some months beside each other and the rest below. */
export function chartPlaces(year: number, box: { x: number; y: number; width: number; height: number }, beside = 3): { x: number; y: number }[] {
  const across = box.width / beside;
  const down = box.height / (12 / beside);
  const step = Math.min(across / 6.8, down / 8.4);
  return months(year).flatMap((dates, month) =>
    dates.map((date, index) => {
      const place = weekday(dates[0]!) + index;
      return {
        x: box.x + (month % beside) * across + (across - step * 5) / 2 + Math.floor(place / 7) * step,
        y: box.y + Math.floor(month / beside) * down + (down - step * 6) / 2 + weekday(date) * step,
      };
    }),
  );
}

/** Where the days stand when together they write something, such as the year. */
export function writing(text: string, count: number, width: number, height: number): { x: number; y: number }[] {
  const paper = document.createElement("canvas");
  paper.width = 320;
  paper.height = 110;
  const pen = paper.getContext("2d", { willReadFrequently: true })!;
  pen.font = `800 120px ${FONT}`;
  pen.textAlign = "center";
  pen.textBaseline = "middle";
  pen.fillText(text, 160, 60, 310);
  const { data } = pen.getImageData(0, 0, 320, 110);
  const filled: { x: number; y: number }[] = [];
  for (let y = 0; y < 110; y += 3) for (let x = 0; x < 320; x += 3) if (data[(y * 320 + x) * 4 + 3]! > 128) filled.push({ x, y });
  const scale = (width * 0.86) / 320;
  return Array.from({ length: count }, (_, index) => {
    const point = filled[Math.floor((index * filled.length) / count)] ?? { x: 160, y: 55 };
    return { x: width / 2 + (point.x - 160) * scale, y: height * 0.4 + (point.y - 55) * scale };
  });
}

export function say(pen: CanvasRenderingContext2D, text: string, x: number, y: number, size: number, more: { weight?: number; color?: string; strength?: number } = {}) {
  pen.globalAlpha = Math.max(0, Math.min(1, more.strength ?? 1));
  pen.font = `${more.weight ?? 500} ${size}px ${FONT}`;
  pen.fillStyle = more.color ?? "#e5ecef";
  pen.textAlign = "center";
  pen.textBaseline = "alphabetic";
  pen.fillText(text, x, y);
  pen.globalAlpha = 1;
}

/** Lines that fit. Also for writing without spaces, which is cut between letters. */
export function lines(text: string, fits: (line: string) => boolean, most: number): string[] {
  const parts = [...new Intl.Segmenter(undefined, { granularity: "word" }).segment(text.replace(/\s+/g, " ").trim())].map(({ segment }) => segment);
  const made: string[] = [];
  let line = "";
  for (const part of parts) {
    if (fits(line + part.trimEnd())) line += part;
    else {
      if (line.trim()) made.push(line.trim());
      line = part.trimStart();
    }
  }
  if (line.trim()) made.push(line.trim());
  return made.length > most ? [...made.slice(0, most - 1), `${made[most - 1]!.replace(/[\s.,;:]+$/, "")}…`] : made;
}

/** The dots and nothing else. What was written, shown or said stays at home. */
export async function poster(year: number, days: ReadonlyMap<string, Day>, count: number): Promise<Blob> {
  await document.fonts.ready;
  const canvas = document.createElement("canvas");
  canvas.width = 1080;
  canvas.height = 1350;
  const pen = canvas.getContext("2d")!;
  drawNight(pen, 1080, 1350);
  say(pen, String(year), 540, 175, 150, { weight: 800 });
  const places = chartPlaces(year, { x: 60, y: 235, width: 960, height: 860 }, 4);
  starsOf(year, days).forEach((star, index) => drawStar(pen, places[index]!.x, places[index]!.y, 12, star.level, 1, 0.6));
  say(pen, count === 1 ? "1 day I will remember" : `${count} days I will remember`, 540, 1200, 54, { weight: 650 });
  say(pen, "Digital Afterlife", 540, 1275, 30, { color: "#a5b6bf" });
  return new Promise((resolve, reject) => canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("No picture."))), "image/png"));
}
