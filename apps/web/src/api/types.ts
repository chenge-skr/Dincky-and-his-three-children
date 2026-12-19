export type Mode = "fast" | "steady" | "deep";

export interface DeleteCourseResult {
  deleted: boolean;
  course_id: number;
  files_deleted: boolean;
  message: string;
}

export interface Course {
  id: number;
  subject: string;
  goal_type: string;
  mode: Mode;
  learning_mode: "source" | "assist";
  deadline_days: number;
  daily_minutes: number;
  status: string;
}

export interface Provenance {
  course_id: number;
  learning_mode: "source" | "assist";
  content: Record<string, number>;
  questions: Record<string, number>;
  evidence_count: number;
  resource_count: number;
}

export interface GoalInfo {
  course_id: number;
  goal_type: string;
  acceptance: string;
  note: string;
  dimensions: string[];
}

export interface IntakeResult {
  subject: string;
  goal_type: string;
  mode: Mode;
  deadline_days: number;
  daily_minutes: number;
  matched_pack: string | null;
  notes: string[];
  source: string;
  missing_fields?: string[];
  clarifying_questions?: string[];
  needs_clarification?: boolean;
}

export interface PlanConcept {
  code: string;
  name: string;
  weight: number;
  minutes: number;
  selected: boolean;
  prereq: string[];
}

export interface Plan {
  course_id: number;
  mode: Mode;
  budget_minutes: number;
  usable_minutes: number;
  planned_minutes: number;
  est_days: number;
  daily_load: number;
  budget_note: string;
  concepts: PlanConcept[];
  gaps: string[];
  reasons: string[];
}

export interface BKTState {
  concept_code?: string;
  probability: number;
  mastery_percent: number;
  confidence: number;
  evidence_count: number;
  tested: boolean;
  provisional: boolean;
  label: string;
  last_attempt_at?: string | null;
  next_review_days?: number;
}

export interface StageItem {
  stage_id: number;
  order: number;
  concept_code: string;
  concept_name: string;
  est_minutes: number;
  status: "done" | "current" | "open";
  total_cards: number;
  done_cards: number;
  accuracy: number | null;
  needs_retest: boolean;
  qa_focus?: boolean;
  mastery_probability?: number | null;
  mastery_confidence?: number | null;
  mastery_evidence?: number;
  mastery_label?: string | null;
}

export interface Stages {
  course_id: number;
  cursor: number;
  stages: StageItem[];
}

export interface NextStageResult {
  stage_id: number | null;
  concept_code: string | null;
  concept_name: string | null;
  reason: string;
  info: number;
  reordered: boolean;
  mastery_probability?: number | null;
  mastery_confidence?: number | null;
  mastery_evidence?: number;
  recent_errors?: number;
}

export interface DimensionEvidence {
  question_id: number;
  stem: string;
  score: number;
  created_at: string;
  attempt_id: number;
}

export interface Dimension {
  score: number | null;
  samples: number;
  tested: boolean;
  provisional?: boolean;
  evidence?: DimensionEvidence[];
}

export interface Mastery {
  course_id: number;
  dimensions: Record<string, Dimension>;
  knowledge?: Record<string, BKTState>;
}

export interface Option {
  id: string;
  text: string;
}

export interface CardPayload {
  text?: string;
  title?: string;
  concept?: string;
  question_code?: string;
  question_id?: number;
  stem?: string;
  options?: Option[];
  dimension?: string;
  concept_code?: string;
  retest_of?: string;
  resource_id?: number;
  start_ms?: number;
  end_ms?: number;
  src?: string;
  citations?: { evidence_id: number | null; page: number | null; bbox: number[] | null; quote: string }[];
  authored_by?: "rules" | "llm" | string;
}

export interface Card {
  id: number;
  stage_id: number;
  order_index: number;
  type: "goal" | "lecture" | "example" | "video" | "question" | "remedy" | "prereq" | "summary";
  payload: CardPayload;
}

export interface Current {
  stage_id: number | null;
  concept: string | null;
  card: Card | null;
  finished: boolean;
  progress: { cursor: number; total: number; waiting_for_materials?: boolean; can_back?: boolean };
}

