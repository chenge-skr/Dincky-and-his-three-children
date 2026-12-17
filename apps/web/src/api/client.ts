import type {
  AskVideoResponse,
  AgentGraphInfo,
  BuildInfo,
  Calibration,
  Debate,
  CleanupPreview,
  DiffItem,
  DraftsInfo,
  DerivationResult,
  Course,
  Coverage,
  Cue,
  Current,
  DeleteCourseResult,
  EventResponse,
  EvidenceItem,
  GoalInfo,
  IntakeResult,
  Mastery,
  MessageItem,
  NextStageResult,
  PackInfo,
  Mode,
  Plan,
  QuestionBrief,
  QaResponse,
  ShareDoc,
  ResourceItem,
  ReportInfo,
  Reviews,
  StageSummary,
  Stages,
  SwapResult,
  TermsResponse,
  TraceItem,
  TodayInfo,
  UploadResult,
  VideoItem,
} from "./types";

const BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return (await res.json()) as T;
}

export const api = {
  createCourse: (body: {
    pack_id: string;
    subject: string;
    goal_type: string;
    mode: Mode;
    deadline_days: number;
    daily_minutes: number;
    async_build?: boolean;
    force_custom?: boolean;
    await_materials?: boolean;
  }) =>
    request<Course>("/courses", { method: "POST", body: JSON.stringify(body) }),

  parseIntake: (text: string, history: string[] = []) =>
    request<IntakeResult>("/intake/parse", {
      method: "POST",
      body: JSON.stringify({ text, history }),
    }),

  course: (id: number) => request<Course>(`/courses/${id}`),
  goal: (id: number) => request<GoalInfo>(`/courses/${id}/goal`),
  deleteCourse: (id: number) =>
    request<DeleteCourseResult>(`/courses/${id}`, { method: "DELETE" }),
  courses: () => request<Course[]>("/courses"),
  build: (id: number) => request<BuildInfo>(`/courses/${id}/build`),
  agents: (id: number) => request<AgentGraphInfo>(`/courses/${id}/agents`),
  retryBuild: (id: number) =>
    request<BuildInfo>(`/courses/${id}/build/retry`, { method: "POST" }),
  plan: (id: number) => request<Plan>(`/courses/${id}/plan`),
  stages: (id: number) => request<Stages>(`/courses/${id}/stages`),
  coverage: (id: number) => request<Coverage>(`/courses/${id}/coverage`),
  mastery: (id: number) => request<Mastery>(`/courses/${id}/mastery`),
  current: (id: number) => request<Current>(`/courses/${id}/current`),
  selectNextStage: (id: number) =>
    request<NextStageResult>(`/courses/${id}/next-stage/select`, { method: "POST" }),
  summary: (id: number, stageId: number) =>
    request<StageSummary>(`/courses/${id}/stages/${stageId}/summary`),

  event: (
    id: number,
    body: {
      type: "answer" | "help" | "skip" | "resume";
      question_id?: number;
      selected?: string;
      help_level?: number;
      playback_ms?: number;
      event_id?: string;
      review?: boolean;
    },
  ) => {
    const eventId =
      body.event_id ??
      (typeof crypto !== "undefined" && "randomUUID" in crypto
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(36).slice(2)}`);
    return request<EventResponse>(`/courses/${id}/events`, {
      method: "POST",
      body: JSON.stringify({ ...body, event_id: eventId }),
    });
  },

  videos: (courseId: number) =>
    request<{ videos: VideoItem[] }>(`/courses/${courseId}/videos`).then((r) => r.videos),
  indexVideo: (courseId: number, resourceId: number) =>
    request<{ queued: boolean; status: string }>(`/courses/${courseId}/videos/${resourceId}/index`, { method: "POST" }),

  cues: (resourceId: number) =>
    request<{ cues: Cue[]; duration_ms: number | null }>(`/videos/${resourceId}/cues`),

  askVideo: (courseId: number, body: { resource_id: number; t_ms: number; question: string; bbox?: number[] }) =>
    request<AskVideoResponse>(`/courses/${courseId}/videos/ask`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  resources: (courseId: number) =>
    request<{ resources: ResourceItem[] }>(`/courses/${courseId}/resources`).then((r) => r.resources),

  swapSource: (courseId: number, conceptCode: string) =>
    request<SwapResult>(`/courses/${courseId}/coverage/${conceptCode}/swap`, { method: "POST" }),
  swapVideo: (courseId: number, conceptCode: string) =>
    request<SwapResult>(`/courses/${courseId}/coverage/${conceptCode}/video-swap`, {
      method: "POST",
    }),
  skipCoverage: (courseId: number, conceptCode: string) =>
    request<{ status: string; concept_code: string }>(
      `/courses/${courseId}/coverage/${conceptCode}/skip`,
      { method: "POST" },
    ),
  today: (courseId: number) => request<TodayInfo>(`/courses/${courseId}/today`),
  questions: (courseId: number) =>
    request<{ questions: QuestionBrief[] }>(`/courses/${courseId}/questions`).then((r) => r.questions),
  runDebate: (courseId: number, questionId?: number) =>
    request<Debate>(`/courses/${courseId}/debates`, {
      method: "POST",
      body: JSON.stringify({ question_id: questionId ?? null }),
    }),

  checkDerivation: (courseId: number, questionId: number, steps: string[]) =>
    request<DerivationResult>(`/courses/${courseId}/derivations`, {
      method: "POST",
      body: JSON.stringify({ question_id: questionId, steps }),
    }),
  calibration: (courseId: number) => request<Calibration>(`/courses/${courseId}/calibration`),
  evidences: (courseId: number) =>
    request<{ evidences: EvidenceItem[] }>(`/courses/${courseId}/evidences`).then((r) => r.evidences),
  evidence: (courseId: number, evidenceId: number) =>
    request<EvidenceItem>(`/courses/${courseId}/evidences/${evidenceId}`),
  askQa: (courseId: number, question: string) =>
    request<QaResponse>(`/courses/${courseId}/messages`, {
      method: "POST",
      body: JSON.stringify({ question }),
    }),
  askLearning: async (courseId: number, body: { question: string; card_id: number; help_level?: number }, onStatus: (message: string) => void): Promise<QaResponse> => {
    const response = await fetch(`${BASE}/courses/${courseId}/messages/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok || !response.body) throw new Error("助教服务暂时不可用，请重试。");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let result: QaResponse | undefined;
    const handle = (line: string) => {
      if (!line.trim()) return;
      const event = JSON.parse(line);
      if (event.type === "status") onStatus(event.message);
      if (event.type === "error") throw new Error(event.message);
      if (event.type === "result") result = event.data as QaResponse;
    };
    try {
      while (true) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value, { stream: !done });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        lines.forEach(handle);
        if (done) break;
      }
      handle(buffer);
    } finally {
      reader.releaseLock();
    }
    if (!result) throw new Error("助教回答连接中断，请重试。");
    return result;
  },
  messages: (courseId: number) =>
    request<{ messages: MessageItem[] }>(`/courses/${courseId}/messages`).then((r) => r.messages),
  packs: () => request<{ packs: PackInfo[] }>("/packs").then((r) => r.packs),
  createShare: (courseId: number) =>
    request<{ token: string; path: string }>(`/courses/${courseId}/shares`, { method: "POST" }),
  share: (token: string) => request<ShareDoc>(`/shares/${token}`),
  createHandoff: (courseId: number) =>
    request<{ token: string; path: string; stage_id: number | null }>(
      `/courses/${courseId}/handoff`,
      { method: "POST" },
    ),
  handoff: (token: string) =>
    request<{ course_id: number; stage_id: number | null; cursor: number }>(`/handoff/${token}`),
  terms: (courseId: number, refresh = false) =>
    request<TermsResponse>(
      `/courses/${courseId}/terms${refresh ? "?refresh=true" : ""}`,
    ),
  reviews: (courseId: number) => request<Reviews>(`/courses/${courseId}/reviews`),
  drafts: (courseId: number) => request<DraftsInfo>(`/courses/${courseId}/drafts`),
  cleanupPreview: (courseId: number) =>
    request<CleanupPreview>(`/courses/${courseId}/structure/cleanup`),
  cleanupApply: (courseId: number) =>
    request<{ merged_groups: number; merged_stages: number }>(
      `/courses/${courseId}/structure/cleanup`,
      { method: "POST" },
    ),
  freezeContent: (courseId: number) =>
    request<{ status: string; content_version: number }>(
      `/courses/${courseId}/content/freeze`,
      { method: "POST" },
    ),
  approveDraft: (courseId: number, questionId: number) =>
    request<{ status: string; content_version: number }>(
      `/courses/${courseId}/drafts/${questionId}/approve`,
      { method: "POST" },
    ),
  rejectDraft: (courseId: number, questionId: number) =>
    request<{ status: string }>(`/courses/${courseId}/drafts/${questionId}/reject`, {
      method: "POST",
    }),
  report: (courseId: number) => request<ReportInfo>(`/courses/${courseId}/report`),
  diffs: (courseId: number) =>
    request<{ diffs: DiffItem[] }>(`/courses/${courseId}/diffs`).then((r) => r.diffs),
  traces: (courseId: number) =>
    request<{ events: TraceItem[] }>(`/courses/${courseId}/traces`).then((r) => r.events),

  upload: async (courseId: number, file: File): Promise<UploadResult> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${BASE}/courses/${courseId}/resources/upload`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
    return (await res.json()) as UploadResult;
  },
  compileMaterials: async (courseId: number, files: File[]): Promise<{ course_id: number; status: string }> => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    const res = await fetch(`${BASE}/courses/${courseId}/resources/compile`, { method: "POST", body: form });
    if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
    return res.json();
  },
};
