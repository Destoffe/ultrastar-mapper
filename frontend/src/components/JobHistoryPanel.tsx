import { useEffect, useState } from "react";

import { deleteJob, listJobs, type Job } from "../api";

type Props = {
  onOpenJob: (job: Job) => void;
  onEditJob: (job: Job) => void;
};

export function JobHistoryPanel({ onOpenJob, onEditJob }: Props) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    refresh();
  }, []);

  async function refresh() {
    try {
      const data = await listJobs();
      setJobs(data.jobs.slice(0, 20));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setJobs([]);
    }
  }

  return (
    <section className="card job-history">
      <header className="job-history__header">
        <h2>Recent jobs</h2>
        <button type="button" className="button--ghost" onClick={refresh}>
          Refresh
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {jobs.length === 0 ? (
        <p className="muted">No jobs yet.</p>
      ) : (
        <ul className="job-history__list">
          {jobs.map((job) => (
            <li key={job.id} className="job-history__item">
              <div className="job-history__meta">
                <strong>{job.request.title || job.id}</strong>
                <span className="muted">
                  {job.request.kind ?? "youtube"} · {job.status}
                  {job.created_at ? ` · ${new Date(job.created_at).toLocaleString()}` : ""}
                </span>
              </div>
              <div className="job-history__actions">
                <button type="button" className="button--ghost" onClick={() => onOpenJob(job)}>
                  Open
                </button>
                {job.status === "done" && (
                  <button type="button" className="button--ghost" onClick={() => onEditJob(job)}>
                    Edit
                  </button>
                )}
                <button
                  type="button"
                  className="button--ghost"
                  onClick={async () => {
                    await deleteJob(job.id);
                    refresh();
                  }}
                >
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
