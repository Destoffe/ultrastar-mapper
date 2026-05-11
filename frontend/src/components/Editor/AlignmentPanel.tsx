import { useEffect, useState } from "react";

import { fileUrl, getAlignment, type AlignmentSummary } from "../../api";

type Props = {
  jobId: string;
};

export function AlignmentPanel({ jobId }: Props) {
  const [summary, setSummary] = useState<AlignmentSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getAlignment(jobId)
      .then((data) => {
        setSummary(data);
        setError(null);
      })
      .catch((err) => {
        setSummary(null);
        setError(err instanceof Error ? err.message : String(err));
      });
  }, [jobId]);

  return (
    <aside className="editor__panel">
      <h3>Alignment</h3>
      {error && <p className="muted">{error}</p>}
      {!summary && !error && <p className="muted">No alignment summary for this job.</p>}
      {summary?.phrase0 && (
        <p>
          Phrase 0: {summary.phrase0.anchored}/{summary.phrase0.words} anchored
        </p>
      )}
      {summary?.phrases?.map((phrase) => (
        <p key={phrase.index} className="muted">
          Phrase {phrase.index}: {phrase.anchored}/{phrase.words} anchored
        </p>
      ))}
      {summary?.first_anchor && (
        <p className="muted">
          First anchor: {summary.first_anchor.text} at {summary.first_anchor.start.toFixed(2)}s
        </p>
      )}
      {summary?.gap_ms != null && (
        <p className="muted">Estimated GAP: {Math.round(summary.gap_ms)} ms</p>
      )}
      {summary?.quality && summary.quality !== "good" && (
        <p className={`alignment-report__quality alignment-report__quality--${summary.quality}`}>
          Lyric fit: {summary.quality}
        </p>
      )}
      {summary?.warnings?.map((warning) => (
        <p key={warning} className="alignment-report__warning">
          {warning}
        </p>
      ))}
      <a className="button--ghost" href={fileUrl(jobId, "alignment_debug")}>
        alignment_debug.json
      </a>
    </aside>
  );
}
