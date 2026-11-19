"""기본 세팅 검증: 앱 기동, 에러 형식, 인증 유틸, 모델 제약, LLM mock."""
from datetime import date, datetime

import pytest
from fastapi import APIRouter
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError, ErrorCode
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.llm.toc import analyze_toc
from app.models import Book, Chapter, GoalAvailability, StudyGoal, User
from app.models.enums import Difficulty, RoundMode, StudyType, Weekday
from app.schemas.auth import SignupRequest
from app.schemas.availability import WeeklyAvailability


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


# ---------- 에러 형식 (데이터 형식 2장) ----------

def _probe_app(client):
    router = APIRouter()

    @router.post("/_probe/signup")
    def probe_signup(body: SignupRequest):
        return {"ok": True}

    @router.get("/_probe/app-error")
    def probe_app_error():
        raise AppError(ErrorCode.EMAIL_TAKEN)

    client.app.include_router(router)


def test_validation_error_is_converted(client):
    _probe_app(client)
    r = client.post("/_probe/signup", json={
        "email": "not-an-email", "password": "password1",
        "password_confirm": "different", "terms_agreed": False,
    })
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert set(err["fields"]) == {"email", "password_confirm", "terms_agreed"}
    assert err["fields"]["password_confirm"] == "비밀번호가 일치하지 않습니다."


def test_app_error_format(client):
    _probe_app(client)
    r = client.get("/_probe/app-error")
    assert r.status_code == 409
    assert r.json() == {"error": {"code": "EMAIL_TAKEN", "message": "이미 가입된 이메일입니다."}}


def test_unknown_route_is_not_found_format(client):
    r = client.get("/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


# ---------- 인증 유틸 ----------

def test_password_hash_roundtrip():
    h = hash_password("password1")
    assert verify_password("password1", h)
    assert not verify_password("wrong", h)


def test_jwt_roundtrip():
    assert decode_access_token(create_access_token(42)) == 42
    assert decode_access_token("garbage") is None


# ---------- 모델 ----------

def _seed_goal(db) -> StudyGoal:
    user = User(email="a@test.com", password_hash="x", terms_agreed_at=datetime.now())
    goal = StudyGoal(
        user=user, exam_name="SQLD", exam_date=date(2026, 12, 12), start_date=date(2026, 10, 29)
    )
    goal.book = Book(title="SQLD 자격검정 실전문제", last_page=300)
    db.add(goal)
    db.commit()
    return goal


def test_goal_defaults(db):
    goal = _seed_goal(db)
    assert goal.target_rounds == 3
    assert goal.round_mode == RoundMode.STRATEGIC


def test_chapter_hierarchy(db):
    goal = _seed_goal(db)
    parent = Chapter(
        book=goal.book, order=1, title="SQL 기본", start_page=61, end_page=160,
        study_type=StudyType.MIXED, difficulty=Difficulty.NORMAL, estimated_minutes=540,
    )
    child = Chapter(
        book=goal.book, parent=parent, order=1, title="SELECT문", start_page=91, end_page=115,
        study_type=StudyType.MIXED, difficulty=Difficulty.NORMAL, estimated_minutes=120,
    )
    db.add_all([parent, child])
    db.commit()
    assert child.parent_id == parent.id
    assert [c.title for c in parent.children] == ["SELECT문"]


def test_exam_before_start_rejected_by_db(db):
    user = User(email="b@test.com", password_hash="x", terms_agreed_at=datetime.now())
    db.add(StudyGoal(
        user=user, exam_name="X", exam_date=date(2026, 1, 1), start_date=date(2026, 2, 1)
    ))
    with pytest.raises(IntegrityError):
        db.commit()


def test_availability_unique_per_weekday(db):
    goal = _seed_goal(db)
    db.add_all([
        GoalAvailability(goal=goal, weekday=Weekday.MON, available_minutes=180),
        GoalAvailability(goal=goal, weekday=Weekday.MON, available_minutes=60),
    ])
    with pytest.raises(IntegrityError):
        db.commit()


# ---------- 스키마 ----------

def test_weekly_requires_all_days():
    with pytest.raises(ValidationError):
        WeeklyAvailability(weekly={"MON": 180})
    full = {d.value: 60 for d in Weekday}
    assert list(WeeklyAvailability(weekly=full).weekly) == list(Weekday)


def test_weekday_from_date():
    assert Weekday.from_date(date(2026, 11, 19)) == Weekday.THU


# ---------- LLM mock ----------

def test_toc_mock_returns_sqld():
    result = analyze_toc([])
    titles = [c.title for c in result.chapters]
    assert "SELECT문" in titles and "JOIN" in titles
    select = next(c for c in result.chapters if c.title == "SELECT문")
    assert (select.start_page, select.end_page) == (91, 115)
    assert result.failed_images == []
