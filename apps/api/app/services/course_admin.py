# -*- coding: utf-8 -*-
"""主题删除：清理课程关联数据、构建任务、上传文件与运行期缓存。"""
from __future__ import annotations

import shutil

from sqlalchemy.orm import Session

from ..core.config import DATA_DIR
from ..models.entities import (
    Ability,
    AgentArtifact,
    AgentTask,
    Attempt,
    BuildEvent,
    BuildJob,
    Card,
    Concept,
    ConceptEdge,
    Conversation,
    Course,
    CourseGoal,
    DebateSession,
    EventReceipt,
    Evidence,
    GapEvent,
    HandoffLink,
    ItemParam,
    LedgerEntry,
    MasterySnapshot,
    Message,
    Question,
    Resource,
    Review,
    SearchJob,
    ShareLink,
    SourceDiff,
    Stage,
    StudyDay,
    StudyState,
    SubtitleCue,
)
from . import search as search_service, terms as terms_service

UPLOAD_DIR = DATA_DIR / "uploads"


def delete_course(db: Session, course_id: int) -> bool:
    """删除主题及其全部后台数据；返回上传/页图目录是否清理成功。"""
    job_ids = [
        row[0]
        for row in db.query(BuildJob.id).filter_by(course_id=course_id).all()
    ]
    resource_ids = [
        row[0]
        for row in db.query(Resource.id).filter_by(course_id=course_id).all()
    ]

    def remove(model, *criteria) -> None:
        db.query(model).filter(*criteria).delete(synchronize_session=False)

    if job_ids:
        remove(AgentArtifact, AgentArtifact.job_id.in_(job_ids))
        remove(AgentTask, AgentTask.job_id.in_(job_ids))
        remove(BuildEvent, BuildEvent.job_id.in_(job_ids))
    if resource_ids:
        remove(SubtitleCue, SubtitleCue.resource_id.in_(resource_ids))

    remove(EventReceipt, EventReceipt.course_id == course_id)
    remove(Review, Review.course_id == course_id)
    remove(SearchJob, SearchJob.course_id == course_id)
    remove(CourseGoal, CourseGoal.course_id == course_id)
    remove(Conversation, Conversation.course_id == course_id)
    remove(BuildJob, BuildJob.course_id == course_id)
    remove(ShareLink, ShareLink.course_id == course_id)
    remove(HandoffLink, HandoffLink.course_id == course_id)
    remove(DebateSession, DebateSession.course_id == course_id)
    remove(ItemParam, ItemParam.course_id == course_id)
    remove(LedgerEntry, LedgerEntry.course_id == course_id)
    remove(Attempt, Attempt.course_id == course_id)
    remove(MasterySnapshot, MasterySnapshot.course_id == course_id)
    remove(GapEvent, GapEvent.course_id == course_id)
    remove(Message, Message.course_id == course_id)
    remove(SourceDiff, SourceDiff.course_id == course_id)
    remove(StudyDay, StudyDay.course_id == course_id)
    remove(StudyState, StudyState.course_id == course_id)
    remove(Ability, Ability.course_id == course_id)
    remove(Evidence, Evidence.course_id == course_id)
    remove(Question, Question.course_id == course_id)
    remove(Card, Card.course_id == course_id)
    remove(Stage, Stage.course_id == course_id)
    remove(ConceptEdge, ConceptEdge.course_id == course_id)
    remove(Concept, Concept.course_id == course_id)
    remove(Resource, Resource.course_id == course_id)
    remove(Course, Course.id == course_id)
    db.commit()

    files_deleted = True
    base = UPLOAD_DIR.resolve()
    target = (UPLOAD_DIR / str(int(course_id))).resolve()
    if target.parent == base and target.exists():
        try:
            shutil.rmtree(target)
        except OSError:
            files_deleted = False
    # 搜索提供方缓存是进程级 LRU；删除主题时一并清掉，避免残留旧主题检索结果。
    search_service.clear_cache()
    terms_service.clear_course_cache(course_id)
    return files_deleted
