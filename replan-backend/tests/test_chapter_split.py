"""계획이 생긴 뒤 단원을 하위 단원으로 쪼개도(A의 23 단원 추가) 완료한 페이지를 다시 배정하지 않는다.

spec 계획: 10/29 SELECT 91~115 · 10/30 JOIN 116~140 · 10/31 GROUP BY 141~150 · 11/01 151~160
"""
from datetime import date

import pytest
from sqlalchemy import select

from app.engine import service
from app.models import Chapter, StudyTask
from app.models.enums import ChangeReason, Difficulty, StudyType, TaskStatus
from tests.factories import auth, create_spec_plan, seed_spec_goal

D29, D30, D31 = date(2026, 10, 29), date(2026, 10, 30), date(2026, 10, 31)
SELECT_PAGES = set(range(91, 116))


@pytest.fixture
def set_today(monkeypatch):
    def _set(d: date):
        monkeypatch.setattr("app.engine.service.today_seoul", lambda: d)
    _set(D29)
    return _set


@pytest.fixture
def spec(db, set_today):
    goal = seed_spec_goal(db)
    tasks = create_spec_plan(db, goal)
    return goal, tasks, auth(goal.user_id)


def _split_select(db):
    """SELECT문(91~115) 아래에 하위 단원을 추가한다 → SELECT문은 배분 단위에서 빠진다."""
    db.expire_all()  # API가 다른 세션에서 바꾼 task 상태를 다시 읽는다
    select_ch = db.scalar(select(Chapter).where(Chapter.title == "SELECT문"))
    for i, (title, s, e) in enumerate([("기본", 91, 105), ("심화", 106, 115)], start=1):
        db.add(Chapter(book_id=select_ch.book_id, parent=select_ch, order=i, title=title,
                       start_page=s, end_page=e, study_type=StudyType.MIXED,
                       difficulty=Difficulty.NORMAL, estimated_minutes=60))
    db.flush()


def _future_pages(db, from_date):
    db.expire_all()
    pages = []
    for t in db.scalars(select(StudyTask).where(
        StudyTask.status == TaskStatus.PLANNED, StudyTask.date >= from_date, StudyTask.round == 1,
    )):
        pages += range(t.start_page, t.end_page + 1)
    return pages


def test_split_after_done_keeps_done_pages(client, db, spec, set_today):
    goal, tasks, h = spec
    client.post(f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h, json={"actual_minutes": 120})
    set_today(D30)
    _split_select(db)
    service.recalculate(db, goal.id, D30, ChangeReason.GOAL_CHANGE)
    db.commit()
    future = _future_pages(db, D30)
    assert not SELECT_PAGES & set(future)
    assert len(future) == len(set(future))
    body = client.get(f"/goals/{goal.id}/stats", headers=h).json()
    assert body["completed_minutes"] == 120


def test_late_complete_after_split_removes_duplicates(client, db, spec, set_today):
    """10/29 미기록 → 쪼갠 뒤 재계산으로 91~115가 하위 단원에 다시 배정 → 늦게 완료 입력."""
    goal, tasks, h = spec
    set_today(D31)
    _split_select(db)
    service.recalculate(db, goal.id, D31, ChangeReason.GOAL_CHANGE)
    db.commit()
    assert SELECT_PAGES & set(_future_pages(db, D31))

    body = client.post(f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h,
                       json={"actual_minutes": 120}).json()
    assert body["plan_change"] is not None
    future = _future_pages(db, D31)
    assert not SELECT_PAGES & set(future)
    assert len(future) == len(set(future))
