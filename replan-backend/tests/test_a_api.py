"""A 담당 API (01–09·17·20·21·23).

엔진(B)은 spy로 바꿔 끼워서 'A가 recalculate_plan을 언제·어떤 인자로 부르는지'와
'부를 때 저장한 값이 이미 보이는지(flush)'만 확인한다. 엔진 동작은 B 테스트 담당.
"""
from datetime import date

import pytest
from sqlalchemy import select

import app.engine
from app.core import time as clock
from app.core.errors import AppError, ErrorCode
from app.models import GoalAvailability, ScheduleException, StudyGoal, StudyPlan
from app.models.enums import ChangeReason
from app.schemas.plan import Feasibility, PlanChange

TODAY = date(2026, 11, 4)
WEEKLY = {"MON": 180, "TUE": 180, "WED": 180, "THU": 180, "FRI": 180, "SAT": 240, "SUN": 0}


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(clock, "today_seoul", lambda: TODAY)


@pytest.fixture
def recalc(monkeypatch, db):
    """recalculate_plan spy. calls에 (goal_id, from_date, reason, 그 순간 DB에 보이는 값) 기록."""

    class Spy:
        calls: list = []
        fail = False

        def __call__(self, session, goal_id, from_date, reason):
            seen = {
                "exceptions": {
                    e.date: e.available_minutes
                    for e in session.scalars(
                        select(ScheduleException).where(ScheduleException.goal_id == goal_id))
                },
                "weekly": {
                    a.weekday.value: a.available_minutes
                    for a in session.scalars(
                        select(GoalAvailability).where(GoalAvailability.goal_id == goal_id))
                },
                "rounds": session.get(StudyGoal, goal_id).target_rounds,
            }
            self.calls.append((goal_id, from_date, reason, seen))
            if self.fail:
                raise AppError(ErrorCode.RECALC_IN_PROGRESS)
            if session.scalar(select(StudyPlan.id).where(StudyPlan.goal_id == goal_id)) is None:
                return None
            return PlanChange(version=2, reason=reason, from_date=from_date,
                              feasibility=Feasibility(achievable=True, remaining_minutes=0,
                                                      available_minutes=0, shortage_minutes=0))

    spy = Spy()
    spy.calls = []
    monkeypatch.setattr(app.engine, "recalculate_plan", spy)
    return spy


