from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import StudyGoal, User

DB = Annotated[Session, Depends(get_db)]

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    db: DB,
    cred: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if cred is None:
        raise AppError(ErrorCode.UNAUTHORIZED)
    user_id = decode_access_token(cred.credentials)
    user = db.get(User, user_id) if user_id else None
    if user is None:
        raise AppError(ErrorCode.UNAUTHORIZED)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_owned_goal(db: Session, user: User, goal_id: int) -> StudyGoal:
    """내 것이 아닌 ID도 NOT_FOUND로 통일 (존재 여부를 노출하지 않음)."""
    goal = db.get(StudyGoal, goal_id)
    if goal is None or goal.user_id != user.id:
        raise AppError(ErrorCode.NOT_FOUND)
    return goal
