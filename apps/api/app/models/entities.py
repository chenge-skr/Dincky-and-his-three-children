"""数据模型。主线：Course → Concept/Edge → Resource → Evidence → Stage → Card → Attempt → Ledger → Snapshot。"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Policy(Base):
    """三模式策略参数：改配置不改代码。"""

    __tablename__ = "policies"

    mode: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(32))
    config: Mapped[dict] = mapped_column(JSON)


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    subject: Mapped[str] = mapped_column(String(64))
    goal_type: Mapped[str] = mapped_column(String(32))
    mode: Mapped[str] = mapped_column(String(16), default="steady")
    learning_mode: Mapped[str] = mapped_column(String(16), default="source")
    deadline_days: Mapped[int] = mapped_column(Integer, default=7)
    daily_minutes: Mapped[int] = mapped_column(Integer, default=30)
    pack_id: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="ready")
    content_version: Mapped[int] = mapped_column(Integer, default=1)
    content_frozen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    build_steps: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class StudyState(Base):
    __tablename__ = "study_states"

    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), primary_key=True)
    cursor: Mapped[int] = mapped_column(Integer, default=0)  # 下一张卡的全局序号
    playback_ms: Mapped[int] = mapped_column(Integer, default=0)
    pending_help_level: Mapped[int] = mapped_column(Integer, default=0)  # 本题已用过的最高帮助级别
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class StudyDay(Base):
    """按天记录学习量：每日预算与断点依赖它。"""

    __tablename__ = "study_days"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    day: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD（本地日期）
    minutes_used: Mapped[int] = mapped_column(Integer, default=0)
    cards_done: Mapped[int] = mapped_column(Integer, default=0)


class Concept(Base):
    __tablename__ = "concepts"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(64))
    weight: Mapped[float] = mapped_column(Float, default=0.3)
    minutes: Mapped[int] = mapped_column(Integer, default=10)
    keywords: Mapped[list] = mapped_column(JSON, default=list)


class ConceptEdge(Base):
    __tablename__ = "concept_edges"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    src: Mapped[str] = mapped_column(String(32))  # 前置 code
    dst: Mapped[str] = mapped_column(String(32))


class Resource(Base):
    __tablename__ = "resources"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # pdf / web / video
    title: Mapped[str] = mapped_column(String(128))
    url: Mapped[str] = mapped_column(String(512), default="")
    license: Mapped[str] = mapped_column(String(64), default="preset")
    verified_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    load_status: Mapped[str] = mapped_column(String(16), default="ok")
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class SubtitleCue(Base):
    """视频字幕：句级时间戳，暂停提问时取暂停前 40 秒。"""

    __tablename__ = "subtitle_cues"

    id: Mapped[int] = mapped_column(primary_key=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"), index=True)
    t_start: Mapped[int] = mapped_column(Integer)  # ms
    t_end: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)


class Evidence(Base):
    __tablename__ = "evidences"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"))
    concept_code: Mapped[str] = mapped_column(String(32), default="")
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [x0,y0,x1,y1]
    t_start: Mapped[int | None] = mapped_column(Integer, nullable=True)  # ms
    t_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text)
    norm_text: Mapped[str] = mapped_column(Text, default="")
    version_hash: Mapped[str] = mapped_column(String(32), default="v1")
    locator: Mapped[dict] = mapped_column(JSON, default=dict)  # 网页：URL+句子锚点；页：page+bbox


class Stage(Base):
    __tablename__ = "stages"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    concept_id: Mapped[int] = mapped_column(ForeignKey("concepts.id"))
    order_index: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="ready")
    est_minutes: Mapped[int] = mapped_column(Integer, default=10)


class Card(Base):
    __tablename__ = "cards"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    stage_id: Mapped[int] = mapped_column(ForeignKey("stages.id"))
    order_index: Mapped[int] = mapped_column(Integer, index=True)
    type: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict] = mapped_column(JSON)


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    code: Mapped[str] = mapped_column(String(32))
    concept_code: Mapped[str] = mapped_column(String(32))
    stem: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON)
    answer_key: Mapped[str] = mapped_column(String(8))
    dimension: Mapped[str] = mapped_column(String(32))
    difficulty_prior: Mapped[float] = mapped_column(Float, default=2.0)
    hints: Mapped[dict] = mapped_column(JSON, default=dict)  # 1 提示 / 2 分步 / 3 完整讲解
    # 旧库遗留列（NOT NULL）：当前生成链路不再写入内容，保留字段并给默认值以兼容旧库与推导题库数据
    derivation: Mapped[dict | None] = mapped_column(JSON, default=dict, nullable=True)
    citations: Mapped[list] = mapped_column(JSON, default=list)  # 引用定位器（evidence_id/page/bbox/quote）
    repair_log: Mapped[list] = mapped_column(JSON, default=list)  # 反事实修复与冲突辩论记录
    review_status: Mapped[str] = mapped_column(String(16), default="approved")
    version: Mapped[int] = mapped_column(Integer, default=1)


class Attempt(Base):
    __tablename__ = "attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    selected: Mapped[str] = mapped_column(String(8))
    correct: Mapped[bool] = mapped_column(Boolean)
    error_cause: Mapped[str | None] = mapped_column(String(48), nullable=True)
    help_level: Mapped[int] = mapped_column(Integer, default=0)
    independent: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LedgerEntry(Base):
    """证据账本：只有独立作答才进雷达。"""

    __tablename__ = "ledger"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    concept_code: Mapped[str] = mapped_column(String(32))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    attempt_id: Mapped[int] = mapped_column(ForeignKey("attempts.id"))
    dimension: Mapped[str] = mapped_column(String(32))
    score: Mapped[float] = mapped_column(Float)
    independent: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MasterySnapshot(Base):
    __tablename__ = "mastery_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GapEvent(Base):
    __tablename__ = "gap_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    concept_code: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DebateSession(Base):
    """质检辩论：两方各带证据，规则裁判先判，swap 双向核对。"""

    __tablename__ = "debate_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(String(128))
    rounds: Mapped[list] = mapped_column(JSON, default=list)
    verdict: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Ability(Base):
    """学生在该课程上的能力估计 θ（Elo）。"""

    __tablename__ = "abilities"

    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), primary_key=True)
    theta: Mapped[float] = mapped_column(Float, default=50.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ItemParam(Base):
    """题目参数：难度 b、区分度 a、先验、作答统计、是否待回炉。"""

    __tablename__ = "item_params"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"), index=True)
    a: Mapped[float] = mapped_column(Float, default=1.0)
    b: Mapped[float] = mapped_column(Float, default=50.0)
    prior_b: Mapped[float] = mapped_column(Float, default=50.0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    correct_count: Mapped[int] = mapped_column(Integer, default=0)
    needs_rework: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ShareLink(Base):
    """只读分享链接。"""

    __tablename__ = "share_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class HandoffLink(Base):
    """跨设备接力码。"""

    __tablename__ = "handoff_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BuildJob(Base):
    """一次编课任务（资料驱动或课包驱动）。"""

    __tablename__ = "build_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="waiting")  # waiting/running/done/failed
    phase: Mapped[str] = mapped_column(String(24), default="scope")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BuildEvent(Base):
    """多智能体轨迹：每个 agent 在哪个阶段做了什么。"""

    __tablename__ = "build_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("build_jobs.id"), index=True)
    agent: Mapped[str] = mapped_column(String(24))
    phase: Mapped[str] = mapped_column(String(24))
    level: Mapped[str] = mapped_column(String(12), default="info")
    message: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AgentTask(Base):
    """可恢复的 Agent 任务节点；依赖关系组成一次构建的 DAG。"""

    __tablename__ = "agent_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("build_jobs.id"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    task_key: Mapped[str] = mapped_column(String(96), index=True)
    agent_type: Mapped[str] = mapped_column(String(48), index=True)
    scope: Mapped[str] = mapped_column(String(128), default="course")
    status: Mapped[str] = mapped_column(String(16), default="waiting", index=True)
    priority: Mapped[int] = mapped_column(Integer, default=50)
    dependencies: Mapped[list] = mapped_column(JSON, default=list)
    input_fingerprint: Mapped[str] = mapped_column(String(64), default="", index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AgentArtifact(Base):
    """Agent 之间共享的版本化黑板产物，不直接覆盖正式课程数据。"""

    __tablename__ = "agent_artifacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("build_jobs.id"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("agent_tasks.id"), index=True)
    artifact_key: Mapped[str] = mapped_column(String(128), index=True)
    artifact_type: Mapped[str] = mapped_column(String(48), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    input_artifacts: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SourceDiff(Base):
    """多份大纲对账后的差异（覆盖不同、命名不同等）。"""

    __tablename__ = "source_diffs"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    concept_name: Mapped[str] = mapped_column(String(80))
    field: Mapped[str] = mapped_column(String(24))
    values: Mapped[list] = mapped_column(JSON, default=list)
    sources: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CourseGoal(Base):
    """课程目标与验收口径：目标一旦确定，能力维度和过关标准保持稳定。"""

    __tablename__ = "course_goals"

    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), primary_key=True)
    goal_type: Mapped[str] = mapped_column(String(32), default="期末备考")
    acceptance: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    dimensions: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Conversation(Base):
    """每门课一条长期对话；消息本身按 course_id 归属。"""

    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    title: Mapped[str] = mapped_column(String(120), default="课程对话")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Review(Base):
    """复习队列（知识点/题目到期提醒）；不依赖模型自信。"""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    concept_code: Mapped[str] = mapped_column(String(32))
    question_id: Mapped[int | None] = mapped_column(ForeignKey("questions.id"), nullable=True)
    due_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EventReceipt(Base):
    """客户端事件唯一标识：重复提交不重复写 Attempt/Ledger。"""

    __tablename__ = "event_receipts"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24), default="event")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SearchJob(Base):
    """逐知识点检索任务：讲解/例题/练习/视频分别记录状态与来源。"""

    __tablename__ = "search_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    concept_code: Mapped[str] = mapped_column(String(32), default="")
    task: Mapped[str] = mapped_column(String(24), default="concept")
    query: Mapped[str] = mapped_column(Text, default="")
    provider: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(24), default="queued")
    results: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Feedback(Base):
    """用户意见反馈：问题反馈/功能建议/其他，含星级与截图（base64 内嵌）。"""

    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[str] = mapped_column(String(64), index=True)  # 浏览器匿名标识
    type: Mapped[str] = mapped_column(String(24), default="issue")  # issue/suggest/other
    rating: Mapped[int] = mapped_column(Integer, default=0)  # 0=未评分，1-5
    content: Mapped[str] = mapped_column(Text, default="")
    images: Mapped[list] = mapped_column(JSON, default=list)  # data URL 列表
    page: Mapped[str] = mapped_column(String(256), default="")  # 提交时所在页面
    contact: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(24), default="pending")  # pending/resolved
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
