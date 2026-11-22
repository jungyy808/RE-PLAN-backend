"""7단계: 18 목표 조정 제안 (축소).

- GET /goals/{id}/feasibility: 달성 불가 사유·부족 시간·선택지 4개
- POST /goals/{id}/adjust: B는 '현재 목표 유지'만 처리 (목표·계획 변경 없음, plan_change=null)
- '회독 수 줄이기'는 A의 20번 PATCH /goals/{id}가 처리 → 여기서는 추천 회독 수만 알려준다

SQLD 목차·3회독 STRATEGIC 기준 (probe 결과):
  평일 90/주말 240 → 3회독 가능
  평일 45/주말 120 → 1회독만 가능
  평일 30/주말 60  → 1회독도 불가
"""
from datetime import date

import pytest

from app.models import PlanChangeLog, StudyGoal, StudyPlan, StudyTask
from tests.factories import auth, seed_sqld_goal

START = date(2026, 10, 29)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("app.engine.service.today_seoul", lambda: START)


def _goal_with_plan(client, db, weekday, weekend):
    goal = seed_sqld_goal(db, weekday_minutes=weekday, weekend_minutes=weekend)
    h = auth(goal.user_id)
    assert client.post(f"/goals/{goal.id}/plan", headers=h).status_code == 201
    return goal, h


def _options(body):
    return {o["option"]: o for o in body["options"]}


def test_feasibility_achievable_has_no_options(client, db):
    goal, h = _goal_with_plan(client, db, 90, 240)
    body = client.get(f"/goals/{goal.id}/feasibility", headers=h).json()
    assert body["feasibility"]["achievable"] is True
    assert body["reason"] is None
    assert body["target_rounds"] == 3
    assert body["options"] == []


def test_feasibility_short_suggests_fewer_rounds(client, db):
    goal, h = _goal_with_plan(client, db, 45, 120)
    body = client.get(f"/goals/{goal.id}/feasibility", headers=h).json()
    f = body["feasibility"]
    assert f["achievable"] is False and f["shortage_minutes"] > 0
    assert str(f["shortage_minutes"]) in body["reason"]
    assert [o["option"] for o in body["options"]] == [
        "INCREASE_TIME", "REDUCE_ROUNDS", "FOCUS_CHAPTERS", "KEEP_GOAL",
    ]
    opts = _options(body)
    assert opts["REDUCE_ROUNDS"]["available"] is True
    assert opts["REDUCE_ROUNDS"]["suggested_target_rounds"] == 1
    assert opts["INCREASE_TIME"]["available"] is True
    assert opts["FOCUS_CHAPTERS"]["available"] is False  # 시연 범위 밖
    assert opts["KEEP_GOAL"]["available"] is True
    assert all(o["label"] for o in body["options"])


def test_feasibility_even_one_round_short(client, db):
    goal, h = _goal_with_plan(client, db, 30, 60)
    opts = _options(client.get(f"/goals/{goal.id}/feasibility", headers=h).json())
    assert opts["REDUCE_ROUNDS"]["available"] is False
    assert opts["REDUCE_ROUNDS"]["suggested_target_rounds"] is None


def test_feasibility_requires_plan_and_ownership(client, db):
    goal = seed_sqld_goal(db)
    h = auth(goal.user_id)
    assert client.get(f"/goals/{goal.id}/feasibility", headers=h).status_code == 404
    other = seed_sqld_goal(db, email="o@test.com")
    assert client.get(f"/goals/{goal.id}/feasibility", headers=auth(other.user_id)).status_code == 404


def test_adjust_keep_goal_changes_nothing(client, db):
    goal, h = _goal_with_plan(client, db, 45, 120)
    before = sorted((t.date, t.round, t.start_page) for t in db.query(StudyTask))
    res = client.post(f"/goals/{goal.id}/adjust", headers=h, json={"option": "KEEP_GOAL"})
    assert res.status_code == 200
    body = res.json()
    assert body["option"] == "KEEP_GOAL"
    assert body["plan_change"] is None
    assert body["feasibility"]["achievable"] is False

    db.expire_all()
    assert db.get(StudyGoal, goal.id).target_rounds == 3
    assert db.query(StudyPlan).one().version == 1
    assert db.query(PlanChangeLog).count() == 0
    assert sorted((t.date, t.round, t.start_page) for t in db.query(StudyTask)) == before


@pytest.mark.parametrize("option", ["REDUCE_ROUNDS", "INCREASE_TIME", "FOCUS_CHAPTERS"])
def test_adjust_other_options_are_rejected(client, db, option):
    """회독 수는 PATCH /goals/{id}(20), 시간은 08 화면에서 바꾼다."""
    goal, h = _goal_with_plan(client, db, 45, 120)
    res = client.post(f"/goals/{goal.id}/adjust", headers=h, json={"option": option})
    assert res.status_code == 422
    err = res.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and "option" in err["fields"]


def test_adjust_unknown_option_is_validation_error(client, db):
    goal, h = _goal_with_plan(client, db, 45, 120)
    res = client.post(f"/goals/{goal.id}/adjust", headers=h, json={"option": "NOPE"})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_adjust_requires_plan(client, db):
    goal = seed_sqld_goal(db)
    res = client.post(f"/goals/{goal.id}/adjust", headers=auth(goal.user_id),
                      json={"option": "KEEP_GOAL"})
    assert res.status_code == 404
