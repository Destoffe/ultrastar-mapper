import type { EditableSong } from "../../api";
import { beatsToSeconds } from "./beats";
import type { EditorAction } from "./songReducer";

type Props = {
  song: EditableSong;
  playheadBeat: number | null;
  audioCurrentTime: number | null;
  dispatch: (action: EditorAction) => void;
};

export function TimingPanel({
  song,
  playheadBeat,
  audioCurrentTime,
  dispatch,
}: Props) {
  const setGapFromPlayhead = () => {
    if (playheadBeat == null || audioCurrentTime == null) return;
    const beatSeconds = (playheadBeat * 60) / (song.bpm * 4);
    const gapMs = Math.max(0, (audioCurrentTime - beatSeconds) * 1000);
    dispatch({ kind: "set_gap_ms", gapMs: Math.round(gapMs) });
  };

  return (
    <div className="editor__panel editor__panel--timing">
      <h3>Song timing</h3>
      <section className="editor__section">
        <h4 className="editor__section-title">GAP</h4>
        <label>
          BPM
          <input
            type="number"
            min={1}
            step={0.1}
            value={song.bpm}
            onChange={(e) =>
              dispatch({ kind: "set_bpm", bpm: Math.max(1, Number(e.target.value) || song.bpm) })
            }
          />
        </label>
        <label>
          GAP (ms)
          <input
            type="number"
            min={0}
            step={10}
            value={Math.round(song.gap_ms)}
            onChange={(e) =>
              dispatch({ kind: "set_gap_ms", gapMs: Math.max(0, Number(e.target.value) || 0) })
            }
          />
        </label>
        <div className="editor__panel-buttons editor__panel-buttons--wide">
          <button
            type="button"
            className="editor__cmd-btn"
            onClick={setGapFromPlayhead}
            disabled={playheadBeat == null || audioCurrentTime == null}
          >
            Set GAP from playhead
          </button>
        </div>
        {playheadBeat != null && audioCurrentTime != null && (
          <p className="muted" style={{ fontSize: "0.85rem", margin: "8px 0 0" }}>
            Playhead {playheadBeat.toFixed(1)} beats at {audioCurrentTime.toFixed(2)}s
            {" · "}
            song start {beatsToSeconds(0, song.bpm, song.gap_ms).toFixed(2)}s
          </p>
        )}
      </section>
    </div>
  );
}