def signup(client, email="a@test.com", password="password1") -> dict:
    r = client.post("/auth/signup", json={
        "email": email, "password": password, "password_confirm": password, "terms_agreed": True,
    })
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def make_goal(client, h, **over) -> dict:
    body = {"exam_name": "SQLD", "exam_date": "2026-12-12", "start_date": "2026-11-01",
            "book_title": "SQLD 실전문제", "book_last_page": 300, **over}
    r = client.post("/goals", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def add_plan(db, goal_id):
    db.add(StudyPlan(goal_id=goal_id, version=1))
    db.commit()


def ch(id, title, s, e, parent=None, order=1, minutes=60):
    return {"id": id, "parent_id": parent, "order": order, "title": title, "start_page": s,
            "end_page": e, "study_type": "MIXED", "difficulty": "NORMAL",
            "estimated_minutes": minutes}


# ---------------- 01 · 02 인증 ----------------

def test_signup_then_login_has_goal_flag(client):
    h = signup(client)
    r = client.post("/auth/login", json={"email": "A@Test.com", "password": "password1"})
    assert r.status_code == 200 and r.json()["has_goal"] is False and r.json()["token_type"] == "bearer"
    make_goal(client, h)
    assert client.post("/auth/login", json={"email": "a@test.com", "password": "password1"}
                       ).json()["has_goal"] is True


def test_signup_field_errors(client):
    r = client.post("/auth/signup", json={"email": "nope", "password": "short",
                                          "password_confirm": "x", "terms_agreed": False})
    err = r.json()["error"]
    assert r.status_code == 422 and err["code"] == "VALIDATION_ERROR"
    assert {"email", "password", "terms_agreed"} <= set(err["fields"])


def test_signup_duplicate_email(client):
    signup(client)
    r = client.post("/auth/signup", json={"email": "A@test.com", "password": "password1",
                                          "password_confirm": "password1", "terms_agreed": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_TAKEN"


@pytest.mark.parametrize("email,pw", [("a@test.com", "wrongpass"), ("none@test.com", "password1")])
def test_login_same_error_for_unknown_and_wrong(client, email, pw):
    signup(client)
    r = client.post("/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 401 and r.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_requires_token(client):
    r = client.get("/goals")
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"
    r = client.get("/goals", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401


# ---------------- 03 · 04 · 07 · 20 목표 ----------------

def test_create_and_list_goal(client):
    h = signup(client)
    assert client.get("/goals", headers=h).json() == []
    ids = make_goal(client, h)
    goals = client.get("/goals", headers=h).json()
    assert goals[0]["id"] == ids["goal_id"] and goals[0]["book"]["id"] == ids["book_id"]
    assert goals[0]["target_rounds"] == 3 and goals[0]["round_mode"] == "STRATEGIC"


def test_create_goal_exam_before_start(client):
    h = signup(client)
    r = client.post("/goals", headers=h, json={
        "exam_name": "X", "exam_date": "2026-11-01", "start_date": "2026-11-01",
        "book_title": "B", "book_last_page": 10})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_DATE_RANGE"
    assert "exam_date" in r.json()["error"]["fields"]


def test_other_users_goal_is_not_found(client):
    gid = make_goal(client, signup(client))["goal_id"]
    other = signup(client, "b@test.com")
    for method, url in [("get", f"/goals/{gid}"), ("patch", f"/goals/{gid}"),
                        ("get", f"/goals/{gid}/availability")]:
        r = getattr(client, method)(url, headers=other, **({"json": {}} if method == "patch" else {}))
        assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


def test_goal_detail(client):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]
    d = client.get(f"/goals/{gid}", headers=h).json()
    assert d["weekly"] is None and d["chapter_count"] == 0 and d["has_plan"] is False
    client.put(f"/goals/{gid}/availability", headers=h, json={"weekly": WEEKLY})
    assert client.get(f"/goals/{gid}", headers=h).json()["weekly"] == WEEKLY


def test_patch_goal_recalculates_from_today(client, recalc, db):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]

    r = client.patch(f"/goals/{gid}", headers=h, json={"target_rounds": 2, "round_mode": "FULL"})
    assert r.status_code == 200 and r.json()["goal"]["target_rounds"] == 2
    assert r.json()["plan_change"] is None  # 계획 전(07)
    goal_id, from_date, reason, seen = recalc.calls[-1]
    assert (goal_id, from_date, reason) == (gid, TODAY, ChangeReason.GOAL_CHANGE)
    assert seen["rounds"] == 2  # 엔진이 부를 때 이미 바뀐 값이 보임

    add_plan(db, gid)
    r = client.patch(f"/goals/{gid}", headers=h, json={"target_rounds": 1})
    assert r.json()["plan_change"]["reason"] == "GOAL_CHANGE"

    n = len(recalc.calls)
    client.patch(f"/goals/{gid}", headers=h, json={"target_rounds": 1})  # 같은 값
    assert len(recalc.calls) == n


@pytest.mark.parametrize("body,code", [
    ({"target_rounds": 6}, "VALIDATION_ERROR"),
    ({"target_rounds": 0}, "VALIDATION_ERROR"),
    ({"exam_date": "2026-10-01"}, "INVALID_DATE_RANGE"),  # 시작일 이전
    ({"exam_date": "2026-11-03"}, "INVALID_DATE_RANGE"),  # 오늘 이전
])
def test_patch_goal_rejects(client, recalc, body, code):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]
    r = client.patch(f"/goals/{gid}", headers=h, json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == code
    assert recalc.calls == []


def test_recalc_failure_rolls_back_save(client, recalc, db):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]
    recalc.fail = True
    r = client.patch(f"/goals/{gid}", headers=h, json={"target_rounds": 5})
    assert r.status_code == 409 and r.json()["error"]["code"] == "RECALC_IN_PROGRESS"
    recalc.fail = False
    assert client.get(f"/goals/{gid}", headers=h).json()["target_rounds"] == 3


# ---------------- 08 요일별 ----------------

def test_weekly_put_and_get(client, recalc):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]
    assert client.get(f"/goals/{gid}/availability", headers=h).json()["weekly"]["MON"] == 0

    r = client.put(f"/goals/{gid}/availability", headers=h, json={"weekly": WEEKLY})
    assert r.status_code == 200 and r.json()["warnings"] == [] and r.json()["plan_change"] is None
    assert recalc.calls[-1][1:3] == (TODAY, ChangeReason.GOAL_CHANGE)
    assert recalc.calls[-1][3]["weekly"]["SAT"] == 240
    assert client.get(f"/goals/{gid}/availability", headers=h).json()["weekly"] == WEEKLY

    n = len(recalc.calls)
    client.put(f"/goals/{gid}/availability", headers=h, json={"weekly": WEEKLY})
    assert len(recalc.calls) == n  # 안 바뀌면 재계산 안 함


@pytest.mark.parametrize("weekly", [{"MON": 60}, {**WEEKLY, "MON": -1}, {**WEEKLY, "MON": 1441}])
def test_weekly_rejects(client, weekly):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]
    r = client.put(f"/goals/{gid}/availability", headers=h, json={"weekly": weekly})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_weekly_all_zero_warns(client):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]
    r = client.put(f"/goals/{gid}/availability", headers=h,
                   json={"weekly": {d: 0 for d in WEEKLY}})
    assert r.status_code == 200 and r.json()["warnings"][0]["code"] == "ALL_DAYS_OFF"


