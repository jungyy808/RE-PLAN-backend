"""B 2단계: 계획 테이블 4개 + 임시 create_plan / recalculate_plan."""
from datetime import date, datetime

import pytest
from pydantic import ValidationError

from app.core.errors import AppError, ErrorCode
from app.engine import create_plan, recalculate_plan
from app.models import (
    Book,
    Chapter,
    PlanChangeLog,
    StudyGoal,
    StudyLog,
    StudyPlan,
    StudyTask,
    User,
)
from app.models.enums import ChangeReason, Difficulty, StudyType, TaskStatus
from app.schemas.plan import PlanChange, ProgressRecordIn


def _seed(db) -> tuple[StudyGoal, Chapter]:
    user = User(email="b@test.com", password_hash="x", terms_agreed_at=datetime.now())
    goal = StudyGoal(
        user=user, exam_name="SQLD", exam_date=date(2026, 12, 12), start_date=date(2026, 10, 29)
    )
    goal.book = Book(title="SQLD", last_page=300)
    ch = Chapter(
        book=goal.book, order=1, title="SELECT문", start_page=91, end_page=115,
        study_type=StudyType.MIXED, difficulty=Difficulty.NORMAL, estimated_minutes=120,
    )
    db.add_all([goal, ch])
    db.commit()
    return goal, ch


def test_plan_tables_roundtrip(db):
    goal, ch = _seed(db)
    plan = StudyPlan(goal_id=goal.id)
    task = StudyTask(
        plan=plan, date=date(2026, 10, 29), round=1, chapter_id=ch.id,
        start_page=91, end_page=115, estimated_minutes=120,
    )
    db.add_all([plan, task])
    db.flush()
    db.add(StudyLog(
        plan_id=plan.id, task=task, study_date=task.date, round=1, chapter_id=ch.id,
        start_page=91, completed_page=100, actual_minutes=50,
    ))
    db.add(PlanChangeLog(
        plan=plan, version=2, reason=ChangeReason.PARTIAL, from_date=date(2026, 10, 30),
        payload={"version": 2, "changes": []},
    ))
    db.commit()

    assert plan.version == 1
    assert task.status == TaskStatus.PLANNED and task.completed_page is None
    assert task.logs[0].completed_page == 100
    assert plan.change_logs[0].payload == {"version": 2, "changes": []}


def test_recalculate_without_plan_returns_none(db):
    goal, _ = _seed(db)
    assert recalculate_plan(db, goal.id, date(2026, 10, 30), ChangeReason.SKIP) is None


def test_recalculate_unknown_goal_is_not_found(db):
    with pytest.raises(AppError) as e:
        recalculate_plan(db, 999, date(2026, 10, 30), ChangeReason.SKIP)
    assert e.value.code == ErrorCode.NOT_FOUND


def test_create_plan_then_recalculate_stub(db):
    goal, _ = _seed(db)
    plan = create_plan(db, goal.id)  # 가능 시간을 등록하지 않아 task는 없음
    assert plan.version == 1
    assert plan.rounds == [] and plan.first_task is None
    # 같은 트랜잭션에서 다시 호출해도 행이 하나만 생긴다
    create_plan(db, goal.id)
    assert db.query(StudyPlan).filter_by(goal_id=goal.id).count() == 1

    change = recalculate_plan(db, goal.id, date(2026, 10, 30), ChangeReason.PARTIAL)
    assert isinstance(change, PlanChange)
    assert change.reason == ChangeReason.PARTIAL
    assert change.version == 2
    # 가능 시간을 등록하지 않았으므로 배정 0, 달성 불가로 판정
    assert change.changes == [] and not change.feasibility.achievable


def test_engine_does_not_commit(db):
    goal, _ = _seed(db)
    create_plan(db, goal.id)
    db.rollback()
    assert db.query(StudyPlan).count() == 0


def test_progress_request_schema():
    assert ProgressRecordIn(completed_page=100, actual_minutes=50).completed_page == 100
    with pytest.raises(ValidationError):
        ProgressRecordIn(completed_page=100, actual_minutes=-1)
