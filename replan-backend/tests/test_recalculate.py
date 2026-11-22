"""recalculate_plan (DB) — R6·R8·R12."""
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
from tests.factories import create_spec_plan, seed_spec_goal

D29, D30, D31, N01 = date(2026, 10, 29), date(2026, 10, 30), date(2026, 10, 31), date(2026, 11, 1)


@pytest.fixture
def set_today(monkeypatch):
    def _set(d: date):
        monkeypatch.setattr("app.engine.service.today_seoul", lambda: d)
    return _set


def _seed_partial(db):
    """기획서 예시: 10/29 SELECT문 91~115p(120분) → 100p까지 완료(PARTIAL)."""
    user = User(email="r@test.com", password_hash="x", terms_agreed_at=datetime.now())
    goal = StudyGoal(
        user=user, exam_name="SQLD", exam_date=date(2026, 12, 12), start_date=D29,
        target_rounds=1,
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
        plan=plan, date=D29, round=1, chapter_id=ch.id,
        start_page=91, end_page=115, estimated_minutes=120,
        status=TaskStatus.PARTIAL, completed_page=100,
    )
    db.add_all([plan, task])
    db.flush()
    db.add(StudyLog(
        plan_id=plan.id, task_id=task.id, study_date=task.date, round=1, chapter_id=ch.id,
        start_page=91, completed_page=100, actual_minutes=50,
    ))
    db.commit()
    return goal, plan, task, ch


def _pages(tasks):
    return [(t.round, t.chapter_id, p) for t in tasks for p in range(t.start_page, t.end_page + 1)]


def test_recalculate_keeps_done_and_logs_and_reallocates_rest(db, set_today):
    set_today(D30)
    goal, plan, task, ch = _seed_partial(db)

    change = recalculate_plan(db, goal.id, D30, ChangeReason.PARTIAL)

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
    assert all(t.date >= D30 for t in new)

    # version +1, 이력 저장, preserved에 완료 범위
    assert db.get(StudyPlan, plan.id).version == 2
    assert change.version == 2
    assert [(p.round, p.start_page, p.end_page) for p in change.preserved] == [(1, 91, 100)]
    log = db.query(PlanChangeLog).filter_by(plan_id=plan.id, version=2).one()
    assert log.payload["reason"] == "PARTIAL"
    assert log.payload == change.model_dump(mode="json")


def test_recalculate_without_plan_is_none(db, set_today):
    set_today(D29)
    goal = seed_spec_goal(db)
    assert recalculate_plan(db, goal.id, D29, ChangeReason.DAY_TIME_CHANGE) is None


def test_recalculate_from_today_counts_minutes_already_done(db, set_today):
    """오늘 이미 끝낸 분량만큼 오늘 가능 시간에서 빼고 배분한다 (R4)."""
    set_today(D29)
    goal = seed_spec_goal(db)
    tasks = create_spec_plan(db, goal)
    done = tasks[(D29, 91)]
    done.status = TaskStatus.DONE
    db.commit()

    recalculate_plan(db, goal.id, D29, ChangeReason.ADJUST)

    on_29 = db.query(StudyTask).filter(StudyTask.date == D29).all()
    assert [t.id for t in on_29] == [done.id]  # 120분 다 썼으니 추가 배정 없음


def test_recalculate_future_from_date_keeps_earlier_tasks(db, set_today):
    """17: 11/01만 바뀌어도 오늘~10/31 task는 그대로, 페이지 중복 없음."""
    set_today(D29)
    goal = seed_spec_goal(db)
    before = create_spec_plan(db, goal)

    change = recalculate_plan(db, goal.id, D31, ChangeReason.DAY_TIME_CHANGE)

    tasks = db.query(StudyTask).all()
    assert {t.id for t in tasks if t.date < D31} == {
        before[(D29, 91)].id, before[(D30, 116)].id
    }
    pages = _pages(tasks)
    assert len(pages) == len(set(pages))
    assert change.changes == []  # 다시 짜도 같은 결과면 바뀐 날짜 없음
    assert change.version == 2


def test_recalculate_reassigns_past_unrecorded_pages(db, set_today):
    """날짜가 지났는데 기록이 없는 task: 원래 task는 남기고(UNRECORDED로 표시) 그 페이지는 다시 배정."""
    set_today(D30)
    goal = seed_spec_goal(db)
    before = create_spec_plan(db, goal, today=D29)
    old = before[(D29, 91)]

    recalculate_plan(db, goal.id, D30, ChangeReason.ADJUST)

    assert db.get(StudyTask, old.id).status == TaskStatus.PLANNED
    future = db.query(StudyTask).filter(StudyTask.date >= D30).order_by(StudyTask.date).all()
    assert (future[0].chapter_id, future[0].start_page) == (old.chapter_id, 91)


def test_recalculate_never_touches_past_dates(db, set_today):
    set_today(D30)
    goal = seed_spec_goal(db)
    before = create_spec_plan(db, goal, today=D29)

    change = recalculate_plan(db, goal.id, D29, ChangeReason.ADJUST)  # 지난 날짜를 넘겨도

    assert change.from_date == D30
    assert db.get(StudyTask, before[(D29, 91)].id) is not None
