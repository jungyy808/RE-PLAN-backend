from sqlalchemy import CheckConstraint, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import Difficulty, StudyType, ValueSource


class Book(TimestampMixin, Base):
    """목표 1개 = 교재 1권 (복수 목표·교재는 시연 범위 밖)."""

    __tablename__ = "books"
    __table_args__ = (CheckConstraint("last_page >= 1", name="ck_book_last_page"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("study_goals.id", ondelete="CASCADE"), unique=True, index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    last_page: Mapped[int] = mapped_column(Integer)

    goal: Mapped["StudyGoal"] = relationship(back_populates="book")  # noqa: F821
    chapters: Mapped[list["Chapter"]] = relationship(
        back_populates="book",
        cascade="all, delete-orphan",
        order_by="Chapter.order",
        foreign_keys="Chapter.book_id",
    )


class Chapter(TimestampMixin, Base):
    """05 LLM 출력 · 06/23 저장 · 엔진 입력이 모두 같은 형식.

    하위 단원은 같은 표에 parent_id로 둔다 (대단원은 parent_id = None).
    엔진은 하위 단원이 있으면 하위 단원 단위로 배분한다.
    order는 같은 부모 안에서의 순서.
    """

    __tablename__ = "chapters"
    __table_args__ = (
        CheckConstraint("start_page >= 1", name="ck_chapter_start_page"),
        CheckConstraint("start_page <= end_page", name="ck_chapter_page_order"),
        CheckConstraint("estimated_minutes >= 0", name="ck_chapter_minutes"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("chapters.id", ondelete="CASCADE"), nullable=True, index=True
    )
    order: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    start_page: Mapped[int] = mapped_column(Integer)
    end_page: Mapped[int] = mapped_column(Integer)
    study_type: Mapped[StudyType] = mapped_column(Enum(StudyType, native_enum=False, length=20))
    difficulty: Mapped[Difficulty] = mapped_column(Enum(Difficulty, native_enum=False, length=20))
    estimated_minutes: Mapped[int] = mapped_column(Integer)
    value_source: Mapped[ValueSource] = mapped_column(
        Enum(ValueSource, native_enum=False, length=10), default=ValueSource.AI
    )

    book: Mapped["Book"] = relationship(back_populates="chapters", foreign_keys=[book_id])
    parent: Mapped["Chapter | None"] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list["Chapter"]] = relationship(
        back_populates="parent", cascade="all, delete-orphan", order_by="Chapter.order"
    )
