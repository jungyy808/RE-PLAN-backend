"""11 오늘 · 12 오늘의 학습(상세·미진행) · 13 진도 기록 · 15 기록 완료 · 22 미진행 정정 (B)."""
from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, get_owned_goal
from app.core.errors import AppError, ErrorCode
from app.engine import service
from app.models import StudyGoal, StudyPlan, StudyTask, User
from app.schemas.common import ErrorResponse
from app.schemas.plan import (
    CompleteIn,
    ProgressRecordIn,
    RecordResult,
    TaskDetail,
    TodayView,
    UnrecordedList,
)

router = APIRouter(tags=["tasks"])

_ERRORS = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse, "description": "RECALC_IN_PROGRESS"},
}


def _owned_task(db, user: User, task_id: int) -> tuple[StudyGoal, StudyTask]:
    """내 것이 아닌 task도 NOT_FOUND로 통일."""
    task = db.get(StudyTask, task_id)
    plan = db.get(StudyPlan, task.plan_id) if task else None
    goal = db.get(StudyGoal, plan.goal_id) if plan else None
    if goal is None or goal.user_id != user.id:
        raise AppError(ErrorCode.NOT_FOUND)
    return goal, task


@router.get("/goals/{goal_id}/today", responses=_ERRORS)
def today(goal_id: int, db: DB, user: CurrentUser) -> TodayView:
    goal = get_owned_goal(db, user, goal_id)
    return service.today_view(db, goal)


@router.get("/goals/{goal_id}/unrecorded", responses=_ERRORS)
def unrecorded(goal_id: int, db: DB, user: CurrentUser) -> UnrecordedList:
    """기록이 비어 있는 지난 task (22). 정정은 13·15, 미진행 확정은 skip."""
    goal = get_owned_goal(db, user, goal_id)
    return service.unrecorded(db, goal)


@router.get("/tasks/{task_id}", responses=_ERRORS)
def task_detail(task_id: int, db: DB, user: CurrentUser) -> TaskDetail:
    goal, task = _owned_task(db, user, task_id)
    return service.task_detail(db, goal, task)


@router.post("/tasks/{task_id}/skip", responses=_ERRORS)
def skip(task_id: int, db: DB, user: CurrentUser) -> RecordResult:
    """오늘 공부하지 못했어요 / 미진행 확정 (12·22) → 기록 + 재계산."""
    goal, task = _owned_task(db, user, task_id)
    result = service.record(db, goal, task, task.start_page - 1, 0)
    db.commit()
    return result


@router.post(
    "/tasks/{task_id}/progress",
    responses={**_ERRORS, 422: {"model": ErrorResponse, "description": "PAGE_OUT_OF_RANGE"}},
)
def progress(task_id: int, body: ProgressRecordIn, db: DB, user: CurrentUser) -> RecordResult:
    """마지막으로 완료한 페이지 기록 (13). start-1 = 미진행, end = 완료, 사이 = 일부 진행."""
    goal, task = _owned_task(db, user, task_id)
    result = service.record(db, goal, task, body.completed_page, body.actual_minutes)
    db.commit()
    return result


@router.post("/tasks/{task_id}/complete", responses=_ERRORS)
def complete(task_id: int, body: CompleteIn, db: DB, user: CurrentUser) -> RecordResult:
    """전체 완료 (15). 계획대로면 재계산하지 않는다."""
    goal, task = _owned_task(db, user, task_id)
    result = service.record(db, goal, task, task.end_page, body.actual_minutes)
    db.commit()
    return result
