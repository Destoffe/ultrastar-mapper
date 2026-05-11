import { useEffect, useMemo, useState } from "react";

import { createJob, type Job, type SearchResult } from "../api";

type Props = {
  result: SearchResult;
  onCreated: (job: Job) => void;
  onCancel: () => void;
};

const WHISPER_MODELS = ["tiny", "base", "small", "medium", "large-v2", "large-v3"] as const;

const LANGUAGES: { code: string; label: string }[] = [
  { code: "", label: "Auto-detect" },
  { code: "en", label: "English" },
  { code: "sv", label: "Swedish" },
  { code: "de", label: "German" },
  { code: "es", label: "Spanish" },
  { code: "fr", label: "French" },
  { code: "it", label: "Italian" },
  { code: "ja", label: "Japanese" },
  { code: "ko", label: "Korean" },
  { code: "pt", label: "Portuguese" },
];

export function JobForm({ result, onCancel, onCreated }: Props) {
  const guessed = useMemo(() => guessTitleAndArtist(result), [result]);
  const [title, setTitle] = useState(guessed.title);
  const [artist, setArtist] = useState(guessed.artist);
  const [language, setLanguage] = useState("");
  const [whisperModel, setWhisperModel] = useState("small");
  const [whisperPreset, setWhisperPreset] = useState("balanced");
  const [useWhisperx, setUseWhisperx] = useState(false);
  const [useSeparation, setUseSeparation] = useState(true);
  const [downloadVideo, setDownloadVideo] = useState(true);
  const [downloadCover, setDownloadCover] = useState(true);
  const [lyrics, setLyrics] = useState("");
  const [syllabify, setSyllabify] = useState(false);
  const lyricsSupplied = lyrics.trim().length > 0;

  useEffect(() => {
    if (lyricsSupplied) setSyllabify(false);
  }, [lyricsSupplied]);
  const [gapMs, setGapMs] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const parsedGap = gapMs.trim() ? Number(gapMs) : null;
      const job = await createJob({
        video_id: result.video_id,
        title,
        artist,
        language: language || null,
        whisper_model: whisperModel,
        whisper_preset: whisperPreset,
        use_whisperx: useWhisperx,
        use_vocal_separation: useSeparation,
        download_video: downloadVideo,
        download_cover: downloadCover,
        lyrics,
        syllabify,
        gap_ms: parsedGap != null && Number.isFinite(parsedGap) ? parsedGap : null,
      });
      onCreated(job);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="card">
      <header className="job-form__header">
        {result.thumbnail && <img className="job-form__thumb" src={result.thumbnail} alt="" />}
        <div>
          <h2>{result.title}</h2>
          <p className="muted">
            {result.channel}
            {result.duration ? ` · ${formatDuration(result.duration)}` : ""}
          </p>
          <a href={result.url} target="_blank" rel="noreferrer" className="muted">
            {result.url}
          </a>
        </div>
      </header>

      <form className="job-form" onSubmit={submit}>
        <label>
          <span>Title</span>
          <input value={title} onChange={(e) => setTitle(e.target.value)} required />
        </label>
        <label>
          <span>Artist</span>
          <input value={artist} onChange={(e) => setArtist(e.target.value)} required />
        </label>
        <label>
          <span>Language</span>
          <select value={language} onChange={(e) => setLanguage(e.target.value)}>
            {LANGUAGES.map((l) => (
              <option key={l.code} value={l.code}>
                {l.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>Whisper preset</span>
          <select value={whisperPreset} onChange={(e) => setWhisperPreset(e.target.value)}>
            <option value="fast">Fast</option>
            <option value="balanced">Balanced</option>
            <option value="adlib">Ad-lib heavy</option>
          </select>
        </label>
        <label>
          <span>Whisper model</span>
          <select value={whisperModel} onChange={(e) => setWhisperModel(e.target.value)}>
            {WHISPER_MODELS.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>GAP (ms, optional)</span>
          <input
            type="number"
            min={0}
            step={1}
            value={gapMs}
            onChange={(e) => setGapMs(e.target.value)}
            placeholder="auto"
          />
        </label>

        <label className="job-form__lyrics">
          <span>
            Lyrics{" "}
            <span className="muted" style={{ fontWeight: "normal" }}>
              (optional, but strongly recommended)
            </span>
          </span>
          <textarea
            value={lyrics}
            onChange={(e) => setLyrics(e.target.value)}
            placeholder={
              "Look at the stars\nLook how they shine for you\nAnd everything you do\n\nYeah, they were all yellow"
            }
            rows={10}
          />
          <span className="muted" style={{ fontSize: "0.82rem" }}>
            One line per karaoke line, starting at the first sung line.
            <code>[Chorus]</code> markers are ignored. Pasting the real lyrics
            fixes Whisper's drift on long songs and keeps one note per word.
            If the intro still drifts, open Review and use Set GAP from playhead
            or shift the opening phrase before exporting.
          </span>
        </label>

        <fieldset className="job-form__toggles">
          <legend>Options</legend>
          <label className="toggle">
            <input
              type="checkbox"
              checked={syllabify}
              disabled={lyricsSupplied}
              onChange={(e) => setSyllabify(e.target.checked)}
            />
            Split words into syllables (Whisper-only maps; disabled when lyrics are pasted)
          </label>
          <label className="toggle">
            <input
              type="checkbox"
              checked={useWhisperx}
              onChange={(e) => setUseWhisperx(e.target.checked)}
            />
            Optional WhisperX alignment (requires extra install)
          </label>
          <label className="toggle">
            <input
              type="checkbox"
              checked={useSeparation}
              onChange={(e) => setUseSeparation(e.target.checked)}
            />
            Vocal separation (Demucs)
          </label>
          <label className="toggle">
            <input
              type="checkbox"
              checked={downloadVideo}
              onChange={(e) => setDownloadVideo(e.target.checked)}
            />
            Download video (#VIDEO)
          </label>
          <label className="toggle">
            <input
              type="checkbox"
              checked={downloadCover}
              onChange={(e) => setDownloadCover(e.target.checked)}
            />
            Download cover (#COVER)
          </label>
        </fieldset>

        {error && <div className="error">{error}</div>}

        <div className="job-form__actions">
          <button type="button" className="ghost" onClick={onCancel} disabled={submitting}>
            Back
          </button>
          <button type="submit" disabled={submitting}>
            {submitting ? "Starting..." : "Start mapping"}
          </button>
        </div>
      </form>
    </section>
  );
}

function guessTitleAndArtist(result: SearchResult): { title: string; artist: string } {
  const dashSplit = result.title.split(/\s[-–—]\s/);
  if (dashSplit.length >= 2) {
    return {
      artist: dashSplit[0].trim(),
      title: dashSplit.slice(1).join(" - ").trim(),
    };
  }
  return { title: result.title, artist: result.channel };
}

function formatDuration(total: number): string {
  const m = Math.floor(total / 60);
  const s = String(total % 60).padStart(2, "0");
  return `${m}:${s}`;
}
