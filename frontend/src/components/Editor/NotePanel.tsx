import { useRef } from "react";

import type { EditableNote, EditableNoteType } from "../../api";
import { pitchToLabel } from "./beats";
import type { EditorAction } from "./songReducer";

type Props = {
  note: EditableNote | null;
  phraseIndex: number | null;
  dispatch: (action: EditorAction) => void;
};

const TYPE_OPTIONS: { value: EditableNoteType; label: string }[] = [
  { value: ":", label: ":  regular" },
  { value: "*", label: "*  golden" },
  { value: "F", label: "F  freestyle" },
  { value: "R", label: "R  rap" },
  { value: "G", label: "G  golden rap" },
];

export function NotePanel({ note, phraseIndex, dispatch }: Props) {
  const lyricRef = useRef<HTMLInputElement | null>(null);

  if (!note) {
    return (
      <aside className="editor__panel">
        <h3>No note selected</h3>
        <p className="muted">
          Click a note in the piano roll to edit it. Every edit command is
          available as a button in this panel once a note is selected.
        </p>
      </aside>
    );
  }

  const focusLyric = () => {
    lyricRef.current?.focus();
    lyricRef.current?.select();
  };

  return (
    <aside className="editor__panel">
      <h3>Note #{note.id}</h3>

      <section className="editor__section">
        <h4 className="editor__section-title">Lyric</h4>
        <label>
          Text
          <input
            ref={lyricRef}
            className="editor__lyric-input"
            type="text"
            value={note.text}
            onChange={(e) => dispatch({ kind: "set_text", noteId: note.id, text: e.target.value })}
            placeholder='e.g. "Kläderna" or "~"'
          />
        </label>
        <div className="editor__panel-buttons editor__panel-buttons--wide">
          <button type="button" className="editor__cmd-btn" onClick={focusLyric}>
            Edit lyric
          </button>
        </div>
      </section>

      <section className="editor__section">
        <h4 className="editor__section-title">Pitch ({pitchToLabel(note.pitch)})</h4>
        <label>
          Semitones
          <input
            type="number"
            value={note.pitch}
            onChange={(e) =>
              dispatch({ kind: "set_pitch", noteId: note.id, pitch: Number(e.target.value) || 0 })
            }
          />
        </label>
        <div className="editor__panel-buttons">
          <button type="button" onClick={() => dispatch({ kind: "set_pitch", noteId: note.id, pitch: note.pitch - 12 })}>
            Octave down
          </button>
          <button type="button" onClick={() => dispatch({ kind: "set_pitch", noteId: note.id, pitch: note.pitch - 1 })}>
            Pitch −1
          </button>
          <button type="button" onClick={() => dispatch({ kind: "set_pitch", noteId: note.id, pitch: note.pitch + 1 })}>
            Pitch +1
          </button>
          <button type="button" onClick={() => dispatch({ kind: "set_pitch", noteId: note.id, pitch: note.pitch + 12 })}>
            Octave up
          </button>
        </div>
      </section>

      <section className="editor__section">
        <h4 className="editor__section-title">Timing</h4>
        <div className="editor__panel-row">
          <label>
            Start beat
            <input
              type="number"
              value={note.start_beat}
              onChange={(e) =>
                dispatch({
                  kind: "update_note",
                  noteId: note.id,
                  patch: { start_beat: Math.max(0, Number(e.target.value) || 0) },
                })
              }
            />
          </label>
          <label>
            Duration
            <input
              type="number"
              value={note.duration}
              min={1}
              onChange={(e) =>
                dispatch({
                  kind: "update_note",
                  noteId: note.id,
                  patch: { duration: Math.max(1, Number(e.target.value) || 1) },
                })
              }
            />
          </label>
        </div>
        <div className="editor__panel-buttons">
          <button type="button" onClick={() => dispatch({ kind: "move_note", noteId: note.id, deltaBeats: -1 })}>
            Move earlier
          </button>
          <button type="button" onClick={() => dispatch({ kind: "move_note", noteId: note.id, deltaBeats: 1 })}>
            Move later
          </button>
          <button type="button" onClick={() => dispatch({ kind: "resize_note", noteId: note.id, deltaBeats: -1 })}>
            Shorter
          </button>
          <button type="button" onClick={() => dispatch({ kind: "resize_note", noteId: note.id, deltaBeats: 1 })}>
            Longer
          </button>
        </div>
        <div className="editor__panel-buttons editor__panel-buttons--wide">
          <button type="button" onClick={() => dispatch({ kind: "split_phrase_at", noteId: note.id })}>
            Split phrase here
          </button>
          {phraseIndex != null && (
            <button
              type="button"
              onClick={() => dispatch({ kind: "merge_phrase_with_next", phraseIndex })}
            >
              Merge phrase with next
            </button>
          )}
          <button type="button" onClick={() => dispatch({ kind: "shift_phrase", noteId: note.id, deltaBeats: -1 })}>
            Shift phrase earlier
          </button>
          <button type="button" onClick={() => dispatch({ kind: "shift_phrase", noteId: note.id, deltaBeats: 1 })}>
            Shift phrase later
          </button>
          <button type="button" onClick={() => dispatch({ kind: "shift_from_note", noteId: note.id, deltaBeats: -1 })}>
            Shift from here earlier
          </button>
          <button type="button" onClick={() => dispatch({ kind: "shift_from_note", noteId: note.id, deltaBeats: 1 })}>
            Shift from here later
          </button>
        </div>
      </section>

      <section className="editor__section">
        <h4 className="editor__section-title">Note type</h4>
        <label>
          Type
          <select
            value={note.type}
            onChange={(e) =>
              dispatch({ kind: "set_type", noteId: note.id, type: e.target.value as EditableNoteType })
            }
          >
            {TYPE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </label>
      </section>

      <section className="editor__section">
        <h4 className="editor__section-title">Note actions</h4>
        <div className="editor__panel-buttons editor__panel-buttons--wide">
          <button type="button" onClick={() => dispatch({ kind: "insert_after", noteId: note.id })}>
            Insert note after
          </button>
          <button
            type="button"
            onClick={() => dispatch({ kind: "merge_with_previous", noteId: note.id })}
          >
            Merge into previous
          </button>
          <button
            type="button"
            className="is-danger"
            onClick={() => dispatch({ kind: "delete_note", noteId: note.id })}
          >
            Delete note
          </button>
        </div>
      </section>
    </aside>
  );
}
