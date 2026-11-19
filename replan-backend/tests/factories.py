"""B 테스트 공용 시드·인증 헬퍼."""
from datetime import date, datetime

from app.core.security import create_access_token
from app.engine import service
from app.llm.mock_sqld import sqld_mock
from app.models import (
    Book,
    Chapter,
    GoalAvailability,
    ScheduleException,
    StudyGoal,
    StudyTask,
    User,
)
from app.models.enums import Difficulty, RoundMode, StudyType, Weekday


def auth(user_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def seed_sqld_goal(
    db, *, email="p@test.com", chapters=True, weekday_minutes=90, weekend_minutes=240,
    start=date(2026, 10, 29), exam=date(2026, 12, 12),
):
    """SQLD 목차(대단원+하위 단원) 전체, 10/29~12/12, 11/5는 예외 0분."""
    user = User(email=email, password_hash="x", terms_agreed_at=datetime.now())
    goal = StudyGoal(user=user, exam_name="SQLD", exam_date=exam, start_date=start)
    goal.book = Book(title="SQLD", last_page=300)
    goal.availability = [
        GoalAvailability(
            weekday=d,
            available_minutes=weekend_minutes if d in (Weekday.SAT, Weekday.SUN) else weekday_minutes,
        )
        for d in Weekday
    ]
    goal.exceptions = [ScheduleException(date=date(2026, 11, 5), available_minutes=0)]
    db.add(goal)
    db.flush()
    if chapters:
        temp_to_real: dict[int, Chapter] = {}
        for c in sqld_mock().chapters:
            row = Chapter(
                book_id=goal.book.id, parent=temp_to_real.get(c.parent_id), order=c.order,
                title=c.title, start_page=c.start_page, end_page=c.end_page,
                study_type=c.study_type, difficulty=c.difficulty,
                estimated_minutes=c.estimated_minutes,
            )
            db.add(row)
            temp_to_real[c.id] = row
    db.commit()
    return goal


# ---------- 기획서 예시용 작은 계획 ----------
# 10/29~11/02 시험 (7일 미만 → 최종 점검 없음), 학습일 10/29~11/01 매일 120분, 1회독 FULL.
# 단원: SQL 기본 > SELECT문 91~115 (120분), JOIN 116~140 (120분), 함수와 GROUP BY 141~160 (240분)
# 필요 480분 = 가능 480분 → 날짜마다 꽉 채움:
#   10/29 SELECT 91~115 · 10/30 JOIN 116~140 · 10/31 GROUP BY 141~150 · 11/01 GROUP BY 151~160

SPEC_START = date(2026, 10, 29)
SPEC_EXAM = date(2026, 11, 2)


def seed_spec_goal(db, *, email="s@test.com", exceptions: dict[date, int] | None = None):
    user = User(email=email, password_hash="x", terms_agreed_at=datetime.now())
    goal = StudyGoal(
        user=user, exam_name="SQLD", exam_date=SPEC_EXAM, start_date=SPEC_START,
        target_rounds=1, round_mode=RoundMode.FULL,
    )
    goal.book = Book(title="SQLD", last_page=300)
    goal.availability = [GoalAvailability(weekday=d, available_minutes=120) for d in Weekday]
    goal.exceptions = [
        ScheduleException(date=d, available_minutes=m) for d, m in (exceptions or {}).items()
    ]
    db.add(goal)
    db.flush()
    parent = Chapter(
        book_id=goal.book.id, order=1, title="SQL 기본", start_page=91, end_page=160,
        study_type=StudyType.MIXED, difficulty=Difficulty.NORMAL, estimated_minutes=480,
    )
    db.add(parent)
    for i, (title, s, e, m) in enumerate(
        [("SELECT문", 91, 115, 120), ("JOIN", 116, 140, 120), ("함수와 GROUP BY", 141, 160, 240)],
        start=1,
    ):
        db.add(Chapter(
            book_id=goal.book.id, parent=parent, order=i, title=title, start_page=s, end_page=e,
            study_type=StudyType.MIXED, difficulty=Difficulty.NORMAL, estimated_minutes=m,
        ))
    db.commit()
    return goal


def create_spec_plan(db, goal, today=SPEC_START):
    service.create_plan(db, goal.id, today=today)
    db.commit()
    return {(t.date, t.start_page): t for t in db.query(StudyTask).all()}
