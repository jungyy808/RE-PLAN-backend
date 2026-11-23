"""03 내 첫 학습 목표 · 04 학습 목표 등록 · 07 회독 전략 · 20 내 목표 (A)."""
from fastapi import APIRouter, status
from sqlalchemy import func, select

from app import engine
from app.api.deps import DB, CurrentUser, get_owned_goal, has_plan
from app.core import time as clock
from app.core.errors import AppError, ErrorCode
from app.models import Book, Chapter, StudyGoal
from app.models.enums import ChangeReason, RoundMode, Weekday
from app.schemas.common import ErrorResponse
from app.schemas.goal import (
    GoalCreate,
    GoalCreated,
    GoalDetail,
    GoalRead,
    GoalUpdate,
    GoalUpdated,
)

router = APIRouter(prefix="/goals", tags=["goals"])

_ERRORS = {401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}}


def weekly_of(goal: StudyGoal) -> dict[Weekday, int] | None:
    if not goal.availability:
        return None
    rows = {a.weekday: a.available_minutes for a in goal.availability}
    return {d: rows.get(d, 0) for d in Weekday}


@router.get("", responses=_ERRORS)
def list_goals(db: DB, user: CurrentUser) -> list[GoalRead]:
    """03. 시연에서는 0개 또는 1개."""
    goals = db.scalars(select(StudyGoal).where(StudyGoal.user_id == user.id).order_by(StudyGoal.id))
    return [GoalRead.model_validate(g) for g in goals]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={**_ERRORS, 422: {"model": ErrorResponse,
                                "description": "VALIDATION_ERROR / INVALID_DATE_RANGE"}},
)
def create_goal(body: GoalCreate, db: DB, user: CurrentUser) -> GoalCreated:
    """04. 목표와 교재를 함께 만든다. 회독 수·방식은 기본값(3회독·전략적)으로 두고 07에서 바꾼다."""
    if body.exam_date <= body.start_date:
        raise AppError(
            ErrorCode.INVALID_DATE_RANGE,
            fields={"exam_date": "시험 날짜는 학습 시작일 이후여야 합니다."},
        )
    goal = StudyGoal(
        user_id=user.id, exam_name=body.exam_name, exam_date=body.exam_date,
        start_date=body.start_date, target_rounds=3, round_mode=RoundMode.STRATEGIC,
    )
    goal.book = Book(title=body.book_title, last_page=body.book_last_page)
    db.add(goal)
    db.commit()
    return GoalCreated(goal_id=goal.id, book_id=goal.book.id)


@router.get("/{goal_id}", responses=_ERRORS)
def get_goal(goal_id: int, db: DB, user: CurrentUser) -> GoalDetail:
    """20. 목표 + 요일별 공부 시간 + 단원 수(23으로 이동할 때 표시용)."""
    goal = get_owned_goal(db, user, goal_id)
    chapter_count = 0
    if goal.book is not None:
        chapter_count = db.scalar(
            select(func.count(Chapter.id)).where(Chapter.book_id == goal.book.id)
        )
    return GoalDetail(
        **GoalRead.model_validate(goal).model_dump(),
        weekly=weekly_of(goal),
        chapter_count=chapter_count,
        has_plan=has_plan(db, goal.id),
    )


@router.patch(
    "/{goal_id}",
    responses={**_ERRORS,
               409: {"model": ErrorResponse, "description": "RECALC_IN_PROGRESS"},
               422: {"model": ErrorResponse, "description": "VALIDATION_ERROR / INVALID_DATE_RANGE"}},
)
def update_goal(goal_id: int, body: GoalUpdate, db: DB, user: CurrentUser) -> GoalUpdated:
    """07·20 (18의 '회독 수 줄이기'도 이 API). 바뀐 값이 있으면 오늘부터 재계산 (R9).
    회독 수를 줄여도 완료 기록은 유지된다 (엔진 R6)."""
    goal = get_owned_goal(db, user, goal_id)
    today = clock.today_seoul()

    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "exam_date" in changes:
        if changes["exam_date"] <= goal.start_date:
            raise AppError(ErrorCode.INVALID_DATE_RANGE,
                           fields={"exam_date": "시험 날짜는 학습 시작일 이후여야 합니다."})
        if changes["exam_date"] != goal.exam_date and changes["exam_date"] <= today:
            raise AppError(ErrorCode.INVALID_DATE_RANGE,
                           fields={"exam_date": "시험 날짜는 오늘 이후여야 합니다."})

    changed = False
    for key, value in changes.items():
        if getattr(goal, key) != value:
            setattr(goal, key, value)
            changed = True

    plan_change = None
    if changed:
        db.flush()
        plan_change = engine.recalculate_plan(db, goal.id, today, ChangeReason.GOAL_CHANGE)
    db.commit()
    return GoalUpdated(goal=GoalRead.model_validate(goal), plan_change=plan_change)
