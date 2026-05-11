import { describe, expect, it } from "vitest";

import { beatsToSeconds, pitchToLabel, secondsToBeats } from "./beats";

describe("beats math", () => {
  it("round-trips seconds <-> beats", () => {
    const bpm = 120;
    const gap = 500;
    for (const seconds of [0.5, 1.0, 2.345, 60.0]) {
      const beats = secondsToBeats(seconds, bpm, gap);
      const back = beatsToSeconds(beats, bpm, gap);
      expect(back).toBeCloseTo(seconds, 9);
    }
  });

  it("matches the python implementation: 1s @ 120 BPM, gap=0", () => {
    expect(secondsToBeats(1.0, 120, 0)).toBeCloseTo((120 * 4) / 60, 9);
  });
});

describe("pitchToLabel", () => {
  it("returns C4 for pitch 0 (UltraStar baseline)", () => {
    expect(pitchToLabel(0)).toBe("C4");
  });
  it("returns A4 for pitch 9", () => {
    expect(pitchToLabel(9)).toBe("A4");
  });
  it("returns A3 for pitch -3", () => {
    expect(pitchToLabel(-3)).toBe("A3");
  });
});
