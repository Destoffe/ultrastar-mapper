import { describe, expect, it } from "vitest";

import type { EditableSong } from "../../api";
import {
  findNote,
  initialState,
  isDirty,
  reducer,
  sameSong,
} from "./songReducer";

function sample(): EditableSong {
  return {
    title: "Hello",
    artist: "World",
    audio_filename: "hello.mp3",
    video_filename: null,
    cover_filename: null,
    bpm: 120,
    gap_ms: 500,
    language: null,
    year: null,
    genre: null,
    phrases: [
      {
        index: 0,
        notes: [
          { id: 0, type: ":", start_beat: 0, duration: 4, pitch: 0, text: "Hel" },
          { id: 1, type: ":", start_beat: 4, duration: 4, pitch: 2, text: "lo" },
        ],
      },
      {
        index: 1,
        notes: [
          { id: 2, type: ":", start_beat: 12, duration: 8, pitch: 4, text: "World" },
        ],
      },
    ],
  };
}

describe("songReducer", () => {
  it("starts not dirty", () => {
    const state = initialState(sample());
    expect(isDirty(state)).toBe(false);
  });

  it("update_note marks state dirty and changes the note", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "update_note", noteId: 1, patch: { text: "lol" } });
    expect(isDirty(state)).toBe(true);
    expect(findNote(state.song, 1)?.note.text).toBe("lol");
  });

  it("move_note shifts start_beat", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "move_note", noteId: 0, deltaBeats: 3 });
    expect(findNote(state.song, 0)?.note.start_beat).toBe(3);
  });

  it("move_note clamps at zero", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "move_note", noteId: 0, deltaBeats: -100 });
    expect(findNote(state.song, 0)?.note.start_beat).toBe(0);
  });

  it("resize_note clamps duration to >=1", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "resize_note", noteId: 0, deltaBeats: -100 });
    expect(findNote(state.song, 0)?.note.duration).toBe(1);
  });

  it("delete_note removes the note and prunes empty phrases", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "delete_note", noteId: 2 });
    expect(state.song.phrases).toHaveLength(1);
    expect(findNote(state.song, 2)).toBeNull();
  });

  it("insert_after creates a new note with a fresh id and selects it", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "insert_after", noteId: 0 });
    expect(state.song.phrases[0].notes).toHaveLength(3);
    const newNote = state.song.phrases[0].notes[1];
    expect(newNote.id).toBe(3);
    expect(state.selectedNoteId).toBe(3);
  });

  it("undo / redo restore previous state", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "set_pitch", noteId: 0, pitch: 5 });
    expect(findNote(state.song, 0)?.note.pitch).toBe(5);
    state = reducer(state, { kind: "undo" });
    expect(findNote(state.song, 0)?.note.pitch).toBe(0);
    state = reducer(state, { kind: "redo" });
    expect(findNote(state.song, 0)?.note.pitch).toBe(5);
  });

  it("set_song clears history and dirty state", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "set_pitch", noteId: 0, pitch: 5 });
    expect(isDirty(state)).toBe(true);

    const fresh = sample();
    fresh.phrases[0].notes[0].pitch = 5;
    state = reducer(state, { kind: "set_song", song: fresh });
    expect(isDirty(state)).toBe(false);
    expect(state.history).toHaveLength(0);
  });

  it("set_bpm updates song tempo and marks dirty", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "set_bpm", bpm: 128 });
    expect(state.song.bpm).toBe(128);
    expect(isDirty(state)).toBe(true);
  });

  it("set_gap_ms updates song gap and marks dirty", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "set_gap_ms", gapMs: 1200 });
    expect(state.song.gap_ms).toBe(1200);
    expect(isDirty(state)).toBe(true);
  });

  it("shift_phrase moves every note in the selected phrase", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "shift_phrase", noteId: 0, deltaBeats: 2 });
    expect(findNote(state.song, 0)?.note.start_beat).toBe(2);
    expect(findNote(state.song, 1)?.note.start_beat).toBe(6);
    expect(findNote(state.song, 2)?.note.start_beat).toBe(12);
  });

  it("shift_from_note moves the selected note and later phrases", () => {
    let state = initialState(sample());
    state = reducer(state, { kind: "shift_from_note", noteId: 1, deltaBeats: 3 });
    expect(findNote(state.song, 0)?.note.start_beat).toBe(0);
    expect(findNote(state.song, 1)?.note.start_beat).toBe(7);
    expect(findNote(state.song, 2)?.note.start_beat).toBe(15);
  });

  it("sameSong is true for unchanged song, false for any tweak", () => {
    const a = sample();
    expect(sameSong(a, sample())).toBe(true);
    const tweaked = sample();
    tweaked.phrases[0].notes[0].text = "Hi";
    expect(sameSong(a, tweaked)).toBe(false);
  });
});
