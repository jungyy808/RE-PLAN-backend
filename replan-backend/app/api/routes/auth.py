"""01 로그인 · 02 회원가입 (A)."""
from fastapi import APIRouter, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB
from app.core.errors import AppError, ErrorCode
from app.core.security import create_access_token, hash_password, verify_password
from app.core.time import now_seoul
from app.models import StudyGoal, User
from app.schemas.auth import AuthResponse, LoginRequest, SignupRequest
from app.schemas.common import ErrorResponse

router = APIRouter(prefix="/auth", tags=["auth"])


def _auth_response(db, user: User) -> AuthResponse:
    has_goal = db.scalar(select(StudyGoal.id).where(StudyGoal.user_id == user.id).limit(1))
    return AuthResponse(access_token=create_access_token(user.id), has_goal=has_goal is not None)


@router.post(
    "/signup",
    status_code=status.HTTP_201_CREATED,
    responses={409: {"model": ErrorResponse, "description": "EMAIL_TAKEN"},
               422: {"model": ErrorResponse, "description": "VALIDATION_ERROR (입력란별 fields)"}},
)
def signup(body: SignupRequest, db: DB) -> AuthResponse:
    """이메일 형식·비밀번호 일치·약관 동의는 스키마에서 검증 → 입력란별 오류."""
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise AppError(ErrorCode.EMAIL_TAKEN, fields={"email": "이미 가입된 이메일입니다."})
    user = User(email=email, password_hash=hash_password(body.password),
                terms_agreed_at=now_seoul())
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # 동시에 같은 이메일로 가입
        db.rollback()
        raise AppError(ErrorCode.EMAIL_TAKEN, fields={"email": "이미 가입된 이메일입니다."})
    return _auth_response(db, user)


@router.post("/login", responses={401: {"model": ErrorResponse, "description": "INVALID_CREDENTIALS"}})
def login(body: LoginRequest, db: DB) -> AuthResponse:
    """계정 없음·비밀번호 틀림은 같은 오류. has_goal로 03/11 분기."""
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise AppError(ErrorCode.INVALID_CREDENTIALS)
    return _auth_response(db, user)
