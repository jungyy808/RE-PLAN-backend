from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    terms_agreed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    goals: Mapped[list["StudyGoal"]] = relationship(  # noqa: F821
        back_populates="user", cascade="all, delete-orphan"
    )
