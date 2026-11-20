"""7단계: 22 미진행 · 기록 정정.

계획 (factories.seed_spec_goal):
  10/29 SELECT 91~115(120) · 10/30 JOIN 116~140(120) · 10/31 GROUP BY 141~150(120) · 11/01 151~160(120)
"""
from datetime import date

import pytest

from app.engine import service
from app.models import StudyLog, StudyTask
from app.models.enums import ChangeReason, TaskStatus
from tests.factories import auth, create_spec_plan, seed_spec_goal

D29, D30, D31, N01 = date(2026, 10, 29), date(2026, 10, 30), date(2026, 10, 31), date(2026, 11, 1)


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


def _planned_pages(db, round_=1):
    """미래(=PLANNED) task가 덮는 (round, page) 집합."""
    db.expire_all()  # API가 다른 세션에서 바꾼 행을 다시 읽는다
    pages = []
    for t in db.query(StudyTask).filter_by(status=TaskStatus.PLANNED, round=round_):
        pages += [(t.date, p) for p in range(t.start_page, t.end_page + 1)]
    return pages


def test_unrecorded_empty_on_first_day(client, spec):
    goal, _, h = spec
    body = client.get(f"/goals/{goal.id}/unrecorded", headers=h).json()
    assert body == {"tasks": []}


def test_unrecorded_lists_past_planned_tasks_in_order(client, spec, set_today):
    goal, tasks, h = spec
    set_today(D31)
    body = client.get(f"/goals/{goal.id}/unrecorded", headers=h).json()
    got = [(t["date"], t["start_page"], t["end_page"], t["status"]) for t in body["tasks"]]
    assert got == [("2026-10-29", 91, 115, "PLANNED"), ("2026-10-30", 116, 140, "PLANNED")]
    assert body["tasks"][0]["chapter_title"] == "SQL 기본 > SELECT문"


def test_recorded_task_leaves_unrecorded_list(client, spec, set_today):
    goal, tasks, h = spec
    set_today(D31)
    client.post(f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h, json={"actual_minutes": 120})
    body = client.get(f"/goals/{goal.id}/unrecorded", headers=h).json()
    assert [t["start_page"] for t in body["tasks"]] == [116]


def test_unrecorded_requires_plan_and_ownership(client, db, spec):
    goal, _, _ = spec
    other = seed_spec_goal(db, email="o@test.com")  # 계획 없음
    assert client.get(f"/goals/{other.id}/unrecorded", headers=auth(other.user_id)).status_code == 404
    assert client.get(f"/goals/{goal.id}/unrecorded", headers=auth(other.user_id)).status_code == 404


def test_confirm_skip_on_past_task_reallocates_from_today(client, db, spec, set_today):
    """22 '미진행 확정': 10/29 task를 10/31에 skip → 91p부터 오늘 이후로 재배분."""
    goal, tasks, h = spec
    set_today(D31)
    body = client.post(f"/tasks/{tasks[(D29, 91)].id}/skip", headers=h).json()
    assert body["task"]["status"] == "SKIPPED"
    change = body["plan_change"]
    assert change["reason"] == "SKIP" and change["from_date"] == "2026-10-31"
    first = change["changes"][0]
    assert first["date"] == "2026-10-31" and first["after"][0]["start_page"] == 91
    db.expire_all()
    assert db.get(StudyTask, tasks[(D29, 91)].id).date == D29  # 지난 task는 그대로


def test_late_complete_after_reallocation_removes_duplicate_pages(client, db, spec, set_today):
    """지난 미기록 task의 페이지가 이미 재배분된 뒤 늦게 '완료'를 입력하면
    미래 task에서 그 페이지를 빼야 한다 (같은 페이지 중복 방지)."""
    goal, tasks, h = spec
    set_today(D31)
    service.recalculate(db, goal.id, D31, ChangeReason.DAY_TIME_CHANGE)  # 91~140이 10/31 이후로
    db.commit()
    assert any(p == 91 for _, p in _planned_pages(db))

    body = client.post(
        f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h, json={"actual_minutes": 120}
    ).json()
    assert body["task"]["status"] == "DONE"
    assert body["plan_change"] is not None
    future = [p for d, p in _planned_pages(db) if d >= D31]
    assert not set(range(91, 116)) & set(future)
    assert len(future) == len(set(future))
    assert db.query(StudyLog).one().study_date == D29  # 원래 날짜 기록 (R12)


def test_on_time_complete_still_skips_recalc(client, spec):
    """오늘 task를 계획대로 끝내면 여전히 재계산하지 않는다 (15)."""
    _, tasks, h = spec
    body = client.post(
        f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h, json={"actual_minutes": 120}
    ).json()
    assert body["plan_change"] is None


def test_late_progress_correction_partial(client, db, spec, set_today):
    """늦게 일부 진행 입력 → 남은 101~115가 오늘 이후로, 91~100은 preserved."""
    goal, tasks, h = spec
    set_today(D31)
    body = client.post(
        f"/tasks/{tasks[(D29, 91)].id}/progress", headers=h,
        json={"completed_page": 100, "actual_minutes": 50},
    ).json()
    change = body["plan_change"]
    assert change["preserved"] == [{"round": 1, "start_page": 91, "end_page": 100}]
    future = [p for d, p in _planned_pages(db) if d >= D31]
    assert 101 in future and 100 not in future