export interface Remedy {
  title: string;
  text: string;
  target: string;
  cause?: string | null;
  cause_label?: string | null;
  citations?: { evidence_id?: number | null; page?: number | null; bbox?: number[] | null; quote?: string }[];
}

export interface EventResponse {
  correct: boolean | null;
  correct_option_id?: string | null;
  error_cause: string | null;
  error_cause_label?: string | null;
  deduplicated?: boolean;
  remedy: Remedy | null;
  inserted: Card[];
  next_card: Card | null;
  mastery: Record<string, Dimension> | null;
  help: { level: number; title: string; content: string } | null;
  independent: boolean | null;
  descent: { from: string; to: string; title: string } | null;
  prerequisite: { title: string; text: string; target: string; minutes: number } | null;
  ability: {
    theta_before: number;
    theta_after: number;
    difficulty_before: number;
    difficulty_after: number;
    expected: number;
    needs_rework: boolean;
  } | null;
  knowledge?: BKTState | null;
  retest?: { of: string; passed: boolean } | null;
}

export interface StageSummary {
  stage_id: number;
  concept_code: string;
  concept_name: string;
  accuracy: number | null;
  evidence_count: number;
  dimensions: Record<string, Dimension>;
  next_stage_id: number | null;
  mastery_probability?: number | null;
  mastery_confidence?: number | null;
  mastery_evidence?: number;
  mastery_label?: string | null;
}

export interface VideoItem {
  resource_id: number;
  title: string;
  duration_ms: number | null;
  cue_count: number;
  src: string;
  index_status?: "unindexed" | "queued" | "processing" | "ready" | "partial" | "failed";
  index_phase?: string | null;
  index_metrics?: Record<string, string | number>;
  index_warnings?: string[];
  index_error?: string | null;
}

export interface Cue {
  id: number;
  t_start: number;
  t_end: number;
  text: string;
}

export interface Citation {
  kind: "frame" | "cue" | "document";
  t_start: number;
  t_end: number;
  text: string;
  evidence_id?: number | null;
  resource_id?: number | null;
  source_title?: string | null;
  bbox?: number[] | null;
  image_url?: string | null;
  page?: number | null;
  derived?: boolean;
  visual_kind?: string | null;
  structured?: Record<string, unknown> | null;
}

export interface AskVideoResponse {
  mode: "preset" | "model";
  declined: boolean;
  answer: string;
  citations: Citation[];
  trace?: { stage: string; selected?: number; candidates?: number; sufficient?: boolean; error?: string }[];
}

export interface ResourceItem {
  id: number;
  kind: string;
  title: string;
  evidences: number;
  note?: string | null;
  parser?: string | null;
  license?: string | null;
  load_status?: string | null;
  available?: boolean;
  authority?: string | null;
}

export interface UploadResult {
  resource: ResourceItem;
  evidences: number;
  matched: Record<string, number>;
  unmatched: number;
  concepts_created: number;
  incremental?: boolean;
  deduplicated?: boolean;
  warning?: string | null;
}

export interface BuildStep {
  key: string;
  label: string;
  detail: string;
  ms: number;
}

export interface BuildInfo {
  course_id: number;
  status: string;
  steps: BuildStep[];
  first_stage_id: number | null;
  first_stage_ready?: boolean;
  ready: boolean;
  job_status?: string | null;
  job_phase?: string | null;
  job_error?: string | null;
  retryable?: boolean;
}

export interface AgentTaskInfo {
  id: number;
  task_key: string;
  agent_type: string;
  scope: string;
  status: "waiting" | "running" | "done" | "failed";
  priority: number;
  dependencies: string[];
  attempt: number;
  error: string;
  artifact_type: string | null;
  confidence: number | null;
  elapsed_ms: number | null;
}

export interface AgentGraphInfo {
  course_id: number;
  job_id: number | null;
  tasks: AgentTaskInfo[];
}

export interface ReportDay {
  day: string;
  attempts: number;
  correct: number;
  accuracy: number | null;
  minutes: number;
  cards: number;
}

export interface ReportConcept {
  code: string;
  name: string;
  accuracy: number | null;
  samples: number;
  bkt?: BKTState;
}

