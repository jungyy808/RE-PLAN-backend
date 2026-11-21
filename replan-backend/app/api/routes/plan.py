"""10 계획 미리보기 · 16 캘린더 · 18 목표 조정 제안 · 19 학습 현황 (B)."""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import DB, CurrentUser, get_owned_goal
from app.engine import service
from app.schemas.common import ErrorResponse
from app.schemas.plan import (
    AdjustIn,
    AdjustResult,
    CalendarMonth,
    DayView,
    FeasibilityView,
    Plan,
    Stats,
)

router = APIRouter(prefix="/goals/{goal_id}", tags=["plan"])

_ERRORS = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse, "description": "NO_CHAPTERS / RECALC_IN_PROGRESS"},
}


@router.post("/plan", status_code=status.HTTP_201_CREATED, responses=_ERRORS)
def create_plan(goal_id: int, db: DB, user: CurrentUser) -> Plan:
    """최초 계획 생성 (버전 1). 이미 있으면 다시 만들지 않고 현재 계획을 돌려준다."""
    goal = get_owned_goal(db, user, goal_id)
    plan = service.create_plan(db, goal.id)
    db.commit()
    return plan


@router.get("/plan", responses=_ERRORS)
def get_plan(goal_id: int, db: DB, user: CurrentUser) -> Plan:
    goal = get_owned_goal(db, user, goal_id)
    return service.get_plan_view(db, goal)


@router.get("/feasibility", responses=_ERRORS)
def feasibility(goal_id: int, db: DB, user: CurrentUser) -> FeasibilityView:
    """18 달성 가능 여부. 불가면 사유·부족 시간·선택지. 목표는 바꾸지 않는다 (R11)."""
    goal = get_owned_goal(db, user, goal_id)
    return service.feasibility_view(db, goal)


@router.post(
    "/adjust",
    responses={**_ERRORS, 422: {"model": ErrorResponse, "description": "VALIDATION_ERROR"}},
)
def adjust(goal_id: int, body: AdjustIn, db: DB, user: CurrentUser) -> AdjustResult:
    """18 선택 적용. '현재 목표 유지'(KEEP_GOAL)만 받는다 — 목표·계획 변경 없음, plan_change=null.
    회독 수 줄이기는 PATCH /goals/{goal_id}(20), 공부 시간 늘리기는 08 화면."""
    goal = get_owned_goal(db, user, goal_id)
    return service.adjust(db, goal, body.option)


@router.get("/calendar", responses=_ERRORS)
def calendar(
    goal_id: int, db: DB, user: CurrentUser,
    month: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
                                       description="YYYY-MM, 생략하면 이번 달")] = None,
) -> CalendarMonth:
    """16 날짜별 상태 (DONE / PARTIAL / PLANNED / UNRECORDED / SKIPPED / OFF / null)."""
    goal = get_owned_goal(db, user, goal_id)
    if month is None:
        t = service.today_seoul()
        year, mon = t.year, t.month
    else:
        year, mon = map(int, month.split("-"))
    return service.calendar_month(db, goal, year, mon)


@router.get("/days/{day}", responses=_ERRORS)
def day_detail(goal_id: int, day: date, db: DB, user: CurrentUser) -> DayView:
    """16 선택한 날짜의 task 상세. 시간 변경은 17 (PUT /goals/{goal_id}/exceptions/{date})."""
    goal = get_owned_goal(db, user, goal_id)
    return service.day_view(db, goal, day)


@router.get("/stats", responses=_ERRORS)
def stats(goal_id: int, db: DB, user: CurrentUser) -> Stats:
    """19 학습 현황."""
    goal = get_owned_goal(db, user, goal_id)
    return service.stats(db, goal)
