import { useEffect, useMemo, useRef } from "react";

import type { EditableNote, EditableSong } from "../../api";
import { pitchToLabel } from "./beats";

export type PianoRollDrag = {
  noteId: number;
  /** Original start beat at drag start. */
  originStart: number;
  /** Original duration at drag start. */
  originDuration: number;
  /** "move" = body drag, "resize" = right-edge grip drag, "pitch" = vertical drag. */
  mode: "move" | "resize" | "pitch";
  /** Mouse x at drag start, in client coordinates. */
  clientX: number;
  clientY: number;
  originPitch: number;
};

export type PianoRollProps = {
  song: EditableSong;
  pxPerBeat: number;
  noteHeight?: number;
  selectedNoteId: number | null;
  playheadBeat: number | null;
  /** When true, keep the playhead in view while audio is playing. */
  followPlayhead?: boolean;
  /** Highlight whichever note's [start, start+duration) window contains playhead. */
  highlightCurrent?: boolean;
  onSelectNote?: (id: number) => void;
  onScrubToBeat?: (beat: number) => void;
  onDragStart?: (drag: PianoRollDrag) => void;
};

const PHRASE_LINE_COLOR = "rgba(120, 120, 160, 0.35)";
const GRID_BEAT_COLOR = "rgba(80, 80, 110, 0.18)";
const PLAYHEAD_COLOR = "#e94e77";
const RESIZE_GRIP_WIDTH = 8;
const NOTE_LABEL_FONT_SIZE = 15;
const NOTE_LABEL_MIN_WIDTH = 18;

export function PianoRoll({
  song,
  pxPerBeat,
  noteHeight = 28,
  selectedNoteId,
  playheadBeat,
  followPlayhead = false,
  highlightCurrent = true,
  onSelectNote,
  onScrubToBeat,
  onDragStart,
}: PianoRollProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const flat = useMemo(() => flattenNotes(song), [song]);
  const { minPitch, maxPitch, lastBeat } = useMemo(() => bounds(flat), [flat]);

  const rowCount = Math.max(1, maxPitch - minPitch + 1);
  const height = rowCount * noteHeight + noteHeight * 4; // 2 rows of padding above + below
  const padTop = noteHeight * 2;
  const lengthBeats = lastBeat + 32; // a little tail
  const width = Math.max(800, lengthBeats * pxPerBeat);

  const yForPitch = (pitch: number) =>
    padTop + (maxPitch - pitch) * noteHeight;

  const currentNoteId = highlightCurrent && playheadBeat != null
    ? findNoteAtBeat(flat, playheadBeat)
    : null;

  useEffect(() => {
    if (playheadBeat == null) return;
    const el = scrollRef.current;
    if (!el) return;
    ensurePlayheadVisible(el, playheadBeat * pxPerBeat, followPlayhead);
  }, [playheadBeat, pxPerBeat, followPlayhead]);

  const phraseStarts = useMemo(() => {
    return song.phrases
      .map((p) => p.notes[0]?.start_beat)
      .filter((b): b is number => typeof b === "number");
  }, [song.phrases]);

  const beatGridLines: number[] = useMemo(() => {
    const stride = pxPerBeat >= 12 ? 4 : pxPerBeat >= 6 ? 16 : 32;
    const out: number[] = [];
    for (let b = 0; b < lengthBeats; b += stride) out.push(b);
    return out;
  }, [pxPerBeat, lengthBeats]);

  const onBackgroundClick = (event: React.MouseEvent<SVGRectElement>) => {
    if (!onScrubToBeat) return;
    const svg = event.currentTarget.ownerSVGElement;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const beat = Math.max(0, x / pxPerBeat);
    onScrubToBeat(beat);
  };

  return (
    <div className="pianoroll" ref={scrollRef}>
      <svg
        className="pianoroll__svg"
        width={width}
        height={height}
        xmlns="http://www.w3.org/2000/svg"
      >
        <rect
          x={0}
          y={0}
          width={width}
          height={height}
          fill="#0f1117"
          onMouseDown={onBackgroundClick}
        />

        {beatGridLines.map((b) => (
          <line
            key={`grid-${b}`}
            x1={b * pxPerBeat}
            x2={b * pxPerBeat}
            y1={0}
            y2={height}
            stroke={GRID_BEAT_COLOR}
            strokeWidth={1}
          />
        ))}

        {phraseStarts.map((b, i) => (
          <g key={`phrase-${i}`}>
            <line
              x1={b * pxPerBeat}
              x2={b * pxPerBeat}
              y1={0}
              y2={height}
              stroke={PHRASE_LINE_COLOR}
              strokeWidth={1}
              strokeDasharray="4 4"
            />
            <text
              x={b * pxPerBeat + 4}
              y={12}
              fill={PHRASE_LINE_COLOR}
              fontSize={12}
              fontFamily="ui-monospace, monospace"
            >
              phrase {i}
            </text>
          </g>
        ))}

        {flat.map((note) => (
          <NoteRect
            key={note.id}
            note={note}
            x={note.start_beat * pxPerBeat}
            y={yForPitch(note.pitch)}
            width={Math.max(4, note.duration * pxPerBeat)}
            height={noteHeight - 4}
            selected={note.id === selectedNoteId}
            current={note.id === currentNoteId}
            onSelect={onSelectNote}
            onDragStart={onDragStart}
          />
        ))}

        {playheadBeat != null && (
          <line
            x1={playheadBeat * pxPerBeat}
            x2={playheadBeat * pxPerBeat}
            y1={0}
            y2={height}
            stroke={PLAYHEAD_COLOR}
            strokeWidth={2}
          />
        )}
      </svg>
    </div>
  );
}

