from datetime import date

from sqlalchemy import CheckConstraint, Date, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import RoundMode


class StudyGoal(TimestampMixin, Base):
    """04에서 생성(시험·교재), 07에서 회독 수·방식, 20에서 수정.

    B의 recalculate_plan은 이 행을 SELECT ... FOR UPDATE로 잠근다 (데이터 형식 5장 4).
    """

    __tablename__ = "study_goals"
    __table_args__ = (
        CheckConstraint("exam_date > start_date", name="ck_goal_exam_after_start"),
        CheckConstraint("target_rounds BETWEEN 1 AND 5", name="ck_goal_rounds_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    exam_name: Mapped[str] = mapped_column(String(100))
    exam_date: Mapped[date] = mapped_column(Date)
    start_date: Mapped[date] = mapped_column(Date)
    target_rounds: Mapped[int] = mapped_column(Integer, default=3)
    round_mode: Mapped[RoundMode] = mapped_column(
        Enum(RoundMode, native_enum=False, length=20), default=RoundMode.STRATEGIC
    )

    user: Mapped["User"] = relationship(back_populates="goals")  # noqa: F821
    book: Mapped["Book"] = relationship(  # noqa: F821
        back_populates="goal", uselist=False, cascade="all, delete-orphan"
    )
    availability: Mapped[list["GoalAvailability"]] = relationship(  # noqa: F821
        back_populates="goal", cascade="all, delete-orphan"
    )
    exceptions: Mapped[list["ScheduleException"]] = relationship(  # noqa: F821
        back_populates="goal", cascade="all, delete-orphan"
    )
