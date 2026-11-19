from datetime import date

from sqlalchemy import CheckConstraint, Date, Enum, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import Weekday


class GoalAvailability(TimestampMixin, Base):
    """08 요일별 기본 가능 시간. 목표당 7행(MON~SUN), PUT으로 한 번에 덮어씀.

    R2: 날짜별 예외가 있으면 예외 값, 없으면 이 요일 기본값. 0분 = 학습 불가일(R3).
    """

    __tablename__ = "goal_availability"
    __table_args__ = (
        UniqueConstraint("goal_id", "weekday", name="uq_availability_goal_weekday"),
        CheckConstraint(
            "available_minutes BETWEEN 0 AND 1440", name="ck_availability_minutes"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("study_goals.id", ondelete="CASCADE"), index=True
    )
    weekday: Mapped[Weekday] = mapped_column(Enum(Weekday, native_enum=False, length=3))
    available_minutes: Mapped[int] = mapped_column(Integer)

    goal: Mapped["StudyGoal"] = relationship(back_populates="availability")  # noqa: F821


class ScheduleException(TimestampMixin, Base):
    """09·17 날짜별 예외. 같은 날짜에 다시 저장하면 덮어씀 (goal_id, date 유일)."""

    __tablename__ = "schedule_exceptions"
    __table_args__ = (
        UniqueConstraint("goal_id", "date", name="uq_exception_goal_date"),
        CheckConstraint("available_minutes BETWEEN 0 AND 1440", name="ck_exception_minutes"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("study_goals.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date)
    available_minutes: Mapped[int] = mapped_column(Integer)
    memo: Mapped[str | None] = mapped_column(String(200), nullable=True)

    goal: Mapped["StudyGoal"] = relationship(back_populates="exceptions")  # noqa: F821
