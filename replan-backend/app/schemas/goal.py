from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import RoundMode, Weekday
from app.schemas.plan import PlanChange


class GoalCreate(BaseModel):  # 04 — 목표와 교재를 함께 생성
    """시험일 ≤ 시작일 검증은 VALIDATION_ERROR가 아니라 INVALID_DATE_RANGE로
    돌려줘야 하므로 스키마가 아니라 라우터에서 한다."""

    exam_name: str = Field(min_length=1, max_length=100)
    exam_date: date
    start_date: date
    book_title: str = Field(min_length=1, max_length=200)
    book_last_page: int = Field(ge=1)


class GoalCreated(BaseModel):
    goal_id: int
    book_id: int


class GoalUpdate(BaseModel):  # 07·20 — PATCH, 보낸 필드만 반영
    exam_date: date | None = None
    target_rounds: int | None = Field(default=None, ge=1, le=5)
    round_mode: RoundMode | None = None


class BookRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    last_page: int


class GoalRead(BaseModel):  # 03 목록 아이템
    model_config = ConfigDict(from_attributes=True)

    id: int
    exam_name: str
    exam_date: date
    start_date: date
    target_rounds: int
    round_mode: RoundMode
    book: BookRead | None


class GoalDetail(GoalRead):  # 20 내 목표
    weekly: dict[Weekday, int] | None  # 08을 아직 안 했으면 null
    chapter_count: int
    has_plan: bool


class GoalUpdated(BaseModel):  # 07·20 PATCH 응답
    goal: GoalRead
    plan_change: PlanChange | None  # 계획이 없거나 바뀐 값이 없으면 null
