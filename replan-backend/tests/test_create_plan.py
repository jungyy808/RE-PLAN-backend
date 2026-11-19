"""5단계: create_plan 실제 구현 + 10번 API (POST/GET /goals/{goal_id}/plan)."""
from collections import defaultdict
from datetime import date, datetime  # noqa: F401

import pytest

from app.core.errors import AppError, ErrorCode
from app.engine import service
from app.models import Chapter, StudyPlan, StudyTask, User
from app.models.enums import TaskStatus
from tests.factories import auth
from tests.factories import seed_sqld_goal as seed_goal

TODAY = date(2026, 10, 29)


# ---------- 서비스 ----------

def test_create_plan_saves_tasks_and_preview(db):
    goal = seed_goal(db)
    plan = service.create_plan(db, goal.id, today=TODAY)
    db.commit()

    assert plan.version == 1
    assert [(r.round, r.label) for r in plan.rounds] == [(1, "1회독"), (2, "2회독"), (3, "3회독")]
    assert plan.rounds[0].start_date == TODAY
    assert plan.rounds[-1].end_date <= date(2026, 12, 9)
    assert (plan.final_review.start_date, plan.final_review.end_date) == (
        date(2026, 12, 10), date(2026, 12, 11)
    )
    assert plan.first_task.chapter_title == "데이터 모델링의 이해 > 데이터 모델의 이해"
    assert (plan.first_task.date, plan.first_task.round, plan.first_task.start_page) == (
        TODAY, 1, 1
    )
    assert plan.first_task.status == TaskStatus.PLANNED
    assert plan.first_task.completed_page is None
    assert plan.feasibility.achievable

    tasks = db.query(StudyTask).all()
    assert tasks and all(t.status == TaskStatus.PLANNED for t in tasks)
    # 하위 단원이 있는 대단원은 배분하지 않는다. 하위 없는 대단원(기출 모의고사)은 leaf라서 배분
    with_children = {c.parent_id for c in db.query(Chapter) if c.parent_id is not None}
    assigned_ids = {t.chapter_id for t in tasks}
    assert not assigned_ids & with_children
    mock_exam = db.query(Chapter).filter_by(title="기출 모의고사").one()
    assert mock_exam.id in assigned_ids
    assert not any(t.date == date(2026, 11, 5) for t in tasks)  # 예외 0분 날
    used = defaultdict(int)
    for t in tasks:
        used[t.date] += t.estimated_minutes
    for d, m in used.items():
        assert m <= (240 if d.weekday() >= 5 else 90)


def test_create_plan_without_chapters_is_no_chapters(db):
    goal = seed_goal(db, chapters=False)
    with pytest.raises(AppError) as e:
        service.create_plan(db, goal.id, today=TODAY)
    assert e.value.code == ErrorCode.NO_CHAPTERS
    assert db.query(StudyPlan).count() == 0


def test_create_plan_twice_does_not_duplicate(db):
    goal = seed_goal(db)
    service.create_plan(db, goal.id, today=TODAY)
    count = db.query(StudyTask).count()
    again = service.create_plan(db, goal.id, today=TODAY)
    assert again.version == 1
    assert db.query(StudyTask).count() == count
    assert db.query(StudyPlan).count() == 1


def test_create_plan_starts_today_when_goal_started_earlier(db):
    goal = seed_goal(db)
    plan = service.create_plan(db, goal.id, today=date(2026, 11, 10))
    assert plan.rounds[0].start_date == date(2026, 11, 10)
    assert min(t.date for t in db.query(StudyTask)) == date(2026, 11, 10)


def test_create_plan_reports_shortage(db):
    goal = seed_goal(db, weekday_minutes=10, weekend_minutes=10)
    plan = service.create_plan(db, goal.id, today=TODAY)
    f = plan.feasibility
    assert not f.achievable
    assert f.shortage_minutes == f.remaining_minutes - f.available_minutes > 0


# ---------- API ----------

@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr("app.engine.service.today_seoul", lambda: TODAY)


def test_api_post_then_get_plan(client, db, today):
    goal = seed_goal(db)
    h = auth(goal.user_id)

    assert client.get(f"/goals/{goal.id}/plan", headers=h).status_code == 404

    r = client.post(f"/goals/{goal.id}/plan", headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body) == {"version", "rounds", "final_review", "first_task", "feasibility"}
    assert body["version"] == 1
    assert body["final_review"] == {"start_date": "2026-12-10", "end_date": "2026-12-11"}
    assert set(body["first_task"]) == {
        "id", "date", "round", "chapter_id", "chapter_title", "start_page", "end_page",
        "estimated_minutes", "status", "completed_page",
    }
    assert body["first_task"]["date"] == "2026-10-29"
    assert body["first_task"]["completed_page"] is None  # 값이 없어도 키는 null로

    r2 = client.get(f"/goals/{goal.id}/plan", headers=h)
    assert r2.status_code == 200
    assert r2.json() == body


def test_api_no_chapters_is_409(client, db, today):
    goal = seed_goal(db, chapters=False)
    r = client.post(f"/goals/{goal.id}/plan", headers=auth(goal.user_id))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "NO_CHAPTERS"


def test_api_other_users_goal_is_404(client, db, today):
    goal = seed_goal(db)
    other = User(email="other@test.com", password_hash="x", terms_agreed_at=datetime.now())
    db.add(other)
    db.commit()
    r = client.post(f"/goals/{goal.id}/plan", headers=auth(other.id))
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_api_requires_login(client, db, today):
    goal = seed_goal(db)
    r = client.post(f"/goals/{goal.id}/plan")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"
