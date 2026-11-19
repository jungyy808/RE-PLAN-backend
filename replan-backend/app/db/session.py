from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

engine = create_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """마이그레이션 도구는 시연 범위 밖 → 기동 시 create_all."""
    import app.models  # noqa: F401  (모든 모델을 Base.metadata에 등록)
    from app.db.base import Base

    Base.metadata.create_all(bind=engine)
