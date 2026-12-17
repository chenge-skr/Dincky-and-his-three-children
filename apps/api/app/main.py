"""FastAPI 入口。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .core.db import Base, SessionLocal, engine
from .core.migrations import run_migrations
from .models import entities  # noqa: F401  建表前先注册模型
from .routers import (
    calibration,
    catalog,
    courses,
    debates,
    derivations,
    events,
    health,
    intake,
    qa,
    sharing,
    uploads,
    videos,
)
from .services.policy import ensure_policies
from .services.cards import refresh_custom_estimates
from .services.catalog import ensure_all_course_contexts
from .services import jobs, video_jobs


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    run_migrations(engine)
    with SessionLocal() as db:
        ensure_policies(db)
        ensure_all_course_contexts(db)
        refresh_custom_estimates(db)
    jobs.recover_interrupted()
    video_jobs.recover()
    yield


app = FastAPI(title="AI 学习生产力 API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(health.router)
app.include_router(courses.router, prefix="/courses", tags=["courses"])
app.include_router(events.router, tags=["events"])
app.include_router(videos.router, tags=["videos"])
app.include_router(uploads.router, tags=["resources"])
app.include_router(debates.router, tags=["debates"])
app.include_router(derivations.router, tags=["derivations"])
app.include_router(calibration.router, tags=["calibration"])
app.include_router(qa.router, tags=["qa"])
app.include_router(catalog.router, tags=["packs"])
app.include_router(sharing.router, tags=["sharing"])
app.include_router(intake.router, tags=["intake"])