type NoteRectProps = {
  note: EditableNote;
  x: number;
  y: number;
  width: number;
  height: number;
  selected: boolean;
  current: boolean;
  onSelect?: (id: number) => void;
  onDragStart?: (drag: PianoRollDrag) => void;
};

function NoteRect({
  note,
  x,
  y,
  width,
  height,
  selected,
  current,
  onSelect,
  onDragStart,
}: NoteRectProps) {
  const fill = noteFill(note, selected, current);
  const stroke = selected
    ? "#ffffff"
    : current
      ? "#ffe066"
      : "rgba(255,255,255,0.2)";

  const handleBodyDown = (event: React.MouseEvent<SVGRectElement>) => {
    event.stopPropagation();
    onSelect?.(note.id);
    onDragStart?.({
      noteId: note.id,
      originStart: note.start_beat,
      originDuration: note.duration,
      mode: event.altKey ? "pitch" : "move",
      clientX: event.clientX,
      clientY: event.clientY,
      originPitch: note.pitch,
    });
  };

  const handleResizeDown = (event: React.MouseEvent<SVGRectElement>) => {
    event.stopPropagation();
    onSelect?.(note.id);
    onDragStart?.({
      noteId: note.id,
      originStart: note.start_beat,
      originDuration: note.duration,
      mode: "resize",
      clientX: event.clientX,
      clientY: event.clientY,
      originPitch: note.pitch,
    });
  };

  const labelText = note.text || (note.type === ":" ? "" : note.type);
  const showLabel = width >= NOTE_LABEL_MIN_WIDTH && labelText.length > 0;
  const maxLabelChars = Math.max(8, Math.floor((width - 12) / 8));
  const displayLabel = labelText.length > maxLabelChars
    ? `${labelText.slice(0, maxLabelChars)}…`
    : labelText;

  return (
    <g
      className={`pianoroll__note${selected ? " is-selected" : ""}${current ? " is-current" : ""}${note.interpolated ? " is-interpolated" : ""}`}
    >
      <rect
        x={x}
        y={y}
        width={width}
        height={height}
        fill={fill}
        stroke={stroke}
        strokeWidth={selected ? 1.5 : 1}
        rx={4}
        ry={4}
        onMouseDown={handleBodyDown}
        cursor="grab"
      >
        <title>
          {`${note.type} start=${note.start_beat} dur=${note.duration} `
            + `pitch=${note.pitch} (${pitchToLabel(note.pitch)}) text="${note.text}"`}
        </title>
      </rect>
      {showLabel && (
        <text
          className="pianoroll__note-label"
          x={x + 6}
          y={y + height / 2}
          dominantBaseline="middle"
          fill="#ffffff"
          fontSize={NOTE_LABEL_FONT_SIZE}
          fontWeight={600}
          fontFamily="Segoe UI, system-ui, sans-serif"
          pointerEvents="none"
        >
          {displayLabel}
        </text>
      )}
      {onDragStart && width >= 4 && (
        <rect
          x={x + width - RESIZE_GRIP_WIDTH}
          y={y}
          width={RESIZE_GRIP_WIDTH}
          height={height}
          fill="rgba(255,255,255,0.001)"
          onMouseDown={handleResizeDown}
          cursor="ew-resize"
        />
      )}
    </g>
  );
}

function noteFill(note: EditableNote, selected: boolean, current: boolean): string {
  if (selected) return "#5d8aff";
  if (current) return "#ffd24a";
  if (note.text === "~") return "#3b6df0";
  switch (note.type) {
    case "*":
    case "G":
      return "#f5a524"; // golden
    case "F":
      return "#7c4dff"; // freestyle (no points)
    case "R":
      return "#22c55e"; // rap
    default:
      return "#4f6dff";
  }
}

function flattenNotes(song: EditableSong): EditableNote[] {
  const out: EditableNote[] = [];
  for (const phrase of song.phrases) {
    for (const note of phrase.notes) out.push(note);
  }
  return out;
}

function bounds(notes: EditableNote[]): {
  minPitch: number;
  maxPitch: number;
  lastBeat: number;
} {
  if (notes.length === 0) return { minPitch: 0, maxPitch: 12, lastBeat: 64 };
  let minPitch = notes[0].pitch;
  let maxPitch = notes[0].pitch;
  let lastBeat = 0;
  for (const note of notes) {
    if (note.pitch < minPitch) minPitch = note.pitch;
    if (note.pitch > maxPitch) maxPitch = note.pitch;
    const end = note.start_beat + note.duration;
    if (end > lastBeat) lastBeat = end;
  }
  return {
    minPitch: minPitch - 4,
    maxPitch: maxPitch + 4,
    lastBeat,
  };
}

function findNoteAtBeat(notes: EditableNote[], beat: number): number | null {
  for (const note of notes) {
    if (beat >= note.start_beat && beat < note.start_beat + note.duration) {
      return note.id;
    }
  }
  return null;
}

function ensurePlayheadVisible(
  container: HTMLElement,
  playheadPx: number,
  follow: boolean,
): void {
  const { clientWidth, scrollLeft } = container;
  if (clientWidth <= 0) return;

  const margin = clientWidth * 0.12;
  const lead = clientWidth * 0.28;
  const visibleStart = scrollLeft;
  const visibleEnd = scrollLeft + clientWidth;

  if (follow) {
    const target = Math.max(0, playheadPx - lead);
    if (Math.abs(scrollLeft - target) > 1) {
      container.scrollLeft = target;
    }
    return;
  }

  if (playheadPx < visibleStart + margin || playheadPx > visibleEnd - margin) {
    const target = Math.max(0, playheadPx - lead);
    container.scrollTo({ left: target, behavior: "smooth" });
  }
}