export interface ReportInfo {
  course_id: number;
  subject: string;
  goal_type: string;
  acceptance: string;
  content_version: number;
  passed: boolean;
  overall: number | null;
  independent_questions: number;
  question_count: number;
  attempt_count: number;
  independent_attempt_count: number;
  review_due: number;
  review_upcoming: number;
  unresolved_gaps: number;
  unresolved_gap_names: string[];
  dimensions: Record<string, Dimension>;
  requirements: { min_score: number; min_evidence: number };
  missing: string[];
  error_causes: { cause: string; count: number }[];
  study_minutes: number;
  study_cards: number;
  attempt_accuracy: number | null;
  independent_accuracy: number | null;
  first_attempt_accuracy: number | null;
  attempted_questions: number;
  question_coverage: number | null;
  mastered_questions: number;
  wrong_questions: number;
  average_attempts_per_question: number | null;
  helped_attempt_count: number;
  active_days: number;
  streak_days: number;
  last_study_day: string | null;
  average_minutes_per_active_day: number | null;
  daily: ReportDay[];
  concepts: ReportConcept[];
}

export interface ReviewQuestion {
  review_id: number;
  question_id: number;
  concept_code: string;
  concept_name: string;
  stem: string;
  options: Option[];
  due_at: string;
  stage_id: number | null;
}

export interface Reviews {
  course_id: number;
  due: ReviewQuestion[];
  upcoming: number;
}

export interface TodayPlanItem {
  stage_id: number;
  concept_code: string;
  concept_name: string;
  card_type: string;
  title: string;
  minutes: number;
}

export interface TodayInfo {
  day: string;
  used_minutes: number;
  daily_minutes: number;
  remaining_minutes: number;
  cards_done: number;
  exhausted: boolean;
  plan?: TodayPlanItem[];
}

export interface EvidenceItem {
  id: number;
  concept_code: string;
  page: number | null;
  bbox: number[] | null;
  text: string;
  resource_id?: number | null;
  t_start?: number | null;
  t_end?: number | null;
  image_url: string | null;
  page_w: number | null;
  page_h: number | null;
  locator?: {
    kind?: string;
    url?: string;
    title?: string;
    quote?: string;
    section?: number;
    heading?: string;
    paragraph?: number;
    table?: number;
    sheet?: string;
    row?: number;
    level?: number;
    tag?: string;
  } & Record<string, unknown>;
  resource_title?: string | null;
  resource_url?: string | null;
}

export interface QaCitation {
  evidence_id: number;
  kind: string;
  page: number | null;
  t_start: number | null;
  text: string;
  image_url: string | null;
}

export interface HealthConfig {
  deepseek_enabled: boolean;
  offline_mode: boolean;
  search_online?: boolean;
}

export interface QaResponse {
  question: string;
  answer: string;
  declined: boolean;
  mode: string;
  citations: QaCitation[];
  concept_code: string | null;
  card_id?: number | null;
  help_level?: number;
  explain?: boolean;
}

export interface MessageItem {
  id: number;
  role: string;
  content: string;
  meta: Record<string, unknown>;
  created_at: string;
}

export interface PackInfo {
  id: string;
  subject: string;
  goal_type: string;
  concepts: number;
}

export interface ShareStage {
  stage_id: number;
  concept_name: string;
  status: string;
  done_cards: number;
  total_cards: number;
  accuracy: number | null;
}

export interface ShareDoc {
  token: string;
  course_id: number;
  subject: string;
  goal_type: string;
  mode: string;
  budget_note: string;
  stages: ShareStage[];
  mastery: Record<string, Dimension>;
  evidences: { page: number | null; text: string }[];
}

export interface DiffItem {
  concept_name: string;
  field: string;
  values: string[];
  sources: string[];
}

export interface TraceItem {
  id: number;
  agent: string;
  phase: string;
  message: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export type FeedbackType = "issue" | "suggest" | "other";

export interface FeedbackItem {
  id: number;
  type: FeedbackType;
  rating: number;
  content: string;
  images: string[];
  page: string;
  contact: string;
  status: "pending" | "resolved";
  created_at: string;
}

export interface FeedbackList {
  items: FeedbackItem[];
  total: number;
}
