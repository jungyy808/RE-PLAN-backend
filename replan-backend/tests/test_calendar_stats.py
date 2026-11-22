"""8단계: 16 캘린더 · 19 학습 현황 (P1).

spec 계획 (factories.seed_spec_goal, 1회독 FULL, 매일 120분):
  10/29(목) SELECT 91~115 · 10/30 JOIN 116~140 · 10/31 GROUP BY 141~150 · 11/01 151~160 · 11/02 시험
SQLD 계획 (seed_sqld_goal): 3회독 STRATEGIC, 11/05 예외 0분, 시험 12/12 → 최종 점검 12/10~11
"""
from datetime import date

import pytest

from app.engine.core import LeafChapter, DoneRange, round_progress
from app.models.enums import RoundMode
from tests.factories import auth, create_spec_plan, seed_spec_goal, seed_sqld_goal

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


@pytest.fixture
def sqld(client, db, set_today):
    goal = seed_sqld_goal(db)
    h = auth(goal.user_id)
    assert client.post(f"/goals/{goal.id}/plan", headers=h).status_code == 201
    return goal, h


def _days(body):
    return {d["date"]: d for d in body["days"]}


# ---------- 순수 함수: 회독별 진행 ----------

def test_round_progress_per_round():
    ch = [LeafChapter(1, "A", 1, 10, 100)]
    rows = round_progress(ch, rounds=3, mode=RoundMode.STRATEGIC,
                          done=[DoneRange(1, 1, 1, 5), DoneRange(2, 1, 1, 10)])
    assert rows == [(1, 50, 100), (2, 60, 60), (3, 0, 30)]


# ---------- 16 캘린더 ----------

def test_calendar_month_lists_every_day(client, spec):
    goal, _, h = spec
    body = client.get(f"/goals/{goal.id}/calendar", headers=h, params={"month": "2026-10"}).json()
    assert body["month"] == "2026-10"
    assert len(body["days"]) == 31
    assert body["days"][0]["date"] == "2026-10-01"
    d = _days(body)
    assert d["2026-10-29"] == {
        "date": "2026-10-29", "day_status": "PLANNED", "available_minutes": 120,
        "planned_minutes": 120, "task_count": 1,
    }
    assert d["2026-10-28"]["day_status"] is None and d["2026-10-28"]["task_count"] == 0


def test_calendar_statuses_after_records(client, spec, set_today):
    goal, tasks, h = spec
    client.post(f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h, json={"actual_minutes": 120})
    set_today(N01)  # 10/30, 10/31 기록 없음 → UNRECORDED
    d = _days(client.get(f"/goals/{goal.id}/calendar", headers=h,
                         params={"month": "2026-10"}).json())
    assert d["2026-10-29"]["day_status"] == "DONE"
    assert d["2026-10-30"]["day_status"] == "UNRECORDED"
    d11 = _days(client.get(f"/goals/{goal.id}/calendar", headers=h,
                           params={"month": "2026-11"}).json())
    assert d11["2026-11-01"]["day_status"] == "PLANNED"  # 오늘
    assert len(d11) == 30


def test_calendar_off_day_and_final_review(client, sqld):
    goal, h = sqld
    d = _days(client.get(f"/goals/{goal.id}/calendar", headers=h,
                         params={"month": "2026-11"}).json())
    assert d["2026-11-05"]["day_status"] == "OFF"
    assert d["2026-11-05"]["available_minutes"] == 0
    dec = _days(client.get(f"/goals/{goal.id}/calendar", headers=h,
                           params={"month": "2026-12"}).json())
    assert dec["2026-12-10"]["task_count"] == 0 and dec["2026-12-10"]["day_status"] is None


def test_calendar_defaults_to_this_month(client, spec):
    goal, _, h = spec
    assert client.get(f"/goals/{goal.id}/calendar", headers=h).json()["month"] == "2026-10"


