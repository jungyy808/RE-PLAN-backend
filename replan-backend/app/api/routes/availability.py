"""08 요일별 공부 시간 · 09 개인 일정 · 17 날짜별 시간 변경 · 20 시간 수정 (A).

재계산 규칙 (R9, 데이터 형식 5장)
- 저장 → flush → engine.recalculate_plan → commit 을 한 트랜잭션으로. 실패하면 저장도 되돌아간다.
- 계획이 아직 없으면 recalculate_plan이 None을 돌려주므로(09 단계) 항상 불러도 된다.
- 08·20 요일별: from_date = 오늘, 09·17 날짜별: from_date = 그 날짜.
"""
from datetime import date

from fastapi import APIRouter

from app import engine
from app.api.deps import DB, CurrentUser, get_owned_goal
from app.api.routes.goals import weekly_of
from app.core import time as clock
from app.core.errors import AppError, ErrorCode
from app.models import GoalAvailability, ScheduleException, StudyGoal
from app.models.enums import ChangeReason, Weekday
from app.schemas.availability import (
    ScheduleExceptionDeleted,
    ScheduleExceptionIn,
    ScheduleExceptionList,
    ScheduleExceptionRead,
    ScheduleExceptionSaved,
    ScheduleExceptionUpdate,
    WeeklyAvailability,
    WeeklyAvailabilitySaved,
)
from app.schemas.common import ErrorResponse, WarningItem

router = APIRouter(prefix="/goals/{goal_id}", tags=["availability"])

_ERRORS = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse, "description": "PAST_DATE_LOCKED / RECALC_IN_PROGRESS"},
    422: {"model": ErrorResponse, "description": "VALIDATION_ERROR / INVALID_DATE_RANGE"},
}


# ---------- 08 · 20 요일별 ----------

@router.get("/availability", responses=_ERRORS)
def get_weekly(goal_id: int, db: DB, user: CurrentUser) -> WeeklyAvailability:
    """08을 아직 저장하지 않았으면 7일 모두 0으로 돌려준다."""
    goal = get_owned_goal(db, user, goal_id)
    return WeeklyAvailability(weekly=weekly_of(goal) or {d: 0 for d in Weekday})


@router.put("/availability", responses=_ERRORS)
def put_weekly(
    goal_id: int, body: WeeklyAvailability, db: DB, user: CurrentUser
) -> WeeklyAvailabilitySaved:
    """7개 요일을 한 번에 덮어쓴다. 0분 = 학습 불가일(R3). 바뀌었으면 오늘부터 재계산."""
    goal = get_owned_goal(db, user, goal_id)
    rows = {a.weekday: a for a in goal.availability}
    changed = False
    for day, minutes in body.weekly.items():
        row = rows.get(day)
        if row is None:
            goal.availability.append(GoalAvailability(weekday=day, available_minutes=minutes))
            changed = True
        elif row.available_minutes != minutes:
            row.available_minutes = minutes
            changed = True

    plan_change = None
    if changed:
        db.flush()
        plan_change = engine.recalculate_plan(
            db, goal.id, clock.today_seoul(), ChangeReason.GOAL_CHANGE
        )
    db.commit()

    warnings = []
    if all(m == 0 for m in body.weekly.values()):
        warnings.append(WarningItem(code="ALL_DAYS_OFF",
                                    message="공부할 수 있는 요일이 하나도 없어요."))
    return WeeklyAvailabilitySaved(weekly=body.weekly, warnings=warnings, plan_change=plan_change)


# ---------- 09 · 17 날짜별 ----------

def _check_date(goal: StudyGoal, d: date, field: str) -> None:
    """학습 시작일 ~ 시험 전날만, 지난 날짜는 변경 불가."""
    if not goal.start_date <= d < goal.exam_date:
        raise AppError(
            ErrorCode.INVALID_DATE_RANGE,
            fields={field: f"{goal.start_date}부터 시험 전날까지의 날짜만 설정할 수 있어요."},
        )
    if d < clock.today_seoul():
        raise AppError(ErrorCode.PAST_DATE_LOCKED)


def _find(goal: StudyGoal, d: date) -> ScheduleException | None:
    return next((e for e in goal.exceptions if e.date == d), None)


def _upsert(db, goal: StudyGoal, d: date, minutes: int, memo: str | None) -> ScheduleExceptionSaved:
    row = _find(goal, d)
    changed = row is None or row.available_minutes != minutes
    if row is None:
        row = ScheduleException(date=d, available_minutes=minutes, memo=memo)
        goal.exceptions.append(row)
    else:
        row.available_minutes = minutes
        row.memo = memo

    plan_change = None
    db.flush()
    if changed:  # 메모만 바뀌면 재계산하지 않는다
        plan_change = engine.recalculate_plan(db, goal.id, d, ChangeReason.DAY_TIME_CHANGE)
    db.commit()
    return ScheduleExceptionSaved(
        exception=ScheduleExceptionRead(date=row.date, available_minutes=row.available_minutes,
                                        memo=row.memo),
        weekly=weekly_of(goal),
        plan_change=plan_change,
    )


@router.get("/exceptions", responses=_ERRORS)
def list_exceptions(goal_id: int, db: DB, user: CurrentUser) -> ScheduleExceptionList:
    goal = get_owned_goal(db, user, goal_id)
    return ScheduleExceptionList(exceptions=[
        ScheduleExceptionRead(date=e.date, available_minutes=e.available_minutes, memo=e.memo)
        for e in sorted(goal.exceptions, key=lambda e: e.date)
    ])


@router.post("/exceptions", responses=_ERRORS)
def add_exception(
    goal_id: int, body: ScheduleExceptionIn, db: DB, user: CurrentUser
) -> ScheduleExceptionSaved:
    """09. 같은 날짜에 다시 저장하면 덮어쓴다."""
    goal = get_owned_goal(db, user, goal_id)
    _check_date(goal, body.date, "date")
    return _upsert(db, goal, body.date, body.available_minutes, body.memo)


@router.put("/exceptions/{day}", responses=_ERRORS)
def put_exception(
    goal_id: int, day: date, body: ScheduleExceptionUpdate, db: DB, user: CurrentUser
) -> ScheduleExceptionSaved:
    """17. 저장 후 그 날짜부터 재계산. 0으로 바꾸면 그날 미완료 분량이 남은 기간에 재배분된다.
    그날 이미 완료한 기록은 엔진이 유지한다 (R6)."""
    goal = get_owned_goal(db, user, goal_id)
    _check_date(goal, day, "day")
    return _upsert(db, goal, day, body.available_minutes, body.memo)


@router.delete("/exceptions/{day}", responses=_ERRORS)
def delete_exception(goal_id: int, day: date, db: DB, user: CurrentUser) -> ScheduleExceptionDeleted:
    """09. 날짜 예외를 지우면 그날은 요일별 기본값으로 돌아간다."""
    goal = get_owned_goal(db, user, goal_id)
    row = _find(goal, day)
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND)
    if day < clock.today_seoul():
        raise AppError(ErrorCode.PAST_DATE_LOCKED)
    goal.exceptions.remove(row)
    db.flush()
    plan_change = engine.recalculate_plan(db, goal.id, day, ChangeReason.DAY_TIME_CHANGE)
    db.commit()
    return ScheduleExceptionDeleted(date=day, plan_change=plan_change)
