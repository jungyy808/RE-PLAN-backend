"""엔진 서비스 계층 — DB 읽기·쓰기 담당 (B). 배분 계산은 core의 순수 함수가 한다.

이 모듈은 commit하지 않는다 (flush만). commit은 라우터에서.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.core.time import today_seoul
from app.engine import core
from app.models import Chapter, StudyGoal, StudyPlan, StudyTask
from app.models.enums import TaskStatus, Weekday
from app.schemas.plan import DateSpan, Plan, RoundSpan, Task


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
    return sorted(
        tasks, key=lambda t: (t.date, t.round, order.get(t.chapter_id, 1 << 30), t.start_page)
    )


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


def study_calendar(goal: StudyGoal, inputs: GoalInputs, from_date: date) -> dict[date, int]:
    """from_date ~ 마지막 학습일 (시험 당일·최종 점검 제외). 비어 있을 수 있다."""
    return core.build_calendar(
        from_date, core.last_study_day(goal.start_date, goal.exam_date),
        inputs.weekly, inputs.exceptions,
    )


# ---------- 응답 변환 ----------

def to_task(t: StudyTask, titles: dict[int, str]) -> Task:
    return Task(
        id=t.id, date=t.date, round=t.round, chapter_id=t.chapter_id,
        chapter_title=titles.get(t.chapter_id, ""),
        start_page=t.start_page, end_page=t.end_page, estimated_minutes=t.estimated_minutes,
        status=t.status,
        completed_page=t.completed_page if t.status == TaskStatus.PARTIAL else None,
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
    first = next(
        (t for t in tasks if t.status == TaskStatus.PLANNED and t.date >= today), None
    )

    # feasibility는 '오늘부터 남은 분량'으로 매번 다시 판정한다 (저장하지 않음)
    from_date = max(goal.start_date, today)
    result = core.allocate(
        inputs.leaves, rounds=goal.target_rounds, mode=goal.round_mode,
        days=study_calendar(goal, inputs, from_date), done=done_ranges(tasks),
    )

    return Plan(
        version=plan.version,
        rounds=rounds,
        final_review=DateSpan(start_date=review[0], end_date=review[1]) if review else None,
        first_task=to_task(first, inputs.titles) if first else None,
        feasibility=result.feasibility,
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
        days=study_calendar(goal, inputs, from_date),
    )

    plan = StudyPlan(goal_id=goal.id, version=1)
    db.add(plan)
    db.flush()
    db.add_all(
        StudyTask(
            plan_id=plan.id, date=t.date, round=t.round, chapter_id=t.chapter_id,
            start_page=t.start_page, end_page=t.end_page, estimated_minutes=t.estimated_minutes,
        )
        for t in result.tasks
    )
    db.flush()
    return build_plan_view(db, goal, plan, inputs, today)


def get_plan_view(db: Session, goal: StudyGoal, *, today: date | None = None) -> Plan:
    plan = get_plan(db, goal.id)
    if plan is None:
        raise AppError(ErrorCode.NOT_FOUND)
    return build_plan_view(db, goal, plan, load_inputs(db, goal), today or today_seoul())
