/**
 * UltraStar/Karedi unit conversions, mirroring `ultrastar_mapper.ultrastar`.
 *
 * One beat in the file equals 60 / (BPM * 4) seconds — the format implicitly
 * quadruples BPM. Note start beats are relative to the offset given by GAP
 * (in milliseconds).
 */

export function secondsToBeats(seconds: number, bpm: number, gapMs: number = 0): number {
  const relative = seconds - gapMs / 1000;
  return (relative * bpm * 4) / 60;
}

export function beatsToSeconds(beats: number, bpm: number, gapMs: number = 0): number {
  return (beats * 60) / (bpm * 4) + gapMs / 1000;
}

/** Convert UltraStar pitch (semitones above C4) to a human note label. */
const NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];

export function pitchToLabel(pitch: number): string {
  // pitch 0 = C4 (MIDI 60), pitch 12 = C5, pitch -12 = C3, etc.
  const midi = pitch + 60;
  const octave = Math.floor(midi / 12) - 1;
  const name = NOTE_NAMES[((midi % 12) + 12) % 12];
  return `${name}${octave}`;
}
