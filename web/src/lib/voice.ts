/**
 * Recording a voice. Browsers record in different formats, and some cannot play the others' files. So it is kept as WAV,
 * which is nothing but the sound itself and which every browser plays.
 */

const RATE = 16_000;
/** Seconds. About 6 MB, so that a year of them still fits. */
export const LONGEST = 180;

export function wav(sound: Float32Array, rate = RATE): Blob {
  const file = new DataView(new ArrayBuffer(44 + sound.length * 2));
  const write = (place: number, text: string) => [...text].forEach((letter, at) => file.setUint8(place + at, letter.charCodeAt(0)));
  write(0, "RIFF");
  file.setUint32(4, 36 + sound.length * 2, true);
  write(8, "WAVEfmt ");
  file.setUint32(16, 16, true);
  file.setUint16(20, 1, true); // not compressed
  file.setUint16(22, 1, true); // one channel
  file.setUint32(24, rate, true);
  file.setUint32(28, rate * 2, true);
  file.setUint16(32, 2, true);
  file.setUint16(34, 16, true);
  write(36, "data");
  file.setUint32(40, sound.length * 2, true);
  sound.forEach((value, at) => file.setInt16(44 + at * 2, Math.max(-1, Math.min(1, value)) * 32_767, true));
  return new Blob([file.buffer], { type: "audio/wav" });
}

async function plain(recorded: Blob): Promise<Blob> {
  const reader = new OfflineAudioContext(1, 1, RATE);
  const sound = await reader.decodeAudioData(await recorded.arrayBuffer());
  const mixer = new OfflineAudioContext(1, Math.max(1, Math.ceil(sound.duration * RATE)), RATE);
  const source = mixer.createBufferSource();
  source.buffer = sound;
  source.connect(mixer.destination);
  source.start();
  return wav((await mixer.startRendering()).getChannelData(0));
}

export interface Recording {
  stop: () => void;
  /** The sound, once it has been stopped. */
  done: Promise<Blob>;
}

/** Asks for the microphone, and lets go of it as soon as it stops. */
export async function record(): Promise<Recording> {
  const microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
  const release = () => microphone.getTracks().forEach((track) => track.stop());
  try {
    const recorder = new MediaRecorder(microphone);
    const parts: Blob[] = [];
    recorder.ondataavailable = ({ data }) => parts.push(data);
    const done = new Promise<Blob>((resolve, reject) => {
      recorder.onstop = () => {
        release();
        plain(new Blob(parts, { type: recorder.mimeType })).then(resolve, reject);
      };
    });
    recorder.start();
    return { stop: () => recorder.state !== "inactive" && recorder.stop(), done };
  } catch (error) {
    release();
    throw error;
  }
}
