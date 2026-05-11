import type {
  EditableNote,
  EditableNoteType,
  EditablePhrase,
  EditableSong,
} from "../../api";

export type EditorAction =
  | { kind: "set_song"; song: EditableSong }
  | { kind: "select"; noteId: number | null }
  | { kind: "update_note"; noteId: number; patch: Partial<EditableNote> }
  | { kind: "move_note"; noteId: number; deltaBeats: number }
  | { kind: "resize_note"; noteId: number; deltaBeats: number }
  | { kind: "set_pitch"; noteId: number; pitch: number }
  | { kind: "set_text"; noteId: number; text: string }
  | { kind: "set_type"; noteId: number; type: EditableNoteType }
  | { kind: "delete_note"; noteId: number }
  | { kind: "insert_after"; noteId: number }
  | { kind: "merge_with_previous"; noteId: number }
  | { kind: "set_gap_ms"; gapMs: number }
  | { kind: "set_bpm"; bpm: number }
  | { kind: "shift_phrase"; noteId: number; deltaBeats: number }
  | { kind: "shift_from_note"; noteId: number; deltaBeats: number }
  | { kind: "split_phrase_at"; noteId: number }
  | { kind: "merge_phrase_with_next"; phraseIndex: number }
  | { kind: "undo" }
  | { kind: "redo" };

export type EditorState = {
  song: EditableSong;
  /** Last fetched / saved version, used for dirty tracking. */
  baseline: EditableSong;
  selectedNoteId: number | null;
  history: EditableSong[]; // snapshots, oldest first
  future: EditableSong[]; // for redo
};

const HISTORY_LIMIT = 100;

export function initialState(song: EditableSong): EditorState {
  return {
    song,
    baseline: song,
    selectedNoteId: null,
    history: [],
    future: [],
  };
}

export function reducer(state: EditorState, action: EditorAction): EditorState {
  switch (action.kind) {
    case "set_song":
      return {
        song: action.song,
        baseline: action.song,
        selectedNoteId: null,
        history: [],
        future: [],
      };
    case "select":
      return { ...state, selectedNoteId: action.noteId };
    case "update_note":
      return commit(state, updateNote(state.song, action.noteId, action.patch));
    case "move_note":
      return commit(state, moveNote(state.song, action.noteId, action.deltaBeats));
    case "resize_note":
      return commit(state, resizeNote(state.song, action.noteId, action.deltaBeats));
    case "set_pitch":
      return commit(state, updateNote(state.song, action.noteId, { pitch: action.pitch }));
    case "set_text":
      return commit(state, updateNote(state.song, action.noteId, { text: action.text }));
    case "set_type":
      return commit(state, updateNote(state.song, action.noteId, { type: action.type }));
    case "delete_note":
      return commitWithSelection(
        state,
        deleteNote(state.song, action.noteId),
        null,
      );
    case "insert_after": {
      const inserted = insertAfter(state.song, action.noteId);
      if (!inserted) return state;
      return commitWithSelection(state, inserted.song, inserted.newId);
    }
    case "merge_with_previous": {
      const merged = mergeWithPrevious(state.song, action.noteId);
      if (!merged) return state;
      return commitWithSelection(state, merged.song, merged.keptId);
    }
    case "set_gap_ms":
      return commit(state, setGapMs(state.song, action.gapMs));
    case "set_bpm":
      return commit(state, setBpm(state.song, action.bpm));
    case "shift_phrase":
      return commit(state, shiftPhrase(state.song, action.noteId, action.deltaBeats));
    case "shift_from_note":
      return commit(state, shiftFromNote(state.song, action.noteId, action.deltaBeats));
    case "split_phrase_at":
      return commit(state, splitPhraseAt(state.song, action.noteId));
    case "merge_phrase_with_next":
      return commit(state, mergePhraseWithNext(state.song, action.phraseIndex));
    case "undo":
      return undo(state);
    case "redo":
      return redo(state);
  }
}

function commit(state: EditorState, song: EditableSong): EditorState {
  if (song === state.song) return state;
  return {
    ...state,
    song,
    history: pushHistory(state.history, state.song),
    future: [],
  };
}

function commitWithSelection(
  state: EditorState,
  song: EditableSong,
  selectedNoteId: number | null,
): EditorState {
  if (song === state.song) return { ...state, selectedNoteId };
  return {
    ...state,
    song,
    selectedNoteId,
    history: pushHistory(state.history, state.song),
    future: [],
  };
}

function pushHistory(history: EditableSong[], snapshot: EditableSong): EditableSong[] {
  const next = [...history, snapshot];
  if (next.length > HISTORY_LIMIT) next.splice(0, next.length - HISTORY_LIMIT);
  return next;
}

function undo(state: EditorState): EditorState {
  if (state.history.length === 0) return state;
  const previous = state.history[state.history.length - 1];
  return {
    ...state,
    song: previous,
    history: state.history.slice(0, -1),
    future: [...state.future, state.song],
  };
}

