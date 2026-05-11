import { useEffect, useState } from "react";

import { createImportJob, createLocalJob, listJobs, type Job } from "../api";

type Props = {
  onCreated: (job: Job) => void;
};

export function LocalImportPanel({ onCreated }: Props) {
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [txtFile, setTxtFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [artist, setArtist] = useState("Unknown");
  const [lyrics, setLyrics] = useState("");
  const [whisperPreset, setWhisperPreset] = useState("balanced");
  const [gapMs, setGapMs] = useState("");
  const [useWhisperx, setUseWhisperx] = useState(false);
  const [useVocalSeparation, setUseVocalSeparation] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [recentJobs, setRecentJobs] = useState<Job[]>([]);

  useEffect(() => {
    refreshJobs();
  }, []);

  async function refreshJobs() {
    try {
      const data = await listJobs();
      setRecentJobs(data.jobs.slice(0, 8));
    } catch {
      setRecentJobs([]);
    }
  }

  async function submitLocal(event: React.FormEvent) {
    event.preventDefault();
    if (!audioFile) return;
    setSubmitting(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("audio", audioFile);
      form.append("title", title || audioFile.name.replace(/\.[^.]+$/, ""));
      form.append("artist", artist);
      form.append("whisper_preset", whisperPreset);
      form.append("use_whisperx", String(useWhisperx));
      form.append("use_vocal_separation", String(useVocalSeparation));
      if (gapMs.trim()) form.append("gap_ms", gapMs);
      form.append("lyrics", lyrics);
      const job = await createLocalJob(form);
      onCreated(job);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  async function submitImport(event: React.FormEvent) {
    event.preventDefault();
    if (!txtFile) return;
    setSubmitting(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("txt", txtFile);
      if (audioFile) form.append("audio", audioFile);
      form.append("title", title || txtFile.name.replace(/\.[^.]+$/, ""));
      form.append("artist", artist);
      const job = await createImportJob(form);
      onCreated(job);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="card">
      <h2>Local files</h2>
      <p className="muted">
        Map a local audio file or import an existing UltraStar <code>.txt</code> for editing.
      </p>

      <form className="job-form" onSubmit={submitLocal}>
        <label>
          <span>Audio file</span>
          <input
            type="file"
            accept="audio/*"
            onChange={(e) => setAudioFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <label>
          <span>Title</span>
          <input value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label>
          <span>Artist</span>
          <input value={artist} onChange={(e) => setArtist(e.target.value)} />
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
          <span>GAP override (ms)</span>
          <input value={gapMs} onChange={(e) => setGapMs(e.target.value)} placeholder="Optional" />
        </label>
        <label className="job-form__checkbox">
          <input
            type="checkbox"
            checked={useWhisperx}
            onChange={(e) => setUseWhisperx(e.target.checked)}
          />
          Use WhisperX alignment (optional)
        </label>
        <label className="job-form__checkbox">
          <input
            type="checkbox"
            checked={useVocalSeparation}
            onChange={(e) => setUseVocalSeparation(e.target.checked)}
          />
          Separate vocals with Demucs
        </label>
        <label className="job-form__lyrics">
          <span>Lyrics (optional)</span>
          <textarea value={lyrics} onChange={(e) => setLyrics(e.target.value)} rows={6} />
        </label>
        <button type="submit" disabled={submitting || !audioFile}>
          {submitting ? "Starting..." : "Map local audio"}
        </button>
      </form>

      <form className="job-form" onSubmit={submitImport}>
        <label>
          <span>UltraStar .txt</span>
          <input
            type="file"
            accept=".txt,text/plain"
            onChange={(e) => setTxtFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <button type="submit" disabled={submitting || !txtFile}>
          {submitting ? "Importing..." : "Import .txt for editing"}
        </button>
      </form>

      {error && <div className="error">{error}</div>}

      <div className="job-history">
        <div className="job-history__header">
          <h3>Recent jobs</h3>
          <button type="button" className="button--ghost" onClick={refreshJobs}>
            Refresh
          </button>
        </div>
        <ul className="job-history__list">
          {recentJobs.map((job) => (
            <li key={job.id}>
              <button type="button" onClick={() => onCreated(job)}>
                {job.request.title || job.id} · {job.status}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
