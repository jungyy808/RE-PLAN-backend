"""엔진 서비스 계층 — DB 읽기·쓰기 담당 (B). 배분 계산은 core의 순수 함수가 한다.

이 모듈은 commit하지 않는다 (flush만). commit은 라우터에서.
'오늘'은 today_seoul() — 테스트에서는 이 모듈의 today_seoul을 바꿔 끼운다.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import calendar
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.core.time import today_seoul
from app.engine import core
from app.models import Chapter, PlanChangeLog, StudyGoal, StudyLog, StudyPlan, StudyTask
from app.models.enums import ChangeReason, DayStatus, TaskStatus, Weekday
from app.schemas.common import WarningItem
from app.schemas.plan import (
    AdjustChoice,
    AdjustOption,
    AdjustResult,
    CalendarDay,
    CalendarMonth,
    DayView,
    ChangedTask,
    DateSpan,
    DayChange,
    Feasibility,
    FeasibilityView,
    PageRange,
    Plan,
    PlanChange,
    PreservedRange,
    RecordResult,
    RoundProgress,
    Stats,
    RoundSpan,
    Task,
    TaskDetail,
    TodayView,
    UnrecordedList,
    WeekProgress,
)

# ---------- 읽기 ----------

def lock_goal(db: Session, goal_id: int) -> StudyGoal:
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


def get_plan(db: Session, goal_id: int) -> StudyPlan | None:
    return db.execute(select(StudyPlan).where(StudyPlan.goal_id == goal_id)).scalar_one_or_none()


def require_plan(db: Session, goal_id: int) -> StudyPlan:
    plan = get_plan(db, goal_id)
    if plan is None:
        raise AppError(ErrorCode.NOT_FOUND)
    return plan


@dataclass(frozen=True)
class GoalInputs:
    leaves: list[core.LeafChapter]
    weekly: dict[Weekday, int]
    exceptions: dict[date, int]

    @property
    def titles(self) -> dict[int, str]:
        return {c.id: c.title for c in self.leaves}

    @property
    def order(self) -> dict[int, int]:
        return {c.id: i for i, c in enumerate(self.leaves)}

    def minutes_on(self, d: date) -> int:  # R2
        return self.exceptions.get(d, self.weekly.get(Weekday.from_date(d), 0))


def load_inputs(db: Session, goal: StudyGoal) -> GoalInputs:
    nodes: list[core.ChapterNode] = []
    if goal.book is not None:
        rows = db.execute(select(Chapter).where(Chapter.book_id == goal.book.id)).scalars()
        nodes = [
            core.ChapterNode(c.id, c.parent_id, c.order, c.title, c.start_page, c.end_page,
                             c.estimated_minutes)
            for c in rows
        ]
    return GoalInputs(
        leaves=core.leaf_chapters(nodes),
        weekly={a.weekday: a.available_minutes for a in goal.availability},
        exceptions={e.date: e.available_minutes for e in goal.exceptions},
    )


def plan_tasks(db: Session, plan: StudyPlan, order: dict[int, int]) -> list[StudyTask]:
    """date → round → 단원 순서 → 페이지 순서로 정렬."""
    tasks = db.execute(select(StudyTask).where(StudyTask.plan_id == plan.id)).scalars().all()
    return sorted(tasks, key=lambda t: _task_key(t, order))


def _task_key(t, order: dict[int, int]):
    return (t.date, t.round, order.get(t.chapter_id, 1 << 30), t.start_page)


def done_ranges(tasks: list[StudyTask]) -> list[core.DoneRange]:
    """완료 범위 = DONE task 전체 + PARTIAL task의 start_page ~ completed_page."""
    out: list[core.DoneRange] = []
    for t in tasks:
        if t.status == TaskStatus.DONE:
            end = t.end_page
        elif t.status == TaskStatus.PARTIAL and t.completed_page is not None:
            end = t.completed_page
        else:
            continue
        if end >= t.start_page:
            out.append(core.DoneRange(t.round, t.chapter_id, t.start_page, end))
    return out


def free_calendar(
    goal: StudyGoal, inputs: GoalInputs, from_date: date, occupied: list[StudyTask]
) -> dict[date, int]:
    """from_date ~ 마지막 학습일의 가능 분에서 이미 차지한 분(남겨 두는 task)을 뺀다 (R4)."""
    cal = core.build_calendar(
        from_date, core.last_study_day(goal.start_date, goal.exam_date),
        inputs.weekly, inputs.exceptions,
    )
    for t in occupied:
        if t.date in cal and t.status != TaskStatus.SKIPPED:
            cal[t.date] = max(0, cal[t.date] - t.estimated_minutes)
    return cal


def evaluate(
    goal: StudyGoal, inputs: GoalInputs, tasks: list[StudyTask], today: date,
    *, rounds: int | None = None,
) -> Feasibility:
    """지금 다시 계산한다면 남은 분량이 들어가는지 (R11). 저장하지 않고 조회 때마다 판정.
    rounds를 주면 회독 수를 바꿨다고 가정하고 판정한다 (18 추천용, 저장하지 않음)."""
    from_date = max(goal.start_date, today)
    occupied = [t for t in tasks if t.status != TaskStatus.PLANNED]
    return core.allocate(
        inputs.leaves, rounds=rounds or goal.target_rounds, mode=goal.round_mode,
        days=free_calendar(goal, inputs, from_date, occupied), done=done_ranges(tasks),
    ).feasibility


# ---------- 응답 변환 ----------

def to_task(t: StudyTask, titles: dict[int, str]) -> Task:
    return Task(
        id=t.id, date=t.date, round=t.round, chapter_id=t.chapter_id,
        chapter_title=titles.get(t.chapter_id, ""),
        start_page=t.start_page, end_page=t.end_page, estimated_minutes=t.estimated_minutes,
        status=t.status,
        completed_page=t.completed_page if t.status == TaskStatus.PARTIAL else None,
    )


def day_status(tasks: list[StudyTask], available: int, *, past: bool) -> DayStatus | None:
    """저장하지 않고 조회 때 계산 (R3·R12)."""
    if not tasks:
        return DayStatus.OFF if available == 0 else None
    statuses = {t.status for t in tasks}
    if statuses == {TaskStatus.DONE}:
        return DayStatus.DONE
    if statuses & {TaskStatus.DONE, TaskStatus.PARTIAL}:
        return DayStatus.PARTIAL
    if statuses == {TaskStatus.SKIPPED}:
        return DayStatus.SKIPPED
    return DayStatus.UNRECORDED if past else DayStatus.PLANNED


def _next_planned(tasks: list[StudyTask], today: date, exclude: int | None = None):
    return next(
        (t for t in tasks
         if t.status == TaskStatus.PLANNED and t.date >= today and t.id != exclude),
        None,
    )


def build_plan_view(
    db: Session, goal: StudyGoal, plan: StudyPlan, inputs: GoalInputs, today: date
) -> Plan:
    tasks = plan_tasks(db, plan, inputs.order)

    spans: dict[int, list[date]] = {}
    for t in tasks:
        spans.setdefault(t.round, []).append(t.date)
    rounds = [
        RoundSpan(round=r, label=f"{r}회독", start_date=min(ds), end_date=max(ds))
        for r, ds in sorted(spans.items())
    ]
    review = core.final_review_span(goal.start_date, goal.exam_date)
    first = _next_planned(tasks, today)

    return Plan(
        version=plan.version,
        rounds=rounds,
        final_review=DateSpan(start_date=review[0], end_date=review[1]) if review else None,
        first_task=to_task(first, inputs.titles) if first else None,
        feasibility=evaluate(goal, inputs, tasks, today),
    )


# ---------- 10번: 최초 생성 ----------

def create_plan(db: Session, goal_id: int, *, today: date | None = None) -> Plan:
    """버전 1 계획을 만들고 task를 저장한다. 이미 있으면 다시 만들지 않고 현재 계획을 돌려준다."""
    today = today or today_seoul()
    goal = lock_goal(db, goal_id)
    inputs = load_inputs(db, goal)

    plan = get_plan(db, goal_id)
    if plan is not None:
        return build_plan_view(db, goal, plan, inputs, today)

    if not inputs.leaves:
        raise AppError(ErrorCode.NO_CHAPTERS)

    from_date = max(goal.start_date, today)
    result = core.allocate(
        inputs.leaves, rounds=goal.target_rounds, mode=goal.round_mode,
        days=free_calendar(goal, inputs, from_date, []),
    )

    plan = StudyPlan(goal_id=goal.id, version=1)
    db.add(plan)
    db.flush()
    _insert_tasks(db, plan, result.tasks)
    return build_plan_view(db, goal, plan, inputs, today)


def get_plan_view(db: Session, goal: StudyGoal, *, today: date | None = None) -> Plan:
    plan = require_plan(db, goal.id)
    return build_plan_view(db, goal, plan, load_inputs(db, goal), today or today_seoul())


def _insert_tasks(db: Session, plan: StudyPlan, drafts: list[core.TaskDraft]) -> None:
    db.add_all(
        StudyTask(
            plan_id=plan.id, date=t.date, round=t.round, chapter_id=t.chapter_id,
            start_page=t.start_page, end_page=t.end_page, estimated_minutes=t.estimated_minutes,
        )
        for t in drafts
    )
    db.flush()


# ---------- 재계산 (R8) ----------

def recalculate(
    db: Session, goal_id: int, from_date: date, reason: ChangeReason, *, today: date | None = None
) -> PlanChange | None:
    """R8: 완료 범위 → 남은 범위 → from_date 이후 PLANNED 삭제 → 재배분 → 이력 저장.

    - 지난 날짜는 건드리지 않는다: 실제 시작일 = max(from_date, 오늘)
    - DONE·PARTIAL·SKIPPED task와 study_logs는 수정·삭제하지 않는다 (R6)
    - 오늘~from_date 사이에 남겨 두는 PLANNED task의 페이지는 그대로 예약 (중복 배정 방지)
    - 지난 날짜의 미기록 PLANNED task는 남겨 두고(조회 시 UNRECORDED), 그 페이지는 다시 배정한다
    """
    today = today or today_seoul()
    goal = lock_goal(db, goal_id)
    plan = get_plan(db, goal_id)
    if plan is None:
        return None  # 계획이 아직 없으면 아무것도 하지 않는다

    inputs = load_inputs(db, goal)
    start = max(from_date, today)
    tasks = plan_tasks(db, plan, inputs.order)

    removed = [t for t in tasks if t.status == TaskStatus.PLANNED and t.date >= start]
    removed_ids = {t.id for t in removed}
    kept = [t for t in tasks if t.id not in removed_ids]
    reserved = [t for t in kept if t.status == TaskStatus.PLANNED and t.date >= today]

    finished = done_ranges(kept)
    result = core.allocate(
        inputs.leaves, rounds=goal.target_rounds, mode=goal.round_mode,
        days=free_calendar(goal, inputs, start, kept),
        done=finished + [
            core.DoneRange(t.round, t.chapter_id, t.start_page, t.end_page) for t in reserved
        ],
    )

    before = _by_date(removed, inputs.titles)
    for t in removed:
        db.delete(t)
    db.flush()
    _insert_tasks(db, plan, result.tasks)
    after = _by_date(result.tasks, inputs.titles)

    plan.version += 1
    change = PlanChange(
        version=plan.version,
        reason=reason,
        from_date=start,
        preserved=_merge_ranges(finished),
        changes=[
            DayChange(date=d, before=before.get(d, []), after=after.get(d, []))
            for d in sorted(set(before) | set(after))
            if before.get(d, []) != after.get(d, [])
        ],
        feasibility=result.feasibility,
    )
    db.add(PlanChangeLog(
        plan_id=plan.id, version=plan.version, reason=reason, from_date=start,
        payload=change.model_dump(mode="json"),
    ))
    db.flush()
    return change


def _by_date(tasks, titles: dict[int, str]) -> dict[date, list[ChangedTask]]:
    out: dict[date, list[ChangedTask]] = defaultdict(list)
    for t in tasks:  # 이미 date → round → 단원 → 페이지 순서
        out[t.date].append(ChangedTask(
            chapter_title=titles.get(t.chapter_id, ""), start_page=t.start_page,
            end_page=t.end_page, estimated_minutes=t.estimated_minutes,
        ))
    return out


def _merge_ranges(ranges: list[core.DoneRange]) -> list[PreservedRange]:
    """회독별로 이어지는 완료 범위를 합친다 (단원이 달라도 페이지가 이어지면 하나로)."""
    merged: list[PreservedRange] = []
    for r in sorted(ranges, key=lambda r: (r.round, r.start_page)):
        last = merged[-1] if merged else None
        if last and last.round == r.round and r.start_page <= last.end_page + 1:
            last.end_page = max(last.end_page, r.end_page)
        else:
            merged.append(PreservedRange(round=r.round, start_page=r.start_page,
                                         end_page=r.end_page))
    return merged


# ---------- 12·13·15·22: 기록 ----------

def task_detail(db: Session, goal: StudyGoal, task: StudyTask) -> TaskDetail:
    inputs = load_inputs(db, goal)
    return TaskDetail(
        **to_task(task, inputs.titles).model_dump(),
        day_available_minutes=inputs.minutes_on(task.date),
    )


def record(
    db: Session, goal: StudyGoal, task: StudyTask, completed_page: int, actual_minutes: int,
    *, today: date | None = None,
) -> RecordResult:
    """진도 기록. completed_page: start-1 = 미진행, end = 완료, 그 사이 = 일부 진행.

    - 기록은 task의 원래 날짜로 저장 (R12)
    - 계획대로 끝냈으면(PLANNED·DONE → DONE) 재계산하지 않는다 (15).
      단, 늦게 입력한 task의 페이지가 이미 다른 날에 재배분돼 있으면 중복을 없애려 재계산한다 (22)
    - 그 외(일부·미진행·정정)는 max(task 날짜 + 1, 오늘)부터 재계산
    """
    today = today or today_seoul()
    lock_goal(db, goal.id)

    low, high = task.start_page - 1, task.end_page
    if not low <= completed_page <= high:
        raise AppError(
            ErrorCode.PAGE_OUT_OF_RANGE,
            fields={"completed_page": f"{low}~{high} 사이여야 합니다."},
        )

    old = task.status
    if completed_page == high:
        new = TaskStatus.DONE
    elif completed_page == low:
        new = TaskStatus.SKIPPED
    else:
        new = TaskStatus.PARTIAL
    task.status = new
    task.completed_page = completed_page if new == TaskStatus.PARTIAL else None
    db.add(StudyLog(
        plan_id=task.plan_id, task_id=task.id, study_date=task.date, round=task.round,
        chapter_id=task.chapter_id, start_page=task.start_page, completed_page=completed_page,
        actual_minutes=actual_minutes,
    ))
    db.flush()

    plan_change = None
    on_plan = new == TaskStatus.DONE and old in (TaskStatus.PLANNED, TaskStatus.DONE)
    if not on_plan or _pages_reassigned(db, task):
        reason = ChangeReason.SKIP if new == TaskStatus.SKIPPED else ChangeReason.PARTIAL
        plan_change = recalculate(
            db, goal.id, max(task.date + timedelta(days=1), today), reason, today=today
        )

    inputs = load_inputs(db, goal)
    plan = require_plan(db, goal.id)
    nxt = _next_planned(plan_tasks(db, plan, inputs.order), today, exclude=task.id)
    return RecordResult(
        task=to_task(task, inputs.titles),
        completed_range=(
            PageRange(start_page=task.start_page, end_page=completed_page)
            if completed_page >= task.start_page else None
        ),
        remaining_range=(
            PageRange(start_page=completed_page + 1, end_page=task.end_page)
            if completed_page < task.end_page else None
        ),
        next_task=to_task(nxt, inputs.titles) if nxt else None,
        plan_change=plan_change,
    )


def _pages_reassigned(db: Session, task: StudyTask) -> bool:
    """지난 미기록 task의 페이지가 재계산으로 다른 PLANNED task에 이미 배정됐는지 (늦은 입력, 22)."""
    return db.scalar(
        select(StudyTask.id).where(
            StudyTask.plan_id == task.plan_id,
            StudyTask.id != task.id,
            StudyTask.status == TaskStatus.PLANNED,
            StudyTask.round == task.round,
            StudyTask.chapter_id == task.chapter_id,
            StudyTask.start_page <= task.end_page,
            StudyTask.end_page >= task.start_page,
        ).limit(1)
    ) is not None


def unrecorded(db: Session, goal: StudyGoal, *, today: date | None = None) -> UnrecordedList:
    """22: 날짜가 지났는데 기록이 없는 PLANNED task (배치 없이 조회 시 계산)."""
    today = today or today_seoul()
    plan = require_plan(db, goal.id)
    inputs = load_inputs(db, goal)
    return UnrecordedList(tasks=[
        to_task(t, inputs.titles) for t in plan_tasks(db, plan, inputs.order)
        if t.status == TaskStatus.PLANNED and t.date < today
    ])


# ---------- 18 목표 조정 제안 ----------

_LABELS = {
    AdjustOption.INCREASE_TIME: "공부 시간 늘리기",
    AdjustOption.REDUCE_ROUNDS: "회독 수 줄이기",
    AdjustOption.FOCUS_CHAPTERS: "중요 단원 중심으로",
    AdjustOption.KEEP_GOAL: "현재 목표 유지",
}


def feasibility_view(db: Session, goal: StudyGoal, *, today: date | None = None) -> FeasibilityView:
    """달성 불가면 사유·부족 시간·선택지 4개 (R11: 목표는 바꾸지 않고 판정만)."""
    today = today or today_seoul()
    plan = require_plan(db, goal.id)
    inputs = load_inputs(db, goal)
    tasks = plan_tasks(db, plan, inputs.order)
    f = evaluate(goal, inputs, tasks, today)
    if f.achievable:
        return FeasibilityView(feasibility=f, target_rounds=goal.target_rounds, reason=None,
                               options=[])

    suggested = next(
        (r for r in range(goal.target_rounds - 1, 0, -1)
         if evaluate(goal, inputs, tasks, today, rounds=r).achievable),
        None,
    )
    available = {
        AdjustOption.INCREASE_TIME: True,
        AdjustOption.REDUCE_ROUNDS: suggested is not None,
        AdjustOption.FOCUS_CHAPTERS: False,  # 시연 범위 밖
        AdjustOption.KEEP_GOAL: True,
    }
    return FeasibilityView(
        feasibility=f,
        target_rounds=goal.target_rounds,
        reason=(
            f"남은 학습량 {f.remaining_minutes}분에 비해 시험 전까지 공부할 수 있는 시간이 "
            f"{f.shortage_minutes}분 부족해요."
        ),
        options=[
            AdjustChoice(
                option=o, label=_LABELS[o], available=available[o],
                suggested_target_rounds=suggested if o == AdjustOption.REDUCE_ROUNDS else None,
            )
            for o in AdjustOption
        ],
    )


def adjust(
    db: Session, goal: StudyGoal, option: AdjustOption, *, today: date | None = None
) -> AdjustResult:
    """B는 '현재 목표 유지'만 처리한다: 목표·계획을 바꾸지 않고 판정만 돌려준다.
    회독 수 변경은 PATCH /goals/{id}(20, A), 시간 변경은 08 화면에서 한다."""
    today = today or today_seoul()
    plan = require_plan(db, goal.id)
    if option != AdjustOption.KEEP_GOAL:
        guide = {
            AdjustOption.REDUCE_ROUNDS: "회독 수는 PATCH /goals/{goal_id}로 변경합니다.",
            AdjustOption.INCREASE_TIME: "공부 시간은 요일별 시간 설정(08)에서 변경합니다.",
            AdjustOption.FOCUS_CHAPTERS: "아직 지원하지 않는 선택지입니다.",
        }[option]
        raise AppError(ErrorCode.VALIDATION_ERROR, fields={"option": guide})
    inputs = load_inputs(db, goal)
    return AdjustResult(
        option=option,
        feasibility=evaluate(goal, inputs, plan_tasks(db, plan, inputs.order), today),
        plan_change=None,
    )


# ---------- 11 오늘 ----------

def today_view(db: Session, goal: StudyGoal, *, today: date | None = None) -> TodayView:
    today = today or today_seoul()
    plan = require_plan(db, goal.id)
    inputs = load_inputs(db, goal)
    tasks = plan_tasks(db, plan, inputs.order)

    todays = [t for t in tasks if t.date == today]
    available = inputs.minutes_on(today)
    completed, total = core.progress_minutes(
        inputs.leaves, rounds=goal.target_rounds, mode=goal.round_mode, done=done_ranges(tasks)
    )
    upcoming = _next_planned(tasks, today)
    unrecorded = sum(1 for t in tasks if t.status == TaskStatus.PLANNED and t.date < today)

    return TodayView(
        date=today,
        d_day=(goal.exam_date - today).days,
        current_round=upcoming.round if upcoming else (max(t.round for t in tasks) if tasks else None),
        day_status=day_status(todays, available, past=False),
        available_minutes=available,
        tasks=[to_task(t, inputs.titles) for t in todays],
        completed_minutes=completed,
        total_minutes=total,
        progress_percent=completed * 100 // total if total else 0,
        unrecorded_count=unrecorded,
        feasibility=evaluate(goal, inputs, tasks, today),
        warnings=[WarningItem(
            code="UNRECORDED_TASKS", message=f"기록하지 않은 지난 학습이 {unrecorded}개 있어요.",
        )] if unrecorded else [],
    )


# ---------- 16 캘린더 ----------

def _percent(part: int, whole: int) -> int:
    return part * 100 // whole if whole else 0


def calendar_month(
    db: Session, goal: StudyGoal, year: int, month: int, *, today: date | None = None
) -> CalendarMonth:
    """그 달의 날짜별 상태. 여러 task는 day_status 규칙으로 합친다 (R2·R3·R5)."""
    today = today or today_seoul()
    plan = require_plan(db, goal.id)
    inputs = load_inputs(db, goal)
    by_day: dict[date, list[StudyTask]] = defaultdict(list)
    for t in plan_tasks(db, plan, inputs.order):
        if t.date.year == year and t.date.month == month:
            by_day[t.date].append(t)

    days = []
    for n in range(1, calendar.monthrange(year, month)[1] + 1):
        d = date(year, month, n)
        tasks = by_day.get(d, [])
        available = inputs.minutes_on(d)
        days.append(CalendarDay(
            date=d,
            day_status=day_status(tasks, available, past=d < today),
            available_minutes=available,
            planned_minutes=sum(
                t.estimated_minutes for t in tasks if t.status != TaskStatus.SKIPPED
            ),
            task_count=len(tasks),
        ))
    return CalendarMonth(month=f"{year:04d}-{month:02d}", days=days)


def day_view(db: Session, goal: StudyGoal, d: date, *, today: date | None = None) -> DayView:
    today = today or today_seoul()
    plan = require_plan(db, goal.id)
    inputs = load_inputs(db, goal)
    tasks = [t for t in plan_tasks(db, plan, inputs.order) if t.date == d]
    available = inputs.minutes_on(d)
    return DayView(
        date=d,
        day_status=day_status(tasks, available, past=d < today),
        available_minutes=available,
        tasks=[to_task(t, inputs.titles) for t in tasks],
    )


# ---------- 19 학습 현황 ----------

def stats(db: Session, goal: StudyGoal, *, today: date | None = None) -> Stats:
    today = today or today_seoul()
    plan = require_plan(db, goal.id)
    inputs = load_inputs(db, goal)
    tasks = plan_tasks(db, plan, inputs.order)
    done = done_ranges(tasks)

    rounds = core.round_progress(
        inputs.leaves, rounds=goal.target_rounds, mode=goal.round_mode, done=done
    )
    completed = sum(c for _, c, _ in rounds)
    total = sum(t for _, _, t in rounds)

    week_start = today - timedelta(days=today.weekday())
    by_day: dict[date, list[StudyTask]] = defaultdict(list)
    for t in tasks:
        if week_start <= t.date <= today:
            by_day[t.date].append(t)
    study = {d: ts for d, ts in by_day.items() if inputs.minutes_on(d) > 0}  # R3
    done_days = sum(
        1 for d, ts in study.items()
        if day_status(ts, inputs.minutes_on(d), past=d < today) == DayStatus.DONE
    )

    f = evaluate(goal, inputs, tasks, today)
    return Stats(
        d_day=(goal.exam_date - today).days,
        target_rounds=goal.target_rounds,
        completed_minutes=completed,
        total_minutes=total,
        progress_percent=_percent(completed, total),
        rounds=[
            RoundProgress(round=r, completed_minutes=c, total_minutes=t,
                          progress_percent=_percent(c, t))
            for r, c, t in rounds
        ],
        week=WeekProgress(
            start_date=week_start, end_date=week_start + timedelta(days=6),
            study_days=len(study), done_days=done_days,
            completion_percent=_percent(done_days, len(study)),
        ),
        remaining_minutes=total - completed,
        available_minutes=f.available_minutes,
        feasibility=f,
    )
