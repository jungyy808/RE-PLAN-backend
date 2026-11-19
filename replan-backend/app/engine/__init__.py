"""계획 엔진 — B 담당. A는 아래 두 함수만 호출한다 (데이터 형식 5장).

구조
- core.py     DB 없이 도는 순수 함수 (배분 계산)
- service.py  DB 읽기·쓰기, 응답 변환
- 이 파일     A와의 접점. 시그니처는 유지한다.

호출 규칙 (A가 지킬 것)
- from_date: 12·13·22 = max(task 날짜+1, 오늘), 17 = 변경한 날짜, 18·20·23 = 오늘
- 저장 + 재계산은 한 트랜잭션. A는 commit 전에 호출하고, 예외가 나면 rollback.
- 반환값을 응답의 plan_change 키에 그대로 넣는다 (None이면 null).
- 이 모듈의 함수는 commit하지 않는다 (flush만). commit은 라우터에서.
"""
from datetime import date

from sqlalchemy.orm import Session

from app.engine import service
from app.models.enums import ChangeReason
from app.schemas.plan import Feasibility, Plan, PlanChange


def recalculate_plan(
    db: Session, goal_id: int, from_date: date, reason: ChangeReason
) -> PlanChange | None:
    service.lock_goal(db, goal_id)
    plan = service.get_plan(db, goal_id)
    if plan is None:
        return None  # 계획이 아직 없으면 아무것도 하지 않는다
    # TODO(B, 6단계): R8 절차 — 완료 범위 → 남은 범위 → PLANNED 삭제 → 재배분 → 이력 → version+1
    return PlanChange(
        version=plan.version,
        reason=reason,
        from_date=from_date,
        feasibility=Feasibility.empty(),
    )


def create_plan(db: Session, goal_id: int) -> Plan:
    """10번 최초 생성 (버전 1). 이미 있으면 다시 만들지 않고 현재 계획을 돌려준다."""
    return service.create_plan(db, goal_id)