@pytest.mark.parametrize("month", ["2026-13", "2026-1", "abc"])
def test_calendar_bad_month(client, spec, month):
    goal, _, h = spec
    res = client.get(f"/goals/{goal.id}/calendar", headers=h, params={"month": month})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_calendar_requires_plan_and_ownership(client, db, spec):
    goal, _, _ = spec
    other = seed_spec_goal(db, email="o@test.com")
    assert client.get(f"/goals/{other.id}/calendar", headers=auth(other.user_id)).status_code == 404
    assert client.get(f"/goals/{goal.id}/calendar", headers=auth(other.user_id)).status_code == 404


def test_day_detail(client, spec):
    goal, tasks, h = spec
    body = client.get(f"/goals/{goal.id}/days/2026-10-30", headers=h).json()
    assert body["date"] == "2026-10-30"
    assert body["day_status"] == "PLANNED"
    assert body["available_minutes"] == 120
    assert [(t["chapter_title"], t["start_page"], t["end_page"]) for t in body["tasks"]] == [
        ("SQL 기본 > JOIN", 116, 140)
    ]


def test_day_detail_empty_day(client, spec):
    goal, _, h = spec
    body = client.get(f"/goals/{goal.id}/days/2026-11-02", headers=h).json()
    assert body["tasks"] == [] and body["day_status"] is None


def test_day_detail_bad_date(client, spec):
    goal, _, h = spec
    res = client.get(f"/goals/{goal.id}/days/2026-02-30", headers=h)
    assert res.status_code == 422


# ---------- 19 학습 현황 ----------

def test_stats_initial(client, sqld):
    goal, h = sqld
    body = client.get(f"/goals/{goal.id}/stats", headers=h).json()
    assert body["d_day"] == (date(2026, 12, 12) - D29).days
    assert body["target_rounds"] == 3
    assert body["progress_percent"] == 0
    assert [(r["round"], r["completed_minutes"], r["total_minutes"], r["progress_percent"])
            for r in body["rounds"]] == [(1, 0, 1680, 0), (2, 0, 1008, 0), (3, 0, 504, 0)]
    assert body["remaining_minutes"] == 3192
    assert body["available_minutes"] == body["feasibility"]["available_minutes"] > 0
    assert body["week"]["start_date"] == "2026-10-26" and body["week"]["end_date"] == "2026-11-01"


def test_stats_after_progress(client, spec, set_today):
    goal, tasks, h = spec
    client.post(f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h, json={"actual_minutes": 120})
    set_today(N01)  # 이번 주 학습일: 10/29(완료) 10/30·10/31(미기록) 11/01(오늘, 예정)
    body = client.get(f"/goals/{goal.id}/stats", headers=h).json()
    assert body["completed_minutes"] == 120 and body["total_minutes"] == 480
    assert body["progress_percent"] == 25
    assert body["rounds"] == [
        {"round": 1, "completed_minutes": 120, "total_minutes": 480, "progress_percent": 25}
    ]
    assert body["remaining_minutes"] == 360
    week = body["week"]
    assert (week["study_days"], week["done_days"], week["completion_percent"]) == (4, 1, 25)


def test_stats_week_excludes_off_days(client, db, set_today):
    """학습 불가일(0분)은 주간 완료율 분모에서 뺀다 (R3)."""
    goal = seed_spec_goal(db, exceptions={D30: 0})
    tasks = create_spec_plan(db, goal)
    h = auth(goal.user_id)
    d29 = next(t for (d, _), t in tasks.items() if d == D29)
    client.post(f"/tasks/{d29.id}/complete", headers=h, json={"actual_minutes": d29.estimated_minutes})
    set_today(D31)
    week = client.get(f"/goals/{goal.id}/stats", headers=h).json()["week"]
    assert (week["study_days"], week["done_days"]) == (2, 1)  # 10/29, 10/31 (10/30 OFF 제외)


def test_stats_requires_plan(client, db, set_today):
    goal = seed_spec_goal(db)
    assert client.get(f"/goals/{goal.id}/stats", headers=auth(goal.user_id)).status_code == 404
