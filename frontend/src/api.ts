export type SearchResult = {
  video_id: string;
  title: string;
  channel: string;
  duration: number | null;
  thumbnail: string | null;
  url: string;
};

export type JobStatus = "queued" | "downloading" | "mapping" | "done" | "error";

export type Job = {
  id: string;
  status: JobStatus;
  error: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  request: {
    kind?: "youtube" | "local" | "import";
    video_id: string;
    title: string;
    artist: string;
    language: string | null;
    whisper_model: string;
    whisper_preset?: string;
    use_whisperx?: boolean;
    use_vocal_separation: boolean;
    download_video: boolean;
    download_cover: boolean;
    lyrics_supplied?: boolean;
    syllabify?: boolean;
  };
  alignment_summary?: AlignmentSummary | null;
  output_dir: string | null;
  files: {
    audio: string | null;
    video: string | null;
    cover: string | null;
    txt: string | null;
  };
  latest_log_seq: number;
};

export type AlignmentSummary = {
  phrase0?: {
    index: number;
    words: number;
    anchored: number;
    interpolated: number;
  };
  phrases?: {
    index: number;
    words: number;
    anchored: number;
    interpolated: number;
  }[];
  first_anchor?: { index: number; text: string; start: number } | null;
  gap_seconds?: number | null;
  gap_ms?: number | null;
  bpm?: number | null;
  quality?: "good" | "caution" | "poor";
  unreliable?: boolean;
  token_match_ratio?: number;
  anchored_ratio?: number;
  interpolated_ratio?: number;
  lyric_words?: number;
  whisper_words?: number;
  max_interpolated_run?: number;
  risky_phrases?: number[];
  warnings?: string[];
};

export type RealignJobInput = {
  lyrics?: string | null;
  gap_ms?: number | null;
  bpm?: number | null;
  whisper_preset?: string | null;
  whisper_model?: string | null;
  use_whisperx?: boolean | null;
  re_transcribe?: boolean;
};

export type CreateJobInput = {
  video_id: string;
  title?: string;
  artist?: string;
  language?: string | null;
  whisper_model?: string;
  whisper_preset?: string;
  use_whisperx?: boolean;
  use_vocal_separation?: boolean;
  download_video?: boolean;
  download_cover?: boolean;
  bpm?: number | null;
  gap_ms?: number | null;
  lyrics?: string;
  syllabify?: boolean;
};

export type HealthInfo = {
  status: string;
  yt_dlp: boolean;
  data_dir: string;
  platform: { ok: boolean; checks: { name: string; ok: boolean; detail: string }[] };
  windows_note?: string;
};

export type EditableNoteType = ":" | "*" | "F" | "R" | "G";

export type EditableNote = {
  id: number;
  type: EditableNoteType;
  start_beat: number;
  duration: number;
  pitch: number;
  text: string;
  interpolated?: boolean;
};

export type EditablePhrase = {
  index: number;
  notes: EditableNote[];
};

export type EditableSong = {
  title: string;
  artist: string;
  audio_filename: string;
  video_filename: string | null;
  cover_filename: string | null;
  bpm: number;
  gap_ms: number;
  language: string | null;
  year: number | null;
  genre: string | null;
  phrases: EditablePhrase[];
};

const BASE = (import.meta.env.VITE_API_URL as string | undefined) ?? "";

async function readError(res: Response): Promise<string> {
  let detail = `${res.status} ${res.statusText}`;
  try {
    const body = await res.json();
    if (body?.detail) detail = String(body.detail);
  } catch {
    /* ignore */
  }
  return detail;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    throw new Error(await readError(res));
  }
  return (await res.json()) as T;
}

export function searchYoutube(q: string, limit = 10) {
  const params = new URLSearchParams({ q, limit: String(limit) });
  return request<{ query: string; results: SearchResult[] }>(
    `/api/youtube/search?${params.toString()}`,
  );
}

export function createJob(input: CreateJobInput) {
  return request<Job>("/api/jobs", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function createLocalJob(form: FormData) {
  const res = await fetch(`${BASE}/api/jobs/local`, { method: "POST", body: form });
  if (!res.ok) {
    throw new Error(await readError(res));
  }
  return (await res.json()) as Job;
}

export async function createImportJob(form: FormData) {
  const res = await fetch(`${BASE}/api/jobs/import`, { method: "POST", body: form });
  if (!res.ok) {
    throw new Error(await readError(res));
  }
  return (await res.json()) as Job;
}

export function getHealth() {
  return request<HealthInfo>("/api/health");
}

export function getJob(id: string) {
  return request<Job>(`/api/jobs/${id}`);
}

export function listJobs() {
  return request<{ jobs: Job[] }>("/api/jobs");
}

export function getAlignment(jobId: string) {
  return request<AlignmentSummary>(`/api/jobs/${jobId}/alignment`);
}

export function realignJob(jobId: string, input: RealignJobInput) {
  return request<Job>(`/api/jobs/${jobId}/realign`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function retryJob(jobId: string) {
  return request<Job>(`/api/jobs/${jobId}/retry`, { method: "POST" });
}

export function cancelJob(jobId: string) {
  return request<Job>(`/api/jobs/${jobId}/cancel`, { method: "POST" });
}

export function deleteJob(jobId: string) {
  return request<{ ok: boolean }>(`/api/jobs/${jobId}`, { method: "DELETE" });
}

export function fileUrl(
  jobId: string,
  kind:
    | "audio"
    | "video"
    | "cover"
    | "txt"
    | "alignment_debug"
    | "alignment_summary"
    | "alignment_meta"
    | "logs",
) {
  return `${BASE}/api/jobs/${jobId}/files/${kind}`;
}

export function zipUrl(jobId: string) {
  return `${BASE}/api/jobs/${jobId}/zip`;
}

export function eventsUrl(jobId: string) {
  return `${BASE}/api/jobs/${jobId}/events`;
}

export function getSong(jobId: string) {
  return request<EditableSong>(`/api/jobs/${jobId}/song`);
}

export function putSong(jobId: string, song: EditableSong) {
  return request<EditableSong>(`/api/jobs/${jobId}/song`, {
    method: "PUT",
    body: JSON.stringify(song),
  });
}