function redo(state: EditorState): EditorState {
  if (state.future.length === 0) return state;
  const next = state.future[state.future.length - 1];
  return {
    ...state,
    song: next,
    history: [...state.history, state.song],
    future: state.future.slice(0, -1),
  };
}

// ---------------------------------------------------------------------------
// helpers operating on the EditableSong tree
// ---------------------------------------------------------------------------

export function findNote(
  song: EditableSong,
  noteId: number,
): { phrase: EditablePhrase; phraseIndex: number; note: EditableNote; noteIndex: number } | null {
  for (let p = 0; p < song.phrases.length; p++) {
    const phrase = song.phrases[p];
    for (let n = 0; n < phrase.notes.length; n++) {
      if (phrase.notes[n].id === noteId) {
        return { phrase, phraseIndex: p, note: phrase.notes[n], noteIndex: n };
      }
    }
  }
  return null;
}

function mapNotes(
  song: EditableSong,
  fn: (note: EditableNote) => EditableNote,
): EditableSong {
  return {
    ...song,
    phrases: song.phrases.map((phrase) => ({
      ...phrase,
      notes: phrase.notes.map(fn),
    })),
  };
}

function updateNote(
  song: EditableSong,
  noteId: number,
  patch: Partial<EditableNote>,
): EditableSong {
  let changed = false;
  const next = mapNotes(song, (note) => {
    if (note.id !== noteId) return note;
    const merged = { ...note, ...patch };
    if (merged.duration < 1) merged.duration = 1;
    if (
      merged.text === note.text &&
      merged.pitch === note.pitch &&
      merged.duration === note.duration &&
      merged.start_beat === note.start_beat &&
      merged.type === note.type
    ) {
      return note;
    }
    changed = true;
    return merged;
  });
  return changed ? next : song;
}

function moveNote(
  song: EditableSong,
  noteId: number,
  deltaBeats: number,
): EditableSong {
  if (deltaBeats === 0) return song;
  const found = findNote(song, noteId);
  if (!found) return song;
  const newStart = Math.max(0, found.note.start_beat + deltaBeats);
  if (newStart === found.note.start_beat) return song;
  return updateNote(song, noteId, { start_beat: newStart });
}

function resizeNote(
  song: EditableSong,
  noteId: number,
  deltaBeats: number,
): EditableSong {
  if (deltaBeats === 0) return song;
  const found = findNote(song, noteId);
  if (!found) return song;
  const newDuration = Math.max(1, found.note.duration + deltaBeats);
  if (newDuration === found.note.duration) return song;
  return updateNote(song, noteId, { duration: newDuration });
}

function deleteNote(song: EditableSong, noteId: number): EditableSong {
  let changed = false;
  const phrases = song.phrases
    .map((phrase) => {
      const filtered = phrase.notes.filter((n) => {
        if (n.id === noteId) {
          changed = true;
          return false;
        }
        return true;
      });
      return { ...phrase, notes: filtered };
    })
    .filter((phrase) => phrase.notes.length > 0);
  if (!changed) return song;
  return { ...song, phrases };
}

function insertAfter(
  song: EditableSong,
  noteId: number,
): { song: EditableSong; newId: number } | null {
  const found = findNote(song, noteId);
  if (!found) return null;
  const newId = nextId(song);
  const original = found.note;
  const inserted: EditableNote = {
    id: newId,
    type: original.type,
    start_beat: original.start_beat + original.duration,
    duration: Math.max(1, Math.min(4, original.duration)),
    pitch: original.pitch,
    text: "",
  };
  const phrases = song.phrases.map((phrase, p) => {
    if (p !== found.phraseIndex) return phrase;
    const notes = [...phrase.notes];
    notes.splice(found.noteIndex + 1, 0, inserted);
    return { ...phrase, notes };
  });
  return { song: { ...song, phrases }, newId };
}

function setGapMs(song: EditableSong, gapMs: number): EditableSong {
  const next = Math.max(0, gapMs);
  if (next === song.gap_ms) return song;
  return { ...song, gap_ms: next };
}

function setBpm(song: EditableSong, bpm: number): EditableSong {
  const next = Math.max(1, bpm);
  if (next === song.bpm) return song;
  return { ...song, bpm: next };
}

function shiftPhrase(
  song: EditableSong,
  noteId: number,
  deltaBeats: number,
): EditableSong {
  if (deltaBeats === 0) return song;
  const found = findNote(song, noteId);
  if (!found) return song;
  let changed = false;
  const phrases = song.phrases.map((phrase, phraseIndex) => {
    if (phraseIndex !== found.phraseIndex) return phrase;
    const notes = phrase.notes.map((note) => {
      const start = Math.max(0, note.start_beat + deltaBeats);
      if (start === note.start_beat) return note;
      changed = true;
      return { ...note, start_beat: start };
    });
    return { ...phrase, notes };
  });
  return changed ? { ...song, phrases } : song;
}

