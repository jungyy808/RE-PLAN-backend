"""B 담당 스키마 — Task, 진도 기록, Feasibility, PlanChange, Plan (데이터 형식 4장)."""
import datetime as dt
from enum import StrEnum

from pydantic import BaseModel, Field

from app.models.enums import ChangeReason, DayStatus, TaskStatus
from app.schemas.common import WarningItem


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


class TaskDetail(Task):  # 12 task 상세
    day_available_minutes: int


class ProgressRecordIn(BaseModel):
    """13 진도 기록 요청. completed_page 범위(start_page-1 ~ end_page)는
    task를 알아야 하므로 서비스에서 검사 → PAGE_OUT_OF_RANGE."""

    completed_page: int
    actual_minutes: int = Field(ge=0, le=1440)


class CompleteIn(BaseModel):  # 15 기록 완료 요청
    actual_minutes: int = Field(ge=0, le=1440)


class PageRange(BaseModel):
    start_page: int
    end_page: int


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


class RecordResult(BaseModel):
    """12 미진행 · 13 진도 기록 · 15 기록 완료 공통 응답.

    completed_range: 이번 기록으로 완료한 범위 (미진행이면 null)
    remaining_range: 이 task에서 남은 범위 (다 끝냈으면 null)
    next_task: 오늘 이후 다음 PLANNED task
    plan_change: 재계산했으면 PlanChange, 계획대로면 null
    """

    task: Task
    completed_range: PageRange | None
    remaining_range: PageRange | None
    next_task: Task | None
    plan_change: PlanChange | None


class TodayView(BaseModel):
    """11 오늘. 진행률은 예상 시간 기준 (완료 분 ÷ 전체 분, 전 회독 합산)."""

    date: dt.date
    d_day: int
    current_round: int | None
    day_status: DayStatus | None  # 오늘 task도 없고 학습 불가일도 아니면 null
    available_minutes: int
    tasks: list[Task]
    completed_minutes: int
    total_minutes: int
    progress_percent: int
    unrecorded_count: int  # 지난 날짜에 기록 없는 task 수 (→ 22)
    feasibility: Feasibility
    warnings: list[WarningItem] = []


class UnrecordedList(BaseModel):
    """22 기록이 비어 있는 지난 task (조회 시점 기준, R12). date → round → 단원 순서."""

    tasks: list[Task]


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


# ---------- 18 목표 조정 제안 ----------

class AdjustOption(StrEnum):
    INCREASE_TIME = "INCREASE_TIME"    # 공부 시간 늘리기 → 08 화면으로 이동만
    REDUCE_ROUNDS = "REDUCE_ROUNDS"    # 회독 수 줄이기 → A의 PATCH /goals/{id} (20)
    FOCUS_CHAPTERS = "FOCUS_CHAPTERS"  # 중요 단원 중심 → 시연 범위 밖
    KEEP_GOAL = "KEEP_GOAL"            # 현재 목표 유지 → POST /goals/{id}/adjust


class AdjustChoice(BaseModel):
    option: AdjustOption
    label: str
    available: bool
    suggested_target_rounds: int | None = None  # REDUCE_ROUNDS만: 달성 가능한 가장 큰 회독 수


class FeasibilityView(BaseModel):
    """18. 달성 가능하면 reason=null, options=[]."""

    feasibility: Feasibility
    target_rounds: int
    reason: str | None
    options: list[AdjustChoice]


class AdjustIn(BaseModel):
    option: AdjustOption


class AdjustResult(BaseModel):
    option: AdjustOption
    feasibility: Feasibility
    plan_change: PlanChange | None  # 현재 목표 유지는 재계산하지 않으므로 null


# ---------- 16 캘린더 ----------

class CalendarDay(BaseModel):
    date: dt.date
    day_status: DayStatus | None  # task도 없고 학습 불가일도 아니면 null (계획 기간 밖, 최종 점검일 등)
    available_minutes: int
    planned_minutes: int  # 그날 task 예상 시간 합 (SKIPPED 제외)
    task_count: int


class CalendarMonth(BaseModel):
    month: str  # "YYYY-MM"
    days: list[CalendarDay]  # 그 달의 모든 날짜, 날짜순


class DayView(BaseModel):
    date: dt.date
    day_status: DayStatus | None
    available_minutes: int
    tasks: list[Task]


# ---------- 19 학습 현황 ----------

class RoundProgress(BaseModel):
    round: int
    completed_minutes: int
    total_minutes: int
    progress_percent: int


class WeekProgress(BaseModel):
    """이번 주(월~일) 중 오늘까지. 분모 = task가 있는 학습일 (학습 불가일 제외, R3), 분자 = DONE인 날."""

    start_date: dt.date
    end_date: dt.date
    study_days: int
    done_days: int
    completion_percent: int


class Stats(BaseModel):
    d_day: int
    target_rounds: int
    completed_minutes: int
    total_minutes: int
    progress_percent: int  # 예상 시간 기준, 전 회독 합산
    rounds: list[RoundProgress]
    week: WeekProgress
    remaining_minutes: int  # 남은 학습량
    available_minutes: int  # 오늘부터 남은 가능 시간 (= feasibility.available_minutes)
    feasibility: Feasibility
