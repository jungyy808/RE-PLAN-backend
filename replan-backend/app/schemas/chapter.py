from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import Difficulty, StudyType, ValueSource
from app.schemas.common import WarningItem
from app.schemas.plan import PlanChange


class ChapterBase(BaseModel):
    parent_id: int | None = None
    order: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200)
    start_page: int = Field(ge=1)
    end_page: int = Field(ge=1)
    study_type: StudyType
    difficulty: Difficulty
    estimated_minutes: int = Field(ge=0)

    @model_validator(mode="after")
    def start_le_end(self):
        if self.start_page > self.end_page:
            raise ValueError("시작 페이지는 끝 페이지보다 클 수 없습니다.")
        return self


class ChapterIn(ChapterBase):
    """05 분석 결과 아이템 = 06 저장 요청 아이템 (같은 형식).

    저장 전에는 DB id가 없으므로, id는 '목록 안에서만 쓰는 임시 번호'로 쓰고
    parent_id는 그 임시 번호를 가리킨다. 06 PUT은 목록 전체를 교체하며
    서버가 실제 id를 새로 매긴다. 하위 단원을 갖는 단원은 id가 있어야 한다.
    """

    id: int | None = None
    value_source: ValueSource = ValueSource.AI


class ChapterCreate(ChapterBase):
    """23 단원 직접 추가. parent_id는 실제 DB id (대단원이면 null).
    사용자가 직접 넣은 값이므로 value_source는 서버가 USER로 저장한다."""


class ChapterRead(ChapterBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    value_source: ValueSource


class ChapterPatch(BaseModel):  # 23 — 보낸 필드만 반영. 상위 단원은 바꿀 수 없음
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_page: int | None = Field(default=None, ge=1)
    end_page: int | None = Field(default=None, ge=1)
    study_type: StudyType | None = None
    difficulty: Difficulty | None = None
    estimated_minutes: int | None = Field(default=None, ge=0)


class ChaptersSave(BaseModel):  # 06 PUT 요청
    chapters: list[ChapterIn] = Field(min_length=1)


class ChapterList(BaseModel):  # 06 PUT · 단원 목록 GET 응답
    """대단원 order 순, 각 대단원 바로 뒤에 하위 단원 order 순."""

    chapters: list[ChapterRead]
    chapter_count: int  # 배분 단위(하위 단원이 있으면 하위 단원) 수
    total_pages: int  # 단원이 덮는 페이지 수 (누락 구간 제외)
    warnings: list[WarningItem] = []


class ChapterSaved(BaseModel):  # 23 PATCH · POST 응답
    chapter: ChapterRead
    warnings: list[WarningItem] = []
    plan_change: PlanChange | None  # 계획이 있으면 오늘부터 재계산 (GOAL_CHANGE)


class TocAnalysis(BaseModel):  # 05·21 응답
    chapters: list[ChapterIn]
    failed_images: list[int] = []  # 인식 실패한 이미지 번호 (1부터, 업로드 순서)
    failure_type: str | None = None  # None / "PARTIAL" / "ALL"


ChaptersSaved = ChapterList  # 기본 세팅 때 이름 (호환용)
