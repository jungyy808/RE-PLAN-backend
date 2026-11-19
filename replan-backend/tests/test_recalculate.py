"""recalculate_plan (DB) — R6·R8. 6단계에서 구현하면 xfail을 뗀다."""
from datetime import date, datetime

import pytest

from app.engine import recalculate_plan
from app.models import (
    Book,
    Chapter,
    GoalAvailability,
    PlanChangeLog,
    StudyGoal,
    StudyLog,
    StudyPlan,
    StudyTask,
    User,
)
from app.models.enums import ChangeReason, Difficulty, StudyType, TaskStatus, Weekday


def _seed_partial(db):
    """기획서 예시: 10/29 SELECT문 91~115p(120분) → 100p까지 완료(PARTIAL)."""
    user = User(email="r@test.com", password_hash="x", terms_agreed_at=datetime.now())
    goal = StudyGoal(
        user=user, exam_name="SQLD", exam_date=date(2026, 12, 12), start_date=date(2026, 10, 29)
    )
    goal.book = Book(title="SQLD", last_page=300)
    goal.availability = [GoalAvailability(weekday=d, available_minutes=120) for d in Weekday]
    ch = Chapter(
        book=goal.book, order=1, title="SELECT문", start_page=91, end_page=115,
        study_type=StudyType.MIXED, difficulty=Difficulty.NORMAL, estimated_minutes=120,
    )
    db.add_all([goal, ch])
    db.flush()
    plan = StudyPlan(goal_id=goal.id, version=1)
    task = StudyTask(
        plan=plan, date=date(2026, 10, 29), round=1, chapter_id=ch.id,
        start_page=91, end_page=115, estimated_minutes=120,
        status=TaskStatus.PARTIAL, completed_page=100,
    )
    db.add_all([plan, task])
    db.flush()
    db.add(StudyLog(
        plan_id=plan.id, task_id=task.id, study_date=task.date, round=1, chapter_id=ch.id,
        start_page=91, completed_page=100, actual_minutes=50,
    ))
    goal.target_rounds = 1
    db.commit()
    return goal, plan, task, ch


@pytest.mark.xfail(reason="6단계에서 recalculate_plan 실제 구현", strict=True)
def test_recalculate_keeps_done_and_logs_and_reallocates_rest(db):
    goal, plan, task, ch = _seed_partial(db)

    change = recalculate_plan(db, goal.id, date(2026, 10, 30), ChangeReason.PARTIAL)

    # 기록한 task와 log는 그대로 (R6)
    kept = db.get(StudyTask, task.id)
    assert (kept.status, kept.start_page, kept.end_page, kept.completed_page) == (
        TaskStatus.PARTIAL, 91, 115, 100
    )
    assert db.query(StudyLog).count() == 1

    # 남은 101~115p만 10/30 이후로 다시 배정
    new = (
        db.query(StudyTask)
        .filter(StudyTask.status == TaskStatus.PLANNED)
        .order_by(StudyTask.date, StudyTask.start_page)
        .all()
    )
    pages = [p for t in new for p in range(t.start_page, t.end_page + 1)]
    assert pages == list(range(101, 116))
    assert all(t.date >= date(2026, 10, 30) for t in new)

    # version +1, 이력 저장, preserved에 완료 범위
    assert db.get(StudyPlan, plan.id).version == 2
    assert change.version == 2
    assert [(p.round, p.start_page, p.end_page) for p in change.preserved] == [(1, 91, 100)]
    log = db.query(PlanChangeLog).filter_by(plan_id=plan.id, version=2).one()
    assert log.payload["reason"] == "PARTIAL"
