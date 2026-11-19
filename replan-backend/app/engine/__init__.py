"""계획 엔진 — B 담당. A는 아래 두 함수만 호출한다 (데이터 형식 5장).

B가 엔진을 끝내기 전까지는 임시 버전: 계획이 없으면 None, 있으면 빈 PlanChange.
B는 이 파일의 '구현부'만 바꾸고 시그니처는 유지한다.

호출 규칙 (A가 지킬 것)
- from_date: 12·13·22 = max(task 날짜+1, 오늘), 17 = 변경한 날짜, 18·20·23 = 오늘
- 저장 + 재계산은 한 트랜잭션. A는 commit 전에 호출하고, 예외가 나면 rollback.
- 반환값을 응답의 plan_change 키에 그대로 넣는다 (None이면 null).
"""
from datetime import date

from sqlalchemy.orm import Session

from app.models.enums import ChangeReason
from app.schemas.plan import PlanChange


def recalculate_plan(
    db: Session, goal_id: int, from_date: date, reason: ChangeReason
) -> PlanChange | None:
    # TODO(B): R8 절차 구현. study_goals 행 FOR UPDATE 잠금 → 막히면 RECALC_IN_PROGRESS
    return None  # 임시: 계획이 아직 없는 것으로 취급


def create_plan(db: Session, goal_id: int):
    # TODO(B): 10번 최초 생성, 버전 1
    raise NotImplementedError("B 담당 — 계획 생성 엔진 미구현")
