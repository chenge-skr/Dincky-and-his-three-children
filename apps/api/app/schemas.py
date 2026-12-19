"""请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class CourseCreate(BaseModel):
    pack_id: str = Field(default="", max_length=64)
    subject: str = Field(default="概率论", max_length=64)
    goal_type: str = Field(default="期末备考", max_length=32)
    mode: str = Field(default="steady", pattern="^(fast|steady|deep)$")
    learning_mode: str = Field(default="source", pattern="^(source|assist)$")
    deadline_days: int = Field(default=7, ge=1, le=60)
    daily_minutes: int = Field(default=30, ge=5, le=240)
    async_build: bool = False
    force_custom: bool = False
    await_materials: bool = False


class CourseOut(BaseModel):
    id: int
    subject: str
    goal_type: str
    mode: str
    learning_mode: str = "source"
    deadline_days: int
    daily_minutes: int
    pack_id: str
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


class LearningModeIn(BaseModel):
    learning_mode: str = Field(pattern="^(source|assist)$")


class ProvenanceOut(BaseModel):
    course_id: int
    learning_mode: str
    content: dict[str, int]
    questions: dict[str, int]
    evidence_count: int
    resource_count: int


class DeleteCourseOut(BaseModel):
    deleted: bool = True
    course_id: int
    files_deleted: bool = True
    message: str = "主题及关联数据已删除"


class GoalOut(BaseModel):
    course_id: int
    goal_type: str
    acceptance: str
    note: str = ""
    dimensions: list[str] = []


class IntakeIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    history: list[str] = Field(default_factory=list, max_length=20)
    clarify: bool = True


class IntakeOut(BaseModel):
    subject: str
    goal_type: str
    mode: str
    deadline_days: int
    daily_minutes: int
    matched_pack: str | None = None
    notes: list[str] = []
    source: str = "rules"
    missing_fields: list[str] = []
    clarifying_questions: list[str] = []
    needs_clarification: bool = False


class ConceptPlan(BaseModel):
    code: str
    name: str
    weight: float
    minutes: int
    selected: bool
    prereq: list[str] = []


class PlanOut(BaseModel):
    course_id: int
    mode: str
    budget_minutes: int
    usable_minutes: int
    planned_minutes: int
    est_days: int
    daily_load: int
    budget_note: str
    concepts: list[ConceptPlan]
    gaps: list[str]
    reasons: list[str]


class CardOut(BaseModel):
    id: int
    stage_id: int
    order_index: int
    type: str
    payload: dict


class CurrentOut(BaseModel):
    stage_id: int | None
    concept: str | None
    card: CardOut | None
    finished: bool
    progress: dict


class EventIn(BaseModel):
    type: str = Field(pattern="^(answer|help|resume|skip)$")
    question_id: int | None = None
    selected: str | None = None
    help_level: int = Field(default=0, ge=0, le=3)
    playback_ms: int | None = None
    event_id: str | None = Field(default=None, max_length=64)
    review: bool = False


class EventOut(BaseModel):
    correct: bool | None = None
    correct_option_id: str | None = None
    error_cause: str | None = None
    error_cause_label: str | None = None
    remedy: dict | None = None
    inserted: list[CardOut] = []
    next_card: CardOut | None = None
    mastery: dict | None = None
    help: dict | None = None
    independent: bool | None = None
    descent: dict | None = None
    today: dict | None = None
    ability: dict | None = None
    knowledge: dict | None = None
    retest: dict | None = None
    prerequisite: dict | None = None
    deduplicated: bool = False


class StageItem(BaseModel):
    stage_id: int
    order: int
    concept_code: str
    concept_name: str
    est_minutes: int
    status: str  # done / current / open
    total_cards: int
    done_cards: int
    accuracy: float | None = None
    needs_retest: bool = False
    qa_focus: bool = False
    mastery_probability: float | None = None
    mastery_confidence: float | None = None
    mastery_evidence: int = 0
    mastery_label: str | None = None


class StagesOut(BaseModel):
    course_id: int
    cursor: int
    stages: list[StageItem]


class StageSummaryOut(BaseModel):
    stage_id: int
    concept_code: str
    concept_name: str
    accuracy: float | None = None
    evidence_count: int
    dimensions: dict
    next_stage_id: int | None = None
    mastery_probability: float | None = None
    mastery_confidence: float | None = None
    mastery_evidence: int = 0
    mastery_label: str | None = None


class NextStageOut(BaseModel):
    stage_id: int | None = None
    concept_code: str | None = None
    concept_name: str | None = None
    reason: str
    info: float = 0.0
    reordered: bool = False
    mastery_probability: float | None = None
    mastery_confidence: float | None = None
    mastery_evidence: int = 0
    recent_errors: int = 0


class CueOut(BaseModel):
    id: int
    t_start: int
    t_end: int
    text: str


class VideoOut(BaseModel):
    resource_id: int
    title: str
    duration_ms: int | None = None
    cue_count: int
    src: str = ""
    index_status: str = "unindexed"
    index_phase: str | None = None
    index_metrics: dict = Field(default_factory=dict)
    index_warnings: list[str] = Field(default_factory=list)
    index_error: str | None = None


class VideosOut(BaseModel):
    course_id: int
    videos: list[VideoOut]


class CuesOut(BaseModel):
    resource_id: int
    duration_ms: int | None = None
    cues: list[CueOut]


class AskVideoIn(BaseModel):
    resource_id: int
    t_ms: int = Field(ge=0)
    question: str = Field(min_length=1, max_length=200)
    bbox: list[float] | None = None
    explain: bool = False


class Citation(BaseModel):
    kind: str  # frame / cue
    t_start: int
    t_end: int
    text: str
    evidence_id: int | None = None
    resource_id: int | None = None
    source_title: str | None = None
    bbox: list[float] | None = None
    image_url: str | None = None
    page: int | None = None
    visual_kind: str | None = None
    structured: dict | None = None
    derived: bool = False


class AskVideoOut(BaseModel):
    mode: str  # preset / model
    declined: bool
    answer: str
    citations: list[Citation]
    trace: list[dict] = Field(default_factory=list)


class ResourceOut(BaseModel):
    id: int
    kind: str
    title: str
    evidences: int = 0
    note: str | None = None
    parser: str | None = None
    license: str | None = None
    load_status: str | None = None
    available: bool = True
    authority: str | None = None


class ResourcesOut(BaseModel):
    course_id: int
    resources: list[ResourceOut]


class TextMaterialIn(BaseModel):
    title: str = Field(default="文字资料", max_length=80)
    text: str = Field(min_length=1, max_length=200_000)


class UploadOut(BaseModel):
    resource: ResourceOut
    evidences: int
    matched: dict[str, int]
    unmatched: int
    concepts_created: int = 0
    incremental: bool = False
    deduplicated: bool = False
    warning: str | None = None


class ConceptOut(BaseModel):
    code: str
    name: str
    weight: float
    minutes: int
    evidence_count: int = 0


class ConceptsOut(BaseModel):
    course_id: int
    concepts: list[ConceptOut]


class TraceEvent(BaseModel):
    id: int
    agent: str
    phase: str
    message: str
    payload: dict
    created_at: datetime

    model_config = {"from_attributes": True}


class TracesOut(BaseModel):
    course_id: int
    events: list[TraceEvent]


class DiffOut(BaseModel):
    concept_name: str
    field: str
    values: list = []
    sources: list = []


class DiffsOut(BaseModel):
    course_id: int
    diffs: list[DiffOut]


class SearchBuildOut(BaseModel):
    status: str
    concepts: int
    sources: int
    diffs: int


class BuildStep(BaseModel):
    key: str
    label: str
    detail: str
    ms: int


class BuildOut(BaseModel):
    course_id: int
    status: str
    steps: list[BuildStep]
    first_stage_id: int | None = None
    first_stage_ready: bool = False
    ready: bool
    job_status: str | None = None
    job_phase: str | None = None
    job_error: str | None = None
    retryable: bool = False


class AgentTaskOut(BaseModel):
    id: int
    task_key: str
    agent_type: str
    scope: str
    status: str
    priority: int
    dependencies: list[str]
    attempt: int
    error: str = ""
    artifact_type: str | None = None
    confidence: float | None = None
    elapsed_ms: int | None = None


class AgentGraphOut(BaseModel):
    course_id: int
    job_id: int | None = None
    tasks: list[AgentTaskOut]


class ReportDayOut(BaseModel):
    day: str
    attempts: int = 0
    correct: int = 0
    accuracy: float | None = None
    minutes: int = 0
    cards: int = 0


class ReportConceptOut(BaseModel):
    code: str
    name: str
    accuracy: float | None = None
    samples: int = 0
    bkt: dict = Field(default_factory=dict)


class ReportOut(BaseModel):
    course_id: int
    subject: str
    goal_type: str
    acceptance: str
    content_version: int
    passed: bool
    overall: float | None
    independent_questions: int
    question_count: int
    attempt_count: int
    independent_attempt_count: int
    review_due: int
    review_upcoming: int
    unresolved_gaps: int
    unresolved_gap_names: list[str]
    dimensions: dict[str, dict]
    requirements: dict
    missing: list[str]
    error_causes: list[dict]
    study_minutes: int
    study_cards: int
    attempt_accuracy: float | None = None
    independent_accuracy: float | None = None
    first_attempt_accuracy: float | None = None
    attempted_questions: int = 0
    question_coverage: float | None = None
    mastered_questions: int = 0
    wrong_questions: int = 0
    average_attempts_per_question: float | None = None
    helped_attempt_count: int = 0
    active_days: int = 0
    streak_days: int = 0
    last_study_day: str | None = None
    average_minutes_per_active_day: float | None = None
    daily: list[ReportDayOut] = []
    concepts: list[ReportConceptOut] = []


class ReviewQuestionOut(BaseModel):
    review_id: int
    question_id: int
    concept_code: str
    concept_name: str
    stem: str
    options: list[dict]
    due_at: datetime
    stage_id: int | None = None


class ReviewsOut(BaseModel):
    course_id: int
    due: list[ReviewQuestionOut]
    upcoming: int


class PlanItem(BaseModel):
    stage_id: int
    concept_code: str
    concept_name: str
    card_type: str
    title: str
    minutes: int


class TodayOut(BaseModel):
    day: str
    used_minutes: int
    daily_minutes: int
    remaining_minutes: int
    cards_done: int
    exhausted: bool
    plan: list[PlanItem] = []


class EvidenceOut(BaseModel):
    id: int
    concept_code: str
    page: int | None = None
    bbox: list[float] | None = None
    text: str
    image_url: str | None = None
    page_w: float | None = None
    page_h: float | None = None
    locator: dict = {}
    resource_title: str | None = None
    resource_url: str | None = None
    resource_id: int | None = None
    t_start: int | None = None
    t_end: int | None = None


class EvidencesOut(BaseModel):
    course_id: int
    evidences: list[EvidenceOut]


class QuestionIn(BaseModel):
    question: str = Field(min_length=1, max_length=300)
    card_id: int | None = Field(default=None, gt=0)
    help_level: int | None = Field(default=None, ge=1, le=3)
    explain: bool = False


class QaCitation(BaseModel):
    evidence_id: int
    kind: str
    page: int | None = None
    t_start: int | None = None
    text: str
    image_url: str | None = None
    locator: dict = {}
    source_url: str | None = None
    source_title: str | None = None


class QaOut(BaseModel):
    question: str
    answer: str
    declined: bool
    mode: str
    citations: list[QaCitation]
    concept_code: str | None = None
    card_id: int | None = None
    help_level: int = 0
    explain: bool = False


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    meta: dict
    created_at: datetime

    model_config = {"from_attributes": True}


class MessagesOut(BaseModel):
    course_id: int
    messages: list[MessageOut]


class PackOut(BaseModel):
    id: str
    subject: str
    goal_type: str
    concepts: int


class PacksOut(BaseModel):
    packs: list[PackOut]


class ShareStage(BaseModel):
    stage_id: int
    concept_name: str
    status: str
    done_cards: int
    total_cards: int
    accuracy: float | None = None


class ShareEvidence(BaseModel):
    page: int | None = None
    text: str


class ShareOut(BaseModel):
    token: str
    course_id: int
    subject: str
    goal_type: str
    mode: str
    budget_note: str
    stages: list[ShareStage]
    mastery: dict
    evidences: list[ShareEvidence]


class ShareCreateOut(BaseModel):
    token: str
    path: str


class HandoffCreateOut(BaseModel):
    token: str
    path: str
    stage_id: int | None = None


class HandoffStateOut(BaseModel):
    course_id: int
    stage_id: int | None = None
    cursor: int


class MasteryOut(BaseModel):
    course_id: int
    dimensions: dict[str, dict]
    updated_at: datetime | None = None
    knowledge: dict[str, dict] = Field(default_factory=dict)


class FeedbackIn(BaseModel):
    client_id: str = Field(default="", max_length=64)
    type: str = Field(default="issue", pattern="^(issue|suggest|other)$")
    rating: int = Field(default=0, ge=0, le=5)
    content: str = Field(default="", max_length=4000)
    images: list[str] = Field(default_factory=list)
    page: str = Field(default="", max_length=256)
    contact: str = Field(default="", max_length=128)


class FeedbackOut(BaseModel):
    id: int
    type: str
    rating: int
    content: str
    images: list[str]
    page: str = ""
    contact: str = ""
    status: str
    created_at: datetime | None = None


class FeedbackListOut(BaseModel):
    items: list[FeedbackOut]
    total: int
