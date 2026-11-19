"""B 담당 테이블: study_plans, study_tasks, study_logs, plan_change_logs.

FK 정책
- 목표 삭제 → study_plans CASCADE → tasks·logs·change_logs CASCADE.
- study_tasks.chapter_id / study_logs.chapter_id 는 ondelete 미지정(NO ACTION).
  계획이 생긴 뒤 단원을 지우면(06 PUT 전체 교체) DB가 막는다 → DONE task·기록 보존(R6).
  계획 생성 후 단원 수정은 23 PATCH(id 유지)만 쓰는 것이 전제.
"""
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import ChangeReason, TaskStatus


class StudyPlan(TimestampMixin, Base):
    """목표당 계획 1개. 재계산마다 version += 1 (최초 생성 = 1)."""

    __tablename__ = "study_plans"
    __table_args__ = (CheckConstraint("version >= 1", name="ck_plan_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("study_goals.id", ondelete="CASCADE"), unique=True, index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)

    tasks: Mapped[list["StudyTask"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )
    change_logs: Mapped[list["PlanChangeLog"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="PlanChangeLog.version"
    )


class StudyTask(TimestampMixin, Base):
    """하루·회독·단원 한 조각. status는 PLANNED/DONE/PARTIAL/SKIPPED만 저장 (OFF·UNRECORDED는 조회 시 계산).

    completed_page는 PARTIAL일 때만 값이 있다. 페이지는 양끝 포함.
    """

    __tablename__ = "study_tasks"
    __table_args__ = (
        CheckConstraint("start_page <= end_page", name="ck_task_page_order"),
        CheckConstraint("round BETWEEN 1 AND 5", name="ck_task_round"),
        CheckConstraint("estimated_minutes >= 0", name="ck_task_minutes"),
        Index("ix_task_plan_date", "plan_id", "date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("study_plans.id", ondelete="CASCADE"))
    date: Mapped[date] = mapped_column(Date)
    round: Mapped[int] = mapped_column(Integer)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapters.id"), index=True)
    start_page: Mapped[int] = mapped_column(Integer)
    end_page: Mapped[int] = mapped_column(Integer)
    estimated_minutes: Mapped[int] = mapped_column(Integer)
    status: Mapped[TaskStatus] = mapped_column(
        Enum(TaskStatus, native_enum=False, length=10), default=TaskStatus.PLANNED
    )
    completed_page: Mapped[int | None] = mapped_column(Integer, nullable=True)

    plan: Mapped["StudyPlan"] = relationship(back_populates="tasks")
    logs: Mapped[list["StudyLog"]] = relationship(back_populates="task")


class StudyLog(Base):
    """진도 기록 (13·22). 재계산은 이 표를 수정·삭제하지 않는다 (R6).

    study_date는 task의 원래 날짜 — 늦게 입력해도 원래 날짜의 기록 (R12).
    회독별 진도는 round로 구분 (R10). 완료 범위 = start_page ~ completed_page.
    """

    __tablename__ = "study_logs"
    __table_args__ = (
        CheckConstraint("actual_minutes >= 0", name="ck_log_minutes"),
        CheckConstraint("completed_page >= start_page - 1", name="ck_log_page"),
        Index("ix_log_plan_round_chapter", "plan_id", "round", "chapter_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("study_plans.id", ondelete="CASCADE"))
    task_id: Mapped[int] = mapped_column(ForeignKey("study_tasks.id", ondelete="CASCADE"), index=True)
    study_date: Mapped[date] = mapped_column(Date)
    round: Mapped[int] = mapped_column(Integer)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapters.id"))
    start_page: Mapped[int] = mapped_column(Integer)
    completed_page: Mapped[int] = mapped_column(Integer)
    actual_minutes: Mapped[int] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    task: Mapped["StudyTask"] = relationship(back_populates="logs")


class PlanChangeLog(Base):
    """재계산 이력. payload = 그 버전의 PlanChange JSON 그대로 (변경 전 task 스냅샷 포함)."""

    __tablename__ = "plan_change_logs"
    __table_args__ = (UniqueConstraint("plan_id", "version", name="uq_change_plan_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("study_plans.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    reason: Mapped[ChangeReason] = mapped_column(Enum(ChangeReason, native_enum=False, length=20))
    from_date: Mapped[date] = mapped_column(Date)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    plan: Mapped["StudyPlan"] = relationship(back_populates="change_logs")
