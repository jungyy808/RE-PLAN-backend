"""6단계: 11 오늘 · 12 task 상세/미진행 · 13 진도 기록 · 15 기록 완료.

계획은 factories.seed_spec_goal 참고:
  10/29 SELECT 91~115(120) · 10/30 JOIN 116~140(120) · 10/31 GROUP BY 141~150(120) · 11/01 151~160(120)
"""
from datetime import date

import pytest

from app.models import StudyLog, StudyPlan, StudyTask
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


def _items(day_change, side):
    return [(i["chapter_title"], i["start_page"], i["end_page"], i["estimated_minutes"])
            for i in day_change[side]]


# ---------- 13 진도 기록 (기획서 예시) ----------

def test_progress_partial_spec_example(client, db, spec):
    goal, tasks, h = spec
    select = tasks[(D29, 91)]

    r = client.post(f"/tasks/{select.id}/progress", headers=h,
                    json={"completed_page": 100, "actual_minutes": 50})
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["task"]["status"] == "PARTIAL"
    assert body["task"]["completed_page"] == 100
    assert body["task"]["chapter_title"] == "SQL 기본 > SELECT문"
    assert body["completed_range"] == {"start_page": 91, "end_page": 100}
    assert body["remaining_range"] == {"start_page": 101, "end_page": 115}

    pc = body["plan_change"]
    assert pc["version"] == 2
    assert pc["reason"] == "PARTIAL"
    assert pc["from_date"] == "2026-10-30"
    assert pc["preserved"] == [{"round": 1, "start_page": 91, "end_page": 100}]
    # 남은 432분 > 가능 360분(10/30~11/01) → 달성 불가, 72분 부족
    assert pc["feasibility"] == {
        "achievable": False, "remaining_minutes": 432,
        "available_minutes": 360, "shortage_minutes": 72,
    }
    changes = {c["date"]: c for c in pc["changes"]}
    assert list(changes) == ["2026-10-30", "2026-10-31", "2026-11-01"]  # 바뀐 날짜만
    assert _items(changes["2026-10-30"], "before") == [("SQL 기본 > JOIN", 116, 140, 120)]
    assert _items(changes["2026-10-30"], "after") == [
        ("SQL 기본 > SELECT문", 101, 115, 72),  # 101p부터 다시 배분
        ("SQL 기본 > JOIN", 116, 125, 48),
    ]
    assert _items(changes["2026-10-31"], "after") == [
        ("SQL 기본 > JOIN", 126, 140, 72),
        ("SQL 기본 > 함수와 GROUP BY", 141, 144, 48),
    ]

    # DB: 기록은 원래 날짜로, 91~100p는 다시 배정되지 않음
    log = db.query(StudyLog).one()
    assert (log.study_date, log.start_page, log.completed_page, log.actual_minutes) == (
        D29, 91, 100, 50
    )
    planned = db.query(StudyTask).filter(StudyTask.date >= D30).all()
    assert not any(t.chapter_id == select.chapter_id and t.start_page <= 100 for t in planned)


@pytest.mark.parametrize("page", [89, 116])
def test_progress_out_of_range(client, spec, page):
    _, tasks, h = spec
    r = client.post(f"/tasks/{tasks[(D29, 91)].id}/progress", headers=h,
                    json={"completed_page": page, "actual_minutes": 30})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "PAGE_OUT_OF_RANGE"
    assert "completed_page" in err["fields"]


def test_progress_to_end_is_done_without_recalc(client, db, spec):
    _, tasks, h = spec
    r = client.post(f"/tasks/{tasks[(D29, 91)].id}/progress", headers=h,
                    json={"completed_page": 115, "actual_minutes": 110})
    body = r.json()
    assert body["task"]["status"] == "DONE"
    assert body["task"]["completed_page"] is None
    assert body["remaining_range"] is None
    assert body["plan_change"] is None
    assert db.query(StudyPlan).one().version == 1


def test_progress_start_minus_one_is_skip(client, spec):
    _, tasks, h = spec
    r = client.post(f"/tasks/{tasks[(D29, 91)].id}/progress", headers=h,
                    json={"completed_page": 90, "actual_minutes": 0})
    body = r.json()
    assert body["task"]["status"] == "SKIPPED"
    assert body["completed_range"] is None
    assert body["remaining_range"] == {"start_page": 91, "end_page": 115}
    assert body["plan_change"]["reason"] == "SKIP"


