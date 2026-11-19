from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import DB
from app.core.time import today_seoul

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: DB) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "today": today_seoul().isoformat()}