# ---------------- 09 · 17 날짜별 ----------------

def test_exception_upsert_list_delete(client, recalc):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]
    client.put(f"/goals/{gid}/availability", headers=h, json={"weekly": WEEKLY})

    r = client.post(f"/goals/{gid}/exceptions", headers=h,
                    json={"date": "2026-11-10", "available_minutes": 0, "memo": "약속"})
    assert r.status_code == 200, r.text
    assert r.json()["exception"] == {"date": "2026-11-10", "available_minutes": 0, "memo": "약속"}
    goal_id, from_date, reason, seen = recalc.calls[-1]
    assert (from_date, reason) == (date(2026, 11, 10), ChangeReason.DAY_TIME_CHANGE)
    assert seen["exceptions"] == {date(2026, 11, 10): 0}  # flush 확인

    client.post(f"/goals/{gid}/exceptions", headers=h,
                json={"date": "2026-11-10", "available_minutes": 60})  # 덮어쓰기
    client.post(f"/goals/{gid}/exceptions", headers=h,
                json={"date": "2026-11-05", "available_minutes": 30})
    lst = client.get(f"/goals/{gid}/exceptions", headers=h).json()["exceptions"]
    assert [(e["date"], e["available_minutes"]) for e in lst] == [("2026-11-05", 30), ("2026-11-10", 60)]

    r = client.delete(f"/goals/{gid}/exceptions/2026-11-10", headers=h)
    assert r.status_code == 200 and r.json()["date"] == "2026-11-10"
    assert recalc.calls[-1][3]["exceptions"] == {date(2026, 11, 5): 30}
    assert client.delete(f"/goals/{gid}/exceptions/2026-11-10", headers=h).status_code == 404


def test_exception_put_17_returns_weekly_and_plan_change(client, recalc, db):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]
    client.put(f"/goals/{gid}/availability", headers=h, json={"weekly": WEEKLY})
    add_plan(db, gid)
    r = client.put(f"/goals/{gid}/exceptions/2026-11-04", headers=h,
                   json={"available_minutes": 0})  # 오늘은 변경 가능
    body = r.json()
    assert r.status_code == 200 and body["weekly"] == WEEKLY
    assert body["plan_change"]["reason"] == "DAY_TIME_CHANGE"
    assert body["plan_change"]["from_date"] == "2026-11-04"

    n = len(recalc.calls)
    client.put(f"/goals/{gid}/exceptions/2026-11-04", headers=h,
               json={"available_minutes": 0, "memo": "메모만"})
    assert len(recalc.calls) == n  # 메모만 바뀌면 재계산 안 함


@pytest.mark.parametrize("day,status,code", [
    ("2026-10-31", 422, "INVALID_DATE_RANGE"),  # 시작일 전
    ("2026-12-12", 422, "INVALID_DATE_RANGE"),  # 시험 당일
    ("2026-11-03", 409, "PAST_DATE_LOCKED"),    # 어제
])
def test_exception_date_rules(client, recalc, day, status, code):
    h = signup(client)
    gid = make_goal(client, h)["goal_id"]
    r = client.put(f"/goals/{gid}/exceptions/{day}", headers=h, json={"available_minutes": 0})
    assert r.status_code == status and r.json()["error"]["code"] == code
    r = client.post(f"/goals/{gid}/exceptions", headers=h,
                    json={"date": day, "available_minutes": 0})
    assert r.status_code == status
    assert recalc.calls == []


# ---------------- 05 · 21 목차 분석 ----------------

PNG = ("toc.png", b"\x89PNG fake", "image/png")


def test_analyze_returns_mock_and_saves_nothing(client):
    h = signup(client)
    bid = make_goal(client, h)["book_id"]
    r = client.post(f"/books/{bid}/toc/analyze", headers=h, files=[("images", PNG), ("images", PNG)])
    assert r.status_code == 200, r.text
    titles = [c["title"] for c in r.json()["chapters"]]
    assert "SELECT문" in titles and r.json()["failure_type"] is None
    assert client.get(f"/books/{bid}/chapters", headers=h).json()["chapters"] == []


