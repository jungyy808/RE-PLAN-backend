"""계획 엔진 — B 담당. A는 아래 두 함수만 호출한다 (데이터 형식 5장).

현재는 임시 버전: 잠금·계획 유무 처리만 실제로 하고, 배분 결과는 비어 있다.
B는 이 파일의 '구현부'만 바꾸고 시그니처는 유지한다.

호출 규칙 (A가 지킬 것)
- from_date: 12·13·22 = max(task 날짜+1, 오늘), 17 = 변경한 날짜, 18·20·23 = 오늘
- 저장 + 재계산은 한 트랜잭션. A는 commit 전에 호출하고, 예외가 나면 rollback.
- 반환값을 응답의 plan_change 키에 그대로 넣는다 (None이면 null).
- 이 모듈의 함수는 commit하지 않는다 (flush만). commit은 라우터에서.
"""
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.models import StudyGoal, StudyPlan
from app.models.enums import ChangeReason
from app.schemas.plan import Feasibility, Plan, PlanChange


def _lock_goal(db: Session, goal_id: int) -> StudyGoal:
    """study_goals 행을 FOR UPDATE NOWAIT로 잠근다. 이미 잠겨 있으면 RECALC_IN_PROGRESS.

    (SQLite 테스트에서는 FOR UPDATE가 무시된다 — 잠금 동작은 Postgres에서 확인)
    """
    try:
        goal = db.execute(
            select(StudyGoal).where(StudyGoal.id == goal_id).with_for_update(nowait=True)
        ).scalar_one_or_none()
    except OperationalError as e:  # psycopg LockNotAvailable
        raise AppError(ErrorCode.RECALC_IN_PROGRESS) from e
    if goal is None:
        raise AppError(ErrorCode.NOT_FOUND)
    return goal


def _get_plan(db: Session, goal_id: int) -> StudyPlan | None:
    return db.execute(select(StudyPlan).where(StudyPlan.goal_id == goal_id)).scalar_one_or_none()


def recalculate_plan(
    db: Session, goal_id: int, from_date: date, reason: ChangeReason
) -> PlanChange | None:
    _lock_goal(db, goal_id)
    plan = _get_plan(db, goal_id)
    if plan is None:
        return None  # 계획이 아직 없으면 아무것도 하지 않는다
    # TODO(B): R8 절차 — 완료 범위 조회 → 남은 범위 → PLANNED 삭제 → 재배분 → 이력 저장 → version+1
    return PlanChange(
        version=plan.version,
        reason=reason,
        from_date=from_date,
        feasibility=Feasibility.empty(),
    )


def create_plan(db: Session, goal_id: int) -> Plan:
    """10번 최초 생성 (버전 1). 이미 있으면 기존 계획을 돌려준다 (임시 동작)."""
    _lock_goal(db, goal_id)
    plan = _get_plan(db, goal_id)
    if plan is None:
        plan = StudyPlan(goal_id=goal_id, version=1)
        db.add(plan)
        db.flush()
    # TODO(B): 엔진으로 task 생성 + rounds·final_review·first_task·feasibility 계산
    return Plan(version=plan.version, feasibility=Feasibility.empty())
