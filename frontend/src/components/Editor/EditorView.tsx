import { useCallback, useEffect, useReducer, useRef, useState } from "react";

import { fileUrl, getSong, putSong, zipUrl, type EditableSong } from "../../api";
import { beatsToSeconds, secondsToBeats } from "./beats";
import { AlignmentPanel } from "./AlignmentPanel";
import { NotePanel } from "./NotePanel";
import { TimingPanel } from "./TimingPanel";
import { PianoRoll, type PianoRollDrag } from "./PianoRoll";
import {
  findNote,
  initialState,
  isDirty,
  reducer,
  type EditorState,
} from "./songReducer";
import { useAnimationFrame } from "./useAnimationFrame";

type Props = {
  jobId: string;
  onBack: () => void;
};

type SaveState =
  | { kind: "idle" }
  | { kind: "saving" }
  | { kind: "saved"; at: number }
  | { kind: "error"; message: string };

const PLACEHOLDER_SONG: EditableSong = {
  title: "",
  artist: "",
  audio_filename: "",
  video_filename: null,
  cover_filename: null,
  bpm: 0,
  gap_ms: 0,
  language: null,
  year: null,
  genre: null,
  phrases: [],
};

export function EditorView({ jobId, onBack }: Props) {
  const [state, dispatch] = useReducer(reducer, PLACEHOLDER_SONG, initialState);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveState, setSaveState] = useState<SaveState>({ kind: "idle" });
  const [pxPerBeat, setPxPerBeat] = useState(12);
  const [playheadBeat, setPlayheadBeat] = useState<number | null>(null);
  const [audioCurrentTime, setAudioCurrentTime] = useState<number | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  // initial load -----------------------------------------------------------
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getSong(jobId)
      .then((song) => {
        if (cancelled) return;
        dispatch({ kind: "set_song", song });
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoadError(String(err.message ?? err));
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  // audio playback ---------------------------------------------------------
  useAnimationFrame(isPlaying, () => {
    const audio = audioRef.current;
    if (!audio) return;
    const beat = secondsToBeats(audio.currentTime, state.song.bpm, state.song.gap_ms);
    setPlayheadBeat(beat);
    setAudioCurrentTime(audio.currentTime);
  });

  const onScrubToBeat = useCallback((beat: number) => {
    const audio = audioRef.current;
    if (!audio) return;
    const seconds = Math.max(0, beatsToSeconds(beat, state.song.bpm, state.song.gap_ms));
    audio.currentTime = seconds;
    setPlayheadBeat(beat);
  }, [state.song.bpm, state.song.gap_ms]);

  const onSelectNote = useCallback((id: number) => {
    dispatch({ kind: "select", noteId: id });
    const audio = audioRef.current;
    if (!audio) return;
    const found = findNote(state.song, id);
    if (!found) return;
    const seconds = Math.max(
      0,
      beatsToSeconds(found.note.start_beat, state.song.bpm, state.song.gap_ms),
    );
    audio.currentTime = seconds;
    setPlayheadBeat(found.note.start_beat);
  }, [state.song]);

  // drag state -------------------------------------------------------------
  const dragRef = useRef<{
    drag: PianoRollDrag;
    lastDelta: number;
    lastPitchDelta: number;
  } | null>(null);

  const onDragStart = useCallback((drag: PianoRollDrag) => {
    dragRef.current = { drag, lastDelta: 0, lastPitchDelta: 0 };

    const onMove = (event: MouseEvent) => {
      const ref = dragRef.current;
      if (!ref) return;
      if (ref.drag.mode === "pitch") {
        const dy = event.clientY - ref.drag.clientY;
        const pitchDelta = -Math.round(dy / 36);
        if (pitchDelta === ref.lastPitchDelta) return;
        const step = pitchDelta - ref.lastPitchDelta;
        ref.lastPitchDelta = pitchDelta;
        dispatch({
          kind: "set_pitch",
          noteId: ref.drag.noteId,
          pitch: ref.drag.originPitch + pitchDelta,
        });
        return;
      }
      const dx = event.clientX - ref.drag.clientX;
      const beats = Math.round(dx / pxPerBeat);
      if (beats === ref.lastDelta) return;
      const stepDelta = beats - ref.lastDelta;
      ref.lastDelta = beats;
      if (ref.drag.mode === "move") {
        dispatch({ kind: "move_note", noteId: ref.drag.noteId, deltaBeats: stepDelta });
      } else {
        dispatch({ kind: "resize_note", noteId: ref.drag.noteId, deltaBeats: stepDelta });
      }
    };

    const onUp = () => {
      dragRef.current = null;
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }, [pxPerBeat]);

  // save -------------------------------------------------------------------
  const dirty = isDirty(state);
  const handleSave = useCallback(async () => {
    if (!dirty) return;
    setSaveState({ kind: "saving" });
    try {
      const saved = await putSong(jobId, state.song);
      dispatch({ kind: "set_song", song: saved });
      setSaveState({ kind: "saved", at: Date.now() });
    } catch (err) {
      setSaveState({ kind: "error", message: String((err as Error).message ?? err) });
    }
  }, [dirty, jobId, state.song]);

  // beforeunload guard
  useEffect(() => {
    if (!dirty) return;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  // keyboard shortcuts -----------------------------------------------------
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (isTypingTarget(event.target)) return;

      const meta = event.ctrlKey || event.metaKey;
      if (meta && event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (event.shiftKey) dispatch({ kind: "redo" });
        else dispatch({ kind: "undo" });
        return;
      }
      if (meta && event.key.toLowerCase() === "y") {
        event.preventDefault();
        dispatch({ kind: "redo" });
        return;
      }
      if (meta && event.key.toLowerCase() === "s") {
        event.preventDefault();
        handleSave();
        return;
      }
      if (meta && event.shiftKey && event.key.toLowerCase() === "g") {
        event.preventDefault();
        const audio = audioRef.current;
        if (audio && playheadBeat != null) {
          const beatSeconds = (playheadBeat * 60) / (state.song.bpm * 4);
          const gapMs = Math.max(0, (audio.currentTime - beatSeconds) * 1000);
          dispatch({ kind: "set_gap_ms", gapMs: Math.round(gapMs) });
        }
        return;
      }

      const sel = state.selectedNoteId;
      if (sel == null) return;
      const found = findNote(state.song, sel);
      if (!found) return;

      switch (event.key) {
        case "ArrowUp":
          event.preventDefault();
          dispatch({
            kind: "set_pitch",
            noteId: sel,
            pitch: found.note.pitch + (event.shiftKey ? 12 : 1),
          });
          break;
        case "ArrowDown":
          event.preventDefault();
          dispatch({
            kind: "set_pitch",
            noteId: sel,
            pitch: found.note.pitch - (event.shiftKey ? 12 : 1),
          });
          break;
        case "ArrowLeft":
          event.preventDefault();
          if (event.shiftKey) {
            dispatch({ kind: "resize_note", noteId: sel, deltaBeats: -1 });
          } else {
            dispatch({ kind: "move_note", noteId: sel, deltaBeats: -1 });
          }
          break;
        case "ArrowRight":
          event.preventDefault();
          if (event.shiftKey) {
            dispatch({ kind: "resize_note", noteId: sel, deltaBeats: 1 });
          } else {
            dispatch({ kind: "move_note", noteId: sel, deltaBeats: 1 });
          }
          break;
        case "Delete":
          event.preventDefault();
          dispatch({ kind: "delete_note", noteId: sel });
          break;
        case "Backspace":
          event.preventDefault();
          dispatch({ kind: "merge_with_previous", noteId: sel });
          break;
        case "Enter":
          event.preventDefault();
          focusLyricInput();
          break;
        case "[":
          if (event.altKey) {
            event.preventDefault();
            dispatch({ kind: "shift_phrase", noteId: sel, deltaBeats: -1 });
          }
          break;
        case "]":
          if (event.altKey) {
            event.preventDefault();
            dispatch({ kind: "shift_phrase", noteId: sel, deltaBeats: 1 });
          }
          break;
        case ",":
          if (event.altKey) {
            event.preventDefault();
            dispatch({ kind: "shift_from_note", noteId: sel, deltaBeats: -1 });
          }
          break;
        case ".":
          if (event.altKey) {
            event.preventDefault();
            dispatch({ kind: "shift_from_note", noteId: sel, deltaBeats: 1 });
          }
          break;
        default:
          break;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [state.selectedNoteId, state.song, handleSave, playheadBeat]);

  // render -----------------------------------------------------------------
  if (loadError) {
    return (
      <section className="card">
        <div className="error">{loadError}</div>
        <button type="button" className="button" onClick={onBack}>Back</button>
      </section>
    );
  }
  if (loading) {
    return (
      <section className="card">
        <p className="muted">Loading song…</p>
      </section>
    );
  }

  const selected = state.selectedNoteId != null ? findNote(state.song, state.selectedNoteId) : null;
  const selectedNote = selected?.note ?? null;

  const handleBack = () => {
    if (dirty && !window.confirm("Discard unsaved editor changes?")) return;
    onBack();
  };

  return (
    <section className="card editor">
      <div className="editor__main">
        <Header
          jobId={jobId}
          state={state}
          pxPerBeat={pxPerBeat}
          setPxPerBeat={setPxPerBeat}
          onBack={handleBack}
          dirty={dirty}
          saveState={saveState}
          onSave={handleSave}
          dispatch={dispatch}
        />

        <audio
          ref={audioRef}
          className="editor__audio"
          controls
          preload="auto"
          src={fileUrl(jobId, "audio")}
          onPlay={() => setIsPlaying(true)}
          onPause={() => setIsPlaying(false)}
          onEnded={() => setIsPlaying(false)}
          onSeeked={() => {
            const a = audioRef.current;
            if (!a) return;
            setPlayheadBeat(secondsToBeats(a.currentTime, state.song.bpm, state.song.gap_ms));
            setAudioCurrentTime(a.currentTime);
          }}
          onLoadedMetadata={() => {
            const a = audioRef.current;
            if (!a) return;
            setPlayheadBeat(secondsToBeats(a.currentTime, state.song.bpm, state.song.gap_ms));
            setAudioCurrentTime(a.currentTime);
          }}
        />

        <PianoRoll
          song={state.song}
          pxPerBeat={pxPerBeat}
          noteHeight={36}
          selectedNoteId={state.selectedNoteId}
          playheadBeat={playheadBeat}
          followPlayhead={isPlaying}
          onSelectNote={onSelectNote}
          onScrubToBeat={onScrubToBeat}
          onDragStart={onDragStart}
        />
      </div>

      <div className="editor__sidebar">
        <TimingPanel
          song={state.song}
          playheadBeat={playheadBeat}
          audioCurrentTime={audioCurrentTime}
          dispatch={dispatch}
        />
        <AlignmentPanel jobId={jobId} />
        <NotePanel
          note={selectedNote}
          phraseIndex={selected?.phraseIndex ?? null}
          dispatch={dispatch}
        />
        <details className="editor__shortcuts">
          <summary>Keyboard shortcuts</summary>
          <ul>
            <li><kbd>Ctrl+S</kbd> Save</li>
            <li><kbd>Ctrl+Z</kbd> / <kbd>Ctrl+Y</kbd> Undo / redo</li>
            <li><kbd>Arrow keys</kbd> Move or resize selected note</li>
            <li><kbd>Alt+drag</kbd> Change pitch on the piano roll</li>
            <li><kbd>Alt+[</kbd> / <kbd>Alt+]</kbd> Shift phrase timing</li>
            <li><kbd>Ctrl+Shift+G</kbd> Set GAP from playhead</li>
          </ul>
        </details>
      </div>
    </section>
  );
}

function Header({
  jobId,
  state,
  pxPerBeat,
  setPxPerBeat,
  onBack,
  dirty,
  saveState,
  onSave,
  dispatch,
}: {
  jobId: string;
  state: EditorState;
  pxPerBeat: number;
  setPxPerBeat: (n: number) => void;
  onBack: () => void;
  dirty: boolean;
  saveState: SaveState;
  onSave: () => void;
  dispatch: (action: import("./songReducer").EditorAction) => void;
}) {
  return (
    <>
      <header className="job-view__header">
        <h2>
          {state.song.title}
          {state.song.artist ? ` · ${state.song.artist}` : ""}
        </h2>
        <div className="muted">
          {state.song.bpm} BPM · gap {Math.round(state.song.gap_ms)} ms ·{" "}
          {state.song.phrases.length} phrases
        </div>
      </header>

      <div className="editor__toolbar">
        <div className="editor__toolbar-group">
          <span className="editor__toolbar-label">Session</span>
          <button type="button" className="button--ghost" onClick={onBack}>
            Done
          </button>
          <span className={`editor__dirty${dirty ? " is-dirty" : ""}`}>
            {dirty ? "Unsaved changes" : "Saved"}
          </span>
          <button type="button" onClick={onSave} disabled={!dirty || saveState.kind === "saving"}>
            {saveState.kind === "saving" ? "Saving…" : "Save"}
          </button>
        </div>

        <div className="editor__toolbar-group">
          <span className="editor__toolbar-label">History</span>
          <button
            type="button"
            className="button--ghost"
            disabled={state.history.length === 0}
            onClick={() => dispatch({ kind: "undo" })}
          >
            Undo
          </button>
          <button
            type="button"
            className="button--ghost"
            disabled={state.future.length === 0}
            onClick={() => dispatch({ kind: "redo" })}
          >
            Redo
          </button>
        </div>

        <div className="editor__toolbar-group">
          <span className="editor__toolbar-label">Export</span>
          <a className="button--ghost" href={fileUrl(jobId, "txt")}>
            Download .txt
          </a>
          <a className="button--ghost" href={zipUrl(jobId)}>
            Download .zip
          </a>
        </div>

        <div className="editor__toolbar-group">
          <span className="editor__toolbar-label">Zoom</span>
          <button
            type="button"
            className="button--ghost"
            onClick={() => setPxPerBeat(Math.max(2, pxPerBeat - 2))}
          >
            Zoom out
          </button>
          <button
            type="button"
            className="button--ghost"
            onClick={() => setPxPerBeat(Math.min(32, pxPerBeat + 2))}
          >
            Zoom in
          </button>
          <button type="button" className="button--ghost" onClick={() => setPxPerBeat(12)}>
            Reset zoom
          </button>
          <label className="editor__zoom">
            <input
              type="range"
              min={2}
              max={32}
              step={1}
              value={pxPerBeat}
              onChange={(e) => setPxPerBeat(Number(e.target.value))}
            />
            {pxPerBeat}px/beat
          </label>
        </div>
      </div>

      {saveState.kind === "error" && (
        <div className="error">Save failed: {saveState.message}</div>
      )}
    </>
  );
}

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return target.isContentEditable;
}

function focusLyricInput() {
  const el = document.querySelector<HTMLInputElement>(
    ".editor__lyric-input",
  );
  el?.focus();
  el?.select();
}
