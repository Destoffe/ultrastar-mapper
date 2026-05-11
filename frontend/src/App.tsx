import { useEffect, useState } from "react";

import type { HealthInfo, Job, SearchResult } from "./api";
import { getHealth } from "./api";
import { JobView } from "./components/JobView";
import { JobHistoryPanel } from "./components/JobHistoryPanel";
import { SearchPanel } from "./components/SearchPanel";
import { JobForm } from "./components/JobForm";
import { LocalImportPanel } from "./components/LocalImportPanel";
import { EditorView } from "./components/Editor/EditorView";

type Stage =
  | { kind: "search" }
  | { kind: "configure"; result: SearchResult }
  | { kind: "running"; job: Job }
  | { kind: "review"; jobId: string };

export default function App() {
  const [stage, setStage] = useState<Stage>({ kind: "search" });
  const [health, setHealth] = useState<HealthInfo | null>(null);

  useEffect(() => {
    getHealth()
      .then(setHealth)
      .catch(() => {});
  }, []);

  return (
    <div className={`app${stage.kind === "review" ? " app--editor" : ""}`}>
      <header className="app__header">
        <h1>UltraStar Mapper</h1>
        <p className="muted">
          Search YouTube, download audio + video, and generate a Karedi-ready
          karaoke <code>.txt</code>.
        </p>
        {stage.kind !== "search" && (
          <button
            className="link"
            onClick={() => setStage({ kind: "search" })}
            type="button"
          >
            ← New search
          </button>
        )}
      </header>

      <main>
        {stage.kind === "search" && (
          <>
            {health && (
              <section className="card platform-health">
                <h2>Platform checks</h2>
                <ul>
                  <li className={health.yt_dlp ? "ok" : "warn"}>
                    yt-dlp: {health.yt_dlp ? "ready" : "missing"}
                  </li>
                  {health.platform.checks.map((check) => (
                    <li key={check.name} className={check.ok ? "ok" : "warn"}>
                      {check.name}: {check.detail}
                    </li>
                  ))}
                </ul>
                {!health.platform.ok && health.windows_note && (
                  <p className="muted">{health.windows_note}</p>
                )}
              </section>
            )}
            <SearchPanel onPick={(result) => setStage({ kind: "configure", result })} />
            <LocalImportPanel
              onCreated={(job) =>
                setStage(
                  job.status === "done" ? { kind: "review", jobId: job.id } : { kind: "running", job },
                )
              }
            />
            <JobHistoryPanel
              onOpenJob={(job) => setStage({ kind: "running", job })}
              onEditJob={(job) => setStage({ kind: "review", jobId: job.id })}
            />
          </>
        )}

        {stage.kind === "configure" && (
          <JobForm
            result={stage.result}
            onCancel={() => setStage({ kind: "search" })}
            onCreated={(job) => setStage({ kind: "running", job })}
          />
        )}

        {stage.kind === "running" && (
          <JobView
            jobId={stage.job.id}
            onReview={(jobId) => setStage({ kind: "review", jobId })}
          />
        )}

        {stage.kind === "review" && (
          <EditorView
            jobId={stage.jobId}
            onBack={() => setStage({ kind: "search" })}
          />
        )}
      </main>

      <footer className="app__footer muted">
        <span>Local app. Only process content you have rights to.</span>
      </footer>
    </div>
  );
}
