import { useState } from "react";

import { searchYoutube, type SearchResult } from "../api";

type Props = {
  onPick: (result: SearchResult) => void;
};

export function SearchPanel({ onPick }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function runSearch(event: React.FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const data = await searchYoutube(query.trim(), 12);
      setResults(data.results);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setResults([]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="card">
      <form className="search" onSubmit={runSearch}>
        <input
          autoFocus
          type="search"
          placeholder="Search YouTube for a song..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button type="submit" disabled={loading || !query.trim()}>
          {loading ? "Searching..." : "Search"}
        </button>
      </form>

      {error && <div className="error">{error}</div>}

      {results.length === 0 && !loading && !error && (
        <p className="muted">Type a song title and artist, e.g. <code>demoner billybool</code>.</p>
      )}

      <ul className="results">
        {results.map((r) => (
          <li key={r.video_id} className="result">
            <button
              className="result__hit"
              onClick={() => onPick(r)}
              type="button"
              title={r.title}
            >
              {r.thumbnail ? (
                <img src={r.thumbnail} alt="" loading="lazy" />
              ) : (
                <div className="result__thumb-placeholder" aria-hidden />
              )}
              <div className="result__meta">
                <strong className="result__title">{r.title}</strong>
                <span className="muted">
                  {r.channel}
                  {r.duration ? ` · ${formatDuration(r.duration)}` : ""}
                </span>
              </div>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function formatDuration(total: number): string {
  const m = Math.floor(total / 60);
  const s = String(total % 60).padStart(2, "0");
  return `${m}:${s}`;
}