# ---------- 12 task 상세 · 미진행 ----------

def test_task_detail(client, spec):
    _, tasks, h = spec
    r = client.get(f"/tasks/{tasks[(D29, 91)].id}", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["chapter_title"] == "SQL 기본 > SELECT문"
    assert body["day_available_minutes"] == 120


def test_skip_records_and_reallocates_from_91(client, db, spec):
    _, tasks, h = spec
    r = client.post(f"/tasks/{tasks[(D29, 91)].id}/skip", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["task"]["status"] == "SKIPPED"
    pc = body["plan_change"]
    assert (pc["reason"], pc["from_date"], pc["preserved"]) == ("SKIP", "2026-10-30", [])
    first = _items({c["date"]: c for c in pc["changes"]}["2026-10-30"], "after")[0]
    assert first[:2] == ("SQL 기본 > SELECT문", 91)  # 91p부터 남은 기간에 재배분
    log = db.query(StudyLog).one()
    assert (log.completed_page, log.actual_minutes) == (90, 0)


# ---------- 15 기록 완료 ----------

def test_complete_marks_done_and_shows_next(client, db, spec):
    _, tasks, h = spec
    r = client.post(f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h,
                    json={"actual_minutes": 130})
    assert r.status_code == 200
    body = r.json()
    assert body["task"]["status"] == "DONE"
    assert body["completed_range"] == {"start_page": 91, "end_page": 115}
    assert body["plan_change"] is None  # 계획대로 → 재계산 없음
    assert body["next_task"]["chapter_title"] == "SQL 기본 > JOIN"
    assert body["next_task"]["date"] == "2026-10-30"
    assert db.query(StudyPlan).one().version == 1
    assert db.query(StudyLog).one().actual_minutes == 130


# ---------- 권한 ----------

def test_other_users_task_is_404(client, db, spec):
    _, tasks, _ = spec
    other = seed_spec_goal(db, email="other@test.com")
    r = client.post(f"/tasks/{tasks[(D29, 91)].id}/skip", headers=auth(other.user_id))
    assert r.status_code == 404
    assert client.get("/tasks/99999", headers=auth(other.user_id)).status_code == 404


# ---------- 11 오늘 ----------

def test_today(client, spec):
    goal, _, h = spec
    r = client.get(f"/goals/{goal.id}/today", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["date"] == "2026-10-29"
    assert body["d_day"] == 4
    assert body["current_round"] == 1
    assert body["day_status"] == "PLANNED"
    assert body["available_minutes"] == 120
    assert [(t["chapter_title"], t["start_page"]) for t in body["tasks"]] == [
        ("SQL 기본 > SELECT문", 91)
    ]
    assert (body["completed_minutes"], body["total_minutes"], body["progress_percent"]) == (
        0, 480, 0
    )
    assert body["unrecorded_count"] == 0
    assert body["warnings"] == []
    assert body["feasibility"]["achievable"] is True


def test_today_after_complete(client, spec):
    goal, tasks, h = spec
    client.post(f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h, json={"actual_minutes": 120})
    body = client.get(f"/goals/{goal.id}/today", headers=h).json()
    assert body["day_status"] == "DONE"
    assert (body["completed_minutes"], body["progress_percent"]) == (120, 25)


def test_today_off_day(client, db, set_today):
    goal = seed_spec_goal(db, exceptions={D30: 0})
    create_spec_plan(db, goal)
    set_today(D30)
    body = client.get(f"/goals/{goal.id}/today", headers=auth(goal.user_id)).json()
    assert body["day_status"] == "OFF"
    assert body["tasks"] == [] and body["available_minutes"] == 0


def test_today_reports_unrecorded(client, spec, set_today):
    goal, _, h = spec
    set_today(D31)
    body = client.get(f"/goals/{goal.id}/today", headers=h).json()
    assert body["unrecorded_count"] == 2  # 10/29, 10/30
    assert [w["code"] for w in body["warnings"]] == ["UNRECORDED_TASKS"]


def test_late_progress_saved_on_original_date(client, db, spec, set_today):
    _, tasks, h = spec
    set_today(D31)
    client.post(f"/tasks/{tasks[(D29, 91)].id}/complete", headers=h, json={"actual_minutes": 100})
    assert db.query(StudyLog).one().study_date == D29  # R12
