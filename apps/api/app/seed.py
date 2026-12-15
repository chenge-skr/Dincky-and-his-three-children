"""灌入预置课包，生成一门可直接演示的课程。"""

import argparse

from .core.db import Base, SessionLocal, engine
from .models import entities  # noqa: F401
from .services.catalog import create_course_from_pack
from .services.policy import ensure_policies


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="steady", choices=["fast", "steady", "deep"])
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--minutes", type=int, default=30)
    args = parser.parse_args()

    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        ensure_policies(db)
        course = create_course_from_pack(
            db, "probability-v1", args.mode, args.days, args.minutes
        )
        print(f"created course id={course.id} mode={course.mode} subject={course.subject}")


if __name__ == "__main__":
    main()

