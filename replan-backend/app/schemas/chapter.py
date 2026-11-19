from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import Difficulty, StudyType, ValueSource
from app.schemas.common import WarningItem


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
    서버가 실제 id를 새로 매긴다.  ← 팀 확인 필요 (README '확인할 것')
    """

    id: int | None = None
    value_source: ValueSource = ValueSource.AI


class ChapterRead(ChapterBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    value_source: ValueSource


class ChapterPatch(BaseModel):  # 23 — 보낸 필드만 반영
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_page: int | None = Field(default=None, ge=1)
    end_page: int | None = Field(default=None, ge=1)
    study_type: StudyType | None = None
    difficulty: Difficulty | None = None
    estimated_minutes: int | None = Field(default=None, ge=0)


class ChaptersSave(BaseModel):  # 06 PUT 요청
    chapters: list[ChapterIn]


class ChaptersSaved(BaseModel):  # 06 PUT 응답
    chapters: list[ChapterRead]
    chapter_count: int
    total_pages: int
    warnings: list[WarningItem] = []


class TocAnalysis(BaseModel):  # 05·21 응답
    chapters: list[ChapterIn]
    failed_images: list[int] = []  # 인식 실패한 이미지 번호 (1부터, 업로드 순서)
    failure_type: str | None = None  # None / "PARTIAL" / "ALL"
