"""10 계획 미리보기 (B)."""
from fastapi import APIRouter, status

from app.api.deps import DB, CurrentUser, get_owned_goal
from app.engine import service
from app.schemas.common import ErrorResponse
from app.schemas.plan import Plan

router = APIRouter(prefix="/goals/{goal_id}/plan", tags=["plan"])

_ERRORS = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse, "description": "NO_CHAPTERS / RECALC_IN_PROGRESS"},
}


@router.post("", status_code=status.HTTP_201_CREATED, responses=_ERRORS)
def create_plan(goal_id: int, db: DB, user: CurrentUser) -> Plan:
    """최초 계획 생성 (버전 1). 이미 있으면 다시 만들지 않고 현재 계획을 돌려준다."""
    goal = get_owned_goal(db, user, goal_id)
    plan = service.create_plan(db, goal.id)
    db.commit()
    return plan


@router.get("", responses=_ERRORS)
def get_plan(goal_id: int, db: DB, user: CurrentUser) -> Plan:
    goal = get_owned_goal(db, user, goal_id)
    return service.get_plan_view(db, goal)
