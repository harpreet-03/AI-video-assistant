const API_BASE = import.meta.env.VITE_API_BASE || "http://localhost:8000";

export type MeetingStatus = "pending" | "transcribing" | "ready" | "failed";

export interface Meeting {
  id: string;
  status: MeetingStatus;
  title: string | null;
  source: string;
  language: string;
  error: string | null;
  transcript_preview: string;
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export function createMeeting(source: string, language: string) {
  return request<{ meeting_id: string; status: MeetingStatus }>("/api/meetings", {
    method: "POST",
    body: JSON.stringify({ source, language }),
  });
}

export function getMeeting(id: string) {
  return request<Meeting>(`/api/meetings/${id}`);
}

export function getSummary(id: string) {
  return request<{ summary: string }>(`/api/meetings/${id}/summary`);
}

export function getActionItems(id: string) {
  return request<{ action_items: string }>(`/api/meetings/${id}/action-items`);
}

export function getKeyDecisions(id: string) {
  return request<{ key_decisions: string }>(`/api/meetings/${id}/decisions`);
}

export function getOpenQuestions(id: string) {
  return request<{ open_questions: string }>(`/api/meetings/${id}/questions`);
}

export function askQuestion(id: string, question: string) {
  return request<{ answer: string }>(`/api/meetings/${id}/ask`, {
    method: "POST",
    body: JSON.stringify({ question }),
  });
}

/** Polls a meeting's status until it's ready or failed. Calls onUpdate on every poll. */
export function pollMeeting(
  id: string,
  onUpdate: (meeting: Meeting) => void,
  intervalMs = 3000
): () => void {
  let stopped = false;

  const tick = async () => {
    if (stopped) return;
    try {
      const meeting = await getMeeting(id);
      onUpdate(meeting);
      if (meeting.status === "ready" || meeting.status === "failed") return;
    } catch (e) {
      // transient network hiccup — keep polling rather than giving up
    }
    if (!stopped) setTimeout(tick, intervalMs);
  };

  tick();
  return () => {
    stopped = true;
  };
}