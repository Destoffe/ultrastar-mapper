import { useEffect, useRef, useState } from "react";

import {
  cancelJob,
  eventsUrl,
  fileUrl,
  getJob,
  realignJob,
  retryJob,
  zipUrl,
  type Job,
} from "../api";

type Props = {
  jobId: string;
  onReview?: (jobId: string) => void;
};

type LogLine = { seq: number; message: string };

const STAGE_ORDER = ["queued", "downloading", "mapping", "done", "error"] as const;

export function JobView({ jobId, onReview }: Props) {
  const [job, setJob] = useState<Job | null>(null);
  const [logs, setLogs] = useState<LogLine[]>([]);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [realignLyrics, setRealignLyrics] = useState("");
  const [realignGap, setRealignGap] = useState("");
  const [realignBusy, setRealignBusy] = useState(false);
  const logEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    getJob(jobId)
      .then((loaded) => {
        setJob(loaded);
        setLoadError(null);
      })
      .catch((err) => {
        setLoadError(err instanceof Error ? err.message : String(err));
      });

    const source = new EventSource(eventsUrl(jobId));
    source.addEventListener("log", (event: MessageEvent) => {
      try {
        const data = JSON.parse(event.data) as LogLine;
        setLogs((prev) => [...prev, data]);
      } catch {
        /* ignore malformed lines */
      }
    });
    source.addEventListener("status", () => {
      getJob(jobId).then(setJob).catch(() => {});
    });
    source.addEventListener("end", (event: MessageEvent) => {
      try {
        setJob(JSON.parse(event.data) as Job);
      } catch {
        /* ignore */
      }
      setStreamError(null);
      source.close();
    });
    source.onerror = () => {
      getJob(jobId)
        .then((latest) => {
          setJob(latest);
          if (latest.status === "done" || latest.status === "error") {
            setStreamError(null);
          } else {
            setStreamError("Lost connection to server. Refresh to reconnect.");
          }
        })
        .catch(() => {
          setStreamError("Lost connection to server. Refresh to reconnect.");
        });
      source.close();
    };
    return () => source.close();
  }, [jobId]);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [logs.length]);

  async function submitRealign(event: React.FormEvent) {
    event.preventDefault();
    setRealignBusy(true);
    try {
      const gap = realignGap.trim() ? Number(realignGap) : null;
      const updated = await realignJob(jobId, {
        lyrics: realignLyrics.trim() || null,
        gap_ms: Number.isFinite(gap) ? gap : null,
      });
      setJob(updated);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      setRealignBusy(false);
    }
  }

  return (
    <section className="card">
      <header className="job-view__header">
        <h2>
          {job?.request.title || "Mapping..."}
          {job?.request.artist ? ` · ${job.request.artist}` : ""}
        </h2>
        <div className="muted">id {jobId}</div>
      </header>

      <Stages job={job} />

      {loadError && <div className="error">{loadError}</div>}
      {job?.error && <div className="error">{job.error}</div>}
      {streamError && !job?.error && <div className="error">{streamError}</div>}

      {job && job.status !== "done" && job.status !== "queued" && (
        <div className="job-view__actions">
          <button type="button" className="button--ghost" onClick={() => cancelJob(jobId).then(setJob)}>
            Cancel job
          </button>
        </div>
      )}

      {job?.status === "error" && (
        <div className="job-view__actions">
          <button type="button" className="button" onClick={() => retryJob(jobId).then(setJob)}>
            Retry job
          </button>
        </div>
      )}

      {job?.alignment_summary && (
        <div className="alignment-report">
          <h3>Alignment summary</h3>
          {job.alignment_summary.quality && job.alignment_summary.quality !== "good" && (
            <p
              className={`alignment-report__quality alignment-report__quality--${job.alignment_summary.quality}`}
            >
              Lyric fit: {job.alignment_summary.quality}
              {job.alignment_summary.unreliable
                ? " — pasted lyrics do not match Whisper closely; timing may be wrong."
                : " — review interpolated notes in the editor."}
            </p>
          )}
          {job.alignment_summary.phrase0 && (
            <p>
              Phrase 0: {job.alignment_summary.phrase0.anchored}/
              {job.alignment_summary.phrase0.words} anchored
              {job.alignment_summary.phrase0.interpolated > 0
                ? ` (${job.alignment_summary.phrase0.interpolated} interpolated)`
                : ""}
            </p>
          )}
          {job.alignment_summary.phrases?.map((phrase) => (
            <p key={phrase.index} className="muted">
              Phrase {phrase.index}: {phrase.anchored}/{phrase.words} anchored
            </p>
          ))}
          {job.alignment_summary.first_anchor && (
            <p className="muted">
              First anchor: {job.alignment_summary.first_anchor.text} at{" "}
              {job.alignment_summary.first_anchor.start.toFixed(2)}s
            </p>
          )}
          {job.alignment_summary.gap_ms != null && (
            <p className="muted">Estimated GAP: {Math.round(job.alignment_summary.gap_ms)} ms</p>
          )}
          {job.alignment_summary.token_match_ratio != null && (
            <p className="muted">
              Whisper vs pasted lyric match: {Math.round(job.alignment_summary.token_match_ratio * 100)}%
            </p>
          )}
          {job.alignment_summary.warnings?.map((warning) => (
            <p key={warning} className="alignment-report__warning">
              {warning}
            </p>
          ))}
          <a className="button--ghost" href={fileUrl(jobId, "alignment_debug")}>
            Download alignment_debug.json
          </a>
        </div>
      )}

      {job?.status === "done" && job.request.kind !== "import" && (
        <form className="realign-form" onSubmit={submitRealign}>
          <h3>Re-align lyrics</h3>
          <p className="muted">
            Reuses cached vocals and Whisper output when available. Update pasted lyrics or GAP,
            then re-run alignment without downloading again.
          </p>
          <label>
            Lyrics
            <textarea
              rows={6}
              value={realignLyrics}
              onChange={(e) => setRealignLyrics(e.target.value)}
              placeholder="Leave blank to keep the job lyrics"
            />
          </label>
          <label>
            GAP override (ms)
            <input
              type="number"
              value={realignGap}
              onChange={(e) => setRealignGap(e.target.value)}
              placeholder="Optional"
            />
          </label>
          <button type="submit" className="button" disabled={realignBusy}>
            {realignBusy ? "Re-aligning…" : "Re-align"}
          </button>
        </form>
      )}

      {job?.status === "done" && (
        <div className="downloads">
          {onReview && (
            <button
              type="button"
              className="button button--ghost"
              onClick={() => onReview(jobId)}
            >
              Review and edit notes
            </button>
          )}
          <a className="button" href={zipUrl(jobId)}>
            Download .zip (txt + audio + video)
          </a>
          <a className="button--ghost" href={fileUrl(jobId, "logs")}>
            Download log
          </a>
          {job.files.txt && <a href={fileUrl(jobId, "txt")}>{job.files.txt}</a>}
          {job.files.audio && <a href={fileUrl(jobId, "audio")}>{job.files.audio}</a>}
          {job.files.video && <a href={fileUrl(jobId, "video")}>{job.files.video}</a>}
          {job.files.cover && <a href={fileUrl(jobId, "cover")}>{job.files.cover}</a>}
          {job.output_dir && (
            <p className="muted">
              Folder on disk: <code>{job.output_dir}</code>
            </p>
          )}
        </div>
      )}

      <details className="logs" open>
        <summary>Log ({logs.length} lines)</summary>
        <pre>
          {logs.map((line) => (
            <div key={line.seq}>{line.message}</div>
          ))}
          <div ref={logEndRef} />
        </pre>
      </details>
    </section>
  );
}

function Stages({ job }: { job: Job | null }) {
  const status = job?.status ?? "queued";
  const errored = status === "error";
  const reachedIdx = STAGE_ORDER.indexOf(status as (typeof STAGE_ORDER)[number]);
  const activeIdx = errored ? STAGE_ORDER.length - 1 : reachedIdx;

  return (
    <ol className="stages">
      {STAGE_ORDER.map((stage, idx) => {
        const reached = activeIdx >= idx;
        const active = !errored && status === stage;
        return (
          <li
            key={stage}
            className={[
              "stage",
              reached ? "stage--reached" : "",
              active ? "stage--active" : "",
              errored && stage === "error" ? "stage--errored" : "",
            ]
              .filter(Boolean)
              .join(" ")}
          >
            <span className="stage__dot" />
            <span className="stage__label">{stage}</span>
          </li>
        );
      })}
    </ol>
  );
}