def test_analyze_rejects_bad_files(client):
    h = signup(client)
    bid = make_goal(client, h)["book_id"]
    r = client.post(f"/books/{bid}/toc/analyze", headers=h,
                    files=[("images", ("a.pdf", b"%PDF", "application/pdf"))])
    assert r.status_code == 422 and "images" in r.json()["error"]["fields"]
    r = client.post(f"/books/{bid}/toc/analyze", headers=h, files=[("images", PNG)] * 11)
    assert r.status_code == 422


def test_analyze_in_progress(client, monkeypatch):
    from app.api.routes import chapters
    h = signup(client)
    bid = make_goal(client, h)["book_id"]
    monkeypatch.setattr(chapters, "_analyzing", {bid})
    r = client.post(f"/books/{bid}/toc/analyze", headers=h, files=[("images", PNG)])
    assert r.status_code == 409 and r.json()["error"]["code"] == "ANALYSIS_IN_PROGRESS"


def test_analyze_llm_failure_without_fallback(client, monkeypatch):
    from app.core.config import get_settings
    from app.llm import toc
    s = get_settings()
    monkeypatch.setattr(s, "llm_mock", False)
    monkeypatch.setattr(s, "llm_api_key", "k")
    monkeypatch.setattr(s, "llm_fallback_on_error", False)
    monkeypatch.setattr(toc, "_analyze_with_llm", lambda images: (_ for _ in ()).throw(TimeoutError()))
    h = signup(client)
    bid = make_goal(client, h)["book_id"]
    r = client.post(f"/books/{bid}/toc/analyze", headers=h, files=[("images", PNG)])
    assert r.status_code == 502 and r.json()["error"]["code"] == "TOC_ANALYSIS_FAILED"


# ---------------- 06 목차 확정 ----------------