function shiftFromNote(
  song: EditableSong,
  noteId: number,
  deltaBeats: number,
): EditableSong {
  if (deltaBeats === 0) return song;
  const found = findNote(song, noteId);
  if (!found) return song;
  let changed = false;
  const phrases = song.phrases.map((phrase, phraseIndex) => {
    if (phraseIndex < found.phraseIndex) return phrase;
    const notes = phrase.notes.map((note, noteIndex) => {
      if (phraseIndex === found.phraseIndex && noteIndex < found.noteIndex) {
        return note;
      }
      const start = Math.max(0, note.start_beat + deltaBeats);
      if (start === note.start_beat) return note;
      changed = true;
      return { ...note, start_beat: start };
    });
    return { ...phrase, notes };
  });
  return changed ? { ...song, phrases } : song;
}

function splitPhraseAt(song: EditableSong, noteId: number): EditableSong {
  const found = findNote(song, noteId);
  if (!found || found.noteIndex === 0) return song;
  const phrases = [...song.phrases];
  const current = phrases[found.phraseIndex];
  const head = current.notes.slice(0, found.noteIndex);
  const tail = current.notes.slice(found.noteIndex);
  if (!head.length || !tail.length) return song;
  phrases.splice(found.phraseIndex, 1, { ...current, notes: head }, { ...current, notes: tail });
  return { ...song, phrases: phrases.map((phrase, index) => ({ ...phrase, index })) };
}

function mergePhraseWithNext(song: EditableSong, phraseIndex: number): EditableSong {
  if (phraseIndex < 0 || phraseIndex >= song.phrases.length - 1) return song;
  const phrases = [...song.phrases];
  const mergedNotes = [...phrases[phraseIndex].notes, ...phrases[phraseIndex + 1].notes];
  phrases.splice(phraseIndex, 2, { index: phraseIndex, notes: mergedNotes });
  return { ...song, phrases: phrases.map((phrase, index) => ({ ...phrase, index })) };
}

function mergeWithPrevious(
  song: EditableSong,
  noteId: number,
): { song: EditableSong; keptId: number } | null {
  const found = findNote(song, noteId);
  if (!found || found.noteIndex === 0) return null;
  const prev = found.phrase.notes[found.noteIndex - 1];
  const cur = found.note;

  // Continuation tildes contribute no text; otherwise concat without the
  // leading-space-as-word-boundary marker so the result reads as one word.
  const addedText = cur.text === "~" ? "" : cur.text.replace(/^\s+/, "");
  const mergedText = prev.text + addedText;

  const newDuration = Math.max(1, cur.start_beat + cur.duration - prev.start_beat);

  const phrases = song.phrases.map((phrase, p) => {
    if (p !== found.phraseIndex) return phrase;
    const notes = phrase.notes
      .map((n, i) => {
        if (i === found.noteIndex - 1) {
          return { ...n, text: mergedText, duration: newDuration };
        }
        return n;
      })
      .filter((n) => n.id !== noteId);
    return { ...phrase, notes };
  });
  return { song: { ...song, phrases }, keptId: prev.id };
}

function nextId(song: EditableSong): number {
  let max = 0;
  for (const phrase of song.phrases) {
    for (const note of phrase.notes) {
      if (note.id > max) max = note.id;
    }
  }
  return max + 1;
}

// ---------------------------------------------------------------------------
// dirty tracking
// ---------------------------------------------------------------------------

export function isDirty(state: EditorState): boolean {
  return !sameSong(state.song, state.baseline);
}

export function sameSong(a: EditableSong, b: EditableSong): boolean {
  if (a === b) return true;
  if (
    a.title !== b.title ||
    a.artist !== b.artist ||
    a.audio_filename !== b.audio_filename ||
    a.bpm !== b.bpm ||
    a.gap_ms !== b.gap_ms ||
    a.video_filename !== b.video_filename ||
    a.cover_filename !== b.cover_filename ||
    a.language !== b.language ||
    a.year !== b.year ||
    a.genre !== b.genre
  ) {
    return false;
  }
  if (a.phrases.length !== b.phrases.length) return false;
  for (let p = 0; p < a.phrases.length; p++) {
    const an = a.phrases[p].notes;
    const bn = b.phrases[p].notes;
    if (an.length !== bn.length) return false;
    for (let i = 0; i < an.length; i++) {
      const x = an[i];
      const y = bn[i];
      if (
        x.id !== y.id ||
        x.type !== y.type ||
        x.start_beat !== y.start_beat ||
        x.duration !== y.duration ||
        x.pitch !== y.pitch ||
        x.text !== y.text
      ) {
        return false;
      }
    }
  }
  return true;
}
