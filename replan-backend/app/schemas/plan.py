"""B 담당 스키마 — Task, 진도 기록, Feasibility, PlanChange, Plan (데이터 형식 4장)."""
import datetime as dt

from pydantic import BaseModel, Field

from app.models.enums import ChangeReason, TaskStatus


class Feasibility(BaseModel):  # R11
    achievable: bool
    remaining_minutes: int
    available_minutes: int
    shortage_minutes: int

    @classmethod
    def empty(cls) -> "Feasibility":
        return cls(achievable=True, remaining_minutes=0, available_minutes=0, shortage_minutes=0)


class Task(BaseModel):
    """조회 응답용. chapter_title은 저장하지 않고 '대단원 > 하위 단원'으로 만든다.
    completed_page는 PARTIAL일 때만 값, 나머지는 null."""

    id: int
    date: dt.date
    round: int
    chapter_id: int
    chapter_title: str
    start_page: int
    end_page: int
    estimated_minutes: int
    status: TaskStatus
    completed_page: int | None = None


class ProgressRecordIn(BaseModel):
    """13 진도 기록 요청. completed_page 범위(start_page-1 ~ end_page)는
    task를 알아야 하므로 라우터에서 검사 → PAGE_OUT_OF_RANGE."""

    completed_page: int
    actual_minutes: int = Field(ge=0, le=1440)


class PreservedRange(BaseModel):
    round: int
    start_page: int
    end_page: int


class ChangedTask(BaseModel):
    chapter_title: str
    start_page: int
    end_page: int
    estimated_minutes: int


class DayChange(BaseModel):
    date: dt.date
    before: list[ChangedTask]
    after: list[ChangedTask]


class PlanChange(BaseModel):
    """12·13·17·18·20·22 응답의 plan_change 키. 재계산이 없으면 null."""

    version: int
    reason: ChangeReason
    from_date: dt.date
    preserved: list[PreservedRange] = []
    changes: list[DayChange] = []  # 바뀐 날짜만
    feasibility: Feasibility


class RoundSpan(BaseModel):
    round: int
    label: str  # 예: "1회독"
    start_date: dt.date
    end_date: dt.date


class DateSpan(BaseModel):
    start_date: dt.date
    end_date: dt.date


class Plan(BaseModel):
    """10 계획 미리보기 (제안 형식)."""

    version: int
    rounds: list[RoundSpan] = []
    final_review: DateSpan | None = None
    first_task: Task | None = None
    feasibility: Feasibility