def test_analysis_output_can_be_saved_as_is(client):
    """05 응답을 그대로 06에 보내면 저장돼야 한다 (같은 형식)."""
    h = signup(client)
    ids = make_goal(client, h, book_last_page=320)
    bid = ids["book_id"]
    analysis = client.post(f"/books/{bid}/toc/analyze", headers=h, files=[("images", PNG)]).json()
    r = client.put(f"/books/{bid}/chapters", headers=h, json={"chapters": analysis["chapters"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["chapter_count"] == 10  # 배분 단위 = 하위 단원 9개 + 하위 없는 "기출 모의고사"
    assert body["total_pages"] == 300
    assert body["warnings"][0]["code"] == "PAGE_GAP" and "301~320p" in body["warnings"][0]["message"]
    rows = body["chapters"]
    assert [c["title"] for c in rows[:3]] == ["데이터 모델링의 이해", "데이터 모델의 이해", "데이터 모델과 성능"]
    select_ = next(c for c in rows if c["title"] == "SELECT문")
    parent = next(c for c in rows if c["title"] == "SQL 기본")
    assert select_["parent_id"] == parent["id"] and select_["value_source"] == "AI"
    assert client.get(f"/goals/{ids['goal_id']}", headers=h).json()["chapter_count"] == 13

    # 다시 저장하면 전체 교체
    r = client.put(f"/books/{bid}/chapters", headers=h, json={"chapters": [ch(None, "전체", 1, 320)]})
    assert [c["title"] for c in r.json()["chapters"]] == ["전체"] and r.json()["warnings"] == []


@pytest.mark.parametrize("chapters,code,field", [
    ([ch(1, "A", 1, 100), ch(2, "B", 90, 200, order=2)], "PAGE_OVERLAP", "chapters.1.start_page"),
    ([ch(1, "A", 1, 301)], "PAGE_OUT_OF_RANGE", "chapters.0.end_page"),
    ([ch(1, "A", 1, 100), ch(2, "a1", 90, 120, parent=1)], "PAGE_OUT_OF_RANGE", "chapters.1.start_page"),
    ([ch(1, "A", 1, 100), ch(2, "a1", 1, 50, parent=1), ch(3, "a2", 40, 100, parent=1, order=2)],
     "PAGE_OVERLAP", "chapters.2.start_page"),
    ([ch(1, "A", 1, 100), ch(2, "a1", 1, 50, parent=9)], "VALIDATION_ERROR", "chapters.1.parent_id"),
    ([ch(1, "A", 1, 100), ch(2, "a1", 1, 50, parent=1), ch(3, "x", 1, 10, parent=2)],
     "VALIDATION_ERROR", "chapters.2.parent_id"),
    ([ch(1, "A", 1, 100), ch(1, "B", 101, 200)], "VALIDATION_ERROR", "chapters.1.id"),
    ([ch(1, "A", 50, 10)], "VALIDATION_ERROR", "chapters.0"),
])
def test_save_chapters_validation(client, chapters, code, field):
    h = signup(client)
    bid = make_goal(client, h)["book_id"]
    r = client.put(f"/books/{bid}/chapters", headers=h, json={"chapters": chapters})
    err = r.json()["error"]
    assert err["code"] == code and field in err["fields"], err
    assert client.get(f"/books/{bid}/chapters", headers=h).json()["chapters"] == []


def test_save_chapters_blocked_after_plan(client, db):
    h = signup(client)
    ids = make_goal(client, h)
    add_plan(db, ids["goal_id"])
    r = client.put(f"/books/{ids['book_id']}/chapters", headers=h, json={"chapters": [ch(1, "A", 1, 10)]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "PLAN_EXISTS"


# ---------------- 23 단원 수정 ----------------

def _saved(client, h, bid):
    r = client.put(f"/books/{bid}/chapters", headers=h, json={"chapters": [
        ch(1, "SQL 기본", 1, 200), ch(2, "SELECT", 1, 100, parent=1),
        ch(3, "JOIN", 101, 200, parent=1, order=2), ch(4, "활용", 201, 300, order=2)]})
    return {c["title"]: c for c in r.json()["chapters"]}


def test_patch_chapter(client, recalc, db):
    h = signup(client)
    ids = make_goal(client, h)
    rows = _saved(client, h, ids["book_id"])
    cid = rows["SELECT"]["id"]

    r = client.patch(f"/chapters/{cid}", headers=h, json={"end_page": 90, "estimated_minutes": 200})
    assert r.status_code == 200, r.text
    c = r.json()["chapter"]
    assert (c["id"], c["end_page"], c["value_source"]) == (cid, 90, "USER")
    assert r.json()["warnings"][0]["code"] == "PAGE_GAP" and r.json()["plan_change"] is None
    assert recalc.calls[-1][1:3] == (TODAY, ChangeReason.GOAL_CHANGE)

    add_plan(db, ids["goal_id"])
    n = len(recalc.calls)
    r = client.patch(f"/chapters/{cid}", headers=h, json={"title": "SELECT문"})
    assert r.json()["plan_change"] is None and len(recalc.calls) == n  # 이름만 → 재계산 안 함
    r = client.patch(f"/chapters/{cid}", headers=h, json={"end_page": 100})
    assert r.json()["plan_change"]["reason"] == "GOAL_CHANGE"


@pytest.mark.parametrize("patch,code", [
    ({"end_page": 150}, "PAGE_OVERLAP"),        # JOIN(101~)과 겹침
    ({"end_page": 301}, "PAGE_OUT_OF_RANGE"),
    ({"start_page": 100, "end_page": 50}, "VALIDATION_ERROR"),
])
def test_patch_chapter_rejects(client, recalc, patch, code):
    h = signup(client)
    rows = _saved(client, h, make_goal(client, h)["book_id"])
    r = client.patch(f"/chapters/{rows['SELECT']['id']}", headers=h, json=patch)
    assert r.json()["error"]["code"] == code
    assert recalc.calls == []


def test_add_chapter(client, recalc):
    h = signup(client)
    bid = make_goal(client, h, book_last_page=350)["book_id"]
    rows = _saved(client, h, bid)
    r = client.post(f"/books/{bid}/chapters", headers=h, json={
        "parent_id": None, "order": 3, "title": "부록", "start_page": 301, "end_page": 350,
        "study_type": "CONCEPT", "difficulty": "EASY", "estimated_minutes": 30})
    assert r.status_code == 201 and r.json()["chapter"]["value_source"] == "USER"
    assert r.json()["warnings"] == []

    r = client.post(f"/books/{bid}/chapters", headers=h, json={
        "parent_id": rows["활용"]["id"], "order": 1, "title": "x", "start_page": 150,
        "end_page": 210, "study_type": "CONCEPT", "difficulty": "EASY", "estimated_minutes": 30})
    assert r.json()["error"]["code"] == "PAGE_OUT_OF_RANGE"


def test_other_users_chapter_is_not_found(client):
    h = signup(client)
    ids = make_goal(client, h)
    rows = _saved(client, h, ids["book_id"])
    other = signup(client, "b@test.com")
    assert client.patch(f"/chapters/{rows['JOIN']['id']}", headers=other,
                        json={"title": "x"}).status_code == 404
    assert client.get(f"/books/{ids['book_id']}/chapters", headers=other).status_code == 404
