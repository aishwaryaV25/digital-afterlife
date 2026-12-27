/**
 * Browsers record MP4 in fragments, as for a live broadcast. Some players then cannot tell how long it lasts, or jump
 * to a place in it. This writes the same pictures as an ordinary file: one index at the front, and then the film.
 */
const HOLDERS = new Set(["moov", "trak", "mdia", "minf", "stbl", "moof", "traf"]);

function* boxes(file, from = 0, to = file.length) {
  while (from < to) {
    let size = file.readUInt32BE(from);
    let head = 8;
    if (size === 1) {
      size = Number(file.readBigUInt64BE(from + 8));
      head = 16;
    } else if (size === 0) size = to - from;
    yield { type: file.toString("latin1", from + 4, from + 8), start: from, body: from + head, end: from + size };
    from += size;
  }
}

function find(file, path, from, to) {
  for (const box of boxes(file, from, to)) {
    if (box.type === path[0]) return path.length === 1 ? box : find(file, path.slice(1), box.body, box.end);
  }
  return undefined;
}

const box = (type, ...parts) => {
  const body = Buffer.concat(parts);
  const head = Buffer.alloc(8);
  head.writeUInt32BE(body.length + 8);
  head.write(type, 4, "latin1");
  return Buffer.concat([head, body]);
};

const words = (...numbers) => {
  const buffer = Buffer.alloc(numbers.length * 4);
  numbers.forEach((number, index) => buffer.writeUInt32BE(number, index * 4));
  return buffer;
};

/** Every picture in order: where it is, how long it is shown, and whether a player can start there. */
function samplesOf(file) {
  const trex = find(file, ["moov", "mvex", "trex"]);
  const usual = { duration: file.readUInt32BE(trex.body + 12), size: file.readUInt32BE(trex.body + 16), flags: file.readUInt32BE(trex.body + 20) };
  const samples = [];
  for (const moof of boxes(file)) {
    if (moof.type !== "moof") continue;
    const tracks = [...boxes(file, moof.body, moof.end)].filter(({ type }) => type === "traf");
    if (tracks.length !== 1) throw new Error("Expected pictures only.");
    const [traf] = tracks;
    const tfhd = find(file, ["tfhd"], traf.body, traf.end);
    const says = file.readUInt32BE(tfhd.body) & 0xffffff;
    let at = tfhd.body + 8;
    let base = moof.start;
    if (says & 0x1) {
      base = Number(file.readBigUInt64BE(at));
      at += 8;
    }
    if (says & 0x2) at += 4;
    const here = { ...usual };
    for (const [bit, name] of [[0x8, "duration"], [0x10, "size"], [0x20, "flags"]]) {
      if (says & bit) {
        here[name] = file.readUInt32BE(at);
        at += 4;
      }
    }
    let place = base;
    for (const trun of boxes(file, traf.body, traf.end)) {
      if (trun.type !== "trun") continue;
      const has = file.readUInt32BE(trun.body) & 0xffffff;
      const count = file.readUInt32BE(trun.body + 4);
      let next = trun.body + 8;
      const read = () => file.readInt32BE((next += 4) - 4) >>> 0;
      if (has & 0x1) place = base + (read() | 0);
      const first = has & 0x4 ? read() : undefined;
      for (let index = 0; index < count; index++) {
        const duration = has & 0x100 ? read() : here.duration;
        const size = has & 0x200 ? read() : here.size;
        const flags = has & 0x400 ? read() : index === 0 && first !== undefined ? first : here.flags;
        if (has & 0x800 && read() !== 0) throw new Error("Pictures out of order are not supported.");
        samples.push({ place, size, duration, key: !(flags & 0x10000) });
        place += size;
      }
    }
  }
  return samples;
}

function tables(file, samples, description, offset) {
  const shown = [];
  for (const { duration } of samples) {
    if (shown.at(-1)?.[1] === duration) shown.at(-1)[0]++;
    else shown.push([1, duration]);
  }
  const keys = samples.flatMap(({ key }, index) => (key ? [index + 1] : []));
  return box(
    "stbl",
    file.subarray(description.start, description.end),
    box("stts", words(0, shown.length, ...shown.flat())),
    box("stss", words(0, keys.length, ...keys)),
    box("stsc", words(0, 1, 1, samples.length, 1)),
    box("stsz", words(0, 0, samples.length, ...samples.map(({ size }) => size))),
    box("stco", words(0, 1, offset)),
  );
}

export function whole(file) {
  const samples = samplesOf(file);
  const units = samples.reduce((sum, { duration }) => sum + duration, 0);
  const movie = find(file, ["moov", "mvhd"]);
  const media = find(file, ["moov", "trak", "mdia", "mdhd"]);
  const scale = ({ body }) => file.readUInt32BE(body + (file[body] ? 20 : 12));
  const lasts = Math.round((units / scale(media)) * scale(movie));

  /** The same header, with the length that a recording cannot know beforehand. */
  const timed = (header, value, place) => {
    const copy = Buffer.from(file.subarray(header.start, header.end));
    const at = header.body - header.start;
    if (copy[at]) copy.writeBigUInt64BE(BigInt(value), at + place + 8);
    else copy.writeUInt32BE(value, at + place);
    return copy;
  };
  const rebuild = (from, to, offset) =>
    Buffer.concat(
      [...boxes(file, from, to)].map((part) => {
        if (part.type === "mvex" || part.type === "edts") return Buffer.alloc(0);
        if (part.type === "mvhd") return timed(part, lasts, 16);
        if (part.type === "tkhd") return timed(part, lasts, 20);
        if (part.type === "mdhd") return timed(part, units, 16);
        if (part.type === "stbl") return tables(file, samples, find(file, ["stsd"], part.body, part.end), offset);
        if (HOLDERS.has(part.type)) return box(part.type, rebuild(part.body, part.end, offset));
        return file.subarray(part.start, part.end);
      }),
    );

  const { start, end } = find(file, ["moov"]);
  const kind = box("ftyp", Buffer.from("isom"), words(512), Buffer.from("isomiso2avc1mp41"));
  // The index says where the film starts, which depends on the length of the index.
  const offset = kind.length + rebuild(start, end, 0).length + 8;
  const pictures = samples.map(({ place, size }) => file.subarray(place, place + size));
  return Buffer.concat([kind, rebuild(start, end, offset), box("mdat", ...pictures)]);
}
