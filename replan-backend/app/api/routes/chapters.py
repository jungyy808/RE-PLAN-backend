"""05 목차 업로드 · 06 목차 분석 확인 · 21 목차 인식 실패 · 23 단원 정보 수정 (A)."""
import threading
from typing import Annotated

from fastapi import APIRouter, File, UploadFile, status

from app import engine
from app.api.deps import DB, CurrentUser, get_owned_book, get_owned_chapter, has_plan
from app.core import time as clock
from app.core.errors import AppError, ErrorCode
from app.llm.toc import analyze_toc
from app.models import Book, Chapter
from app.models.enums import ChangeReason, ValueSource
from app.schemas.chapter import (
    ChapterCreate,
    ChapterList,
    ChapterPatch,
    ChapterRead,
    ChapterSaved,
    ChaptersSave,
    TocAnalysis,
)
from app.schemas.common import ErrorResponse
from app.services.chapter_layout import Span, check_layout

router = APIRouter(tags=["chapters"])

_ERRORS = {401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}}
_RANGE_ERRORS = {
    **_ERRORS,
    409: {"model": ErrorResponse, "description": "PLAN_EXISTS (06) / RECALC_IN_PROGRESS (23)"},
    422: {"model": ErrorResponse,
          "description": "VALIDATION_ERROR / PAGE_OUT_OF_RANGE / PAGE_OVERLAP"},
}

# ---------- 05 · 21 목차 분석 ----------

MAX_IMAGES = 10
MAX_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}

_analyzing: set[int] = set()  # 분석 중인 book_id (프로세스 하나 기준 — 시연용)
_analyzing_lock = threading.Lock()


@router.post(
    "/books/{book_id}/toc/analyze",
    responses={**_ERRORS,
               409: {"model": ErrorResponse, "description": "ANALYSIS_IN_PROGRESS"},
               422: {"model": ErrorResponse, "description": "VALIDATION_ERROR (images)"},
               502: {"model": ErrorResponse, "description": "TOC_ANALYSIS_FAILED (재시도 안내)"}},
)
def analyze(
    book_id: int,
    images: Annotated[list[UploadFile], File(description="목차 사진, 화면에서 정한 순서대로")],
    db: DB,
    user: CurrentUser,
) -> TocAnalysis:
    """05·21. 사진은 저장하지 않는다. 결과는 확정 전이므로 chapters에 저장하지 않는다 (확정은 06).
    다시 분석하기(21) = 같은 요청을 다시 보내면 된다. 일부·전체 실패는 failed_images·failure_type."""
    get_owned_book(db, user, book_id)
    if not 1 <= len(images) <= MAX_IMAGES:
        raise AppError(ErrorCode.VALIDATION_ERROR,
                       fields={"images": f"사진은 1~{MAX_IMAGES}장까지 올릴 수 있어요."})
    payload: list[tuple[bytes, str]] = []
    for i, f in enumerate(images, start=1):
        if f.content_type not in ALLOWED_TYPES:
            raise AppError(ErrorCode.VALIDATION_ERROR,
                           fields={"images": f"{i}번째 파일은 JPG·PNG·WEBP·GIF 사진이 아니에요."})
        data = f.file.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            raise AppError(ErrorCode.VALIDATION_ERROR,
                           fields={"images": f"{i}번째 사진이 10MB를 넘어요."})
        payload.append((data, f.content_type))

    with _analyzing_lock:
        if book_id in _analyzing:
            raise AppError(ErrorCode.ANALYSIS_IN_PROGRESS)
        _analyzing.add(book_id)
    try:
        return analyze_toc(payload)
    finally:
        with _analyzing_lock:
            _analyzing.discard(book_id)


# ---------- 06 목차 확정 ----------

def _tree_order(chapters: list[Chapter]) -> list[Chapter]:
    """대단원 order 순, 각 대단원 바로 뒤에 하위 단원 order 순."""
    tops = sorted((c for c in chapters if c.parent_id is None), key=lambda c: (c.order, c.start_page))
    kids: dict[int, list[Chapter]] = {}
    for c in chapters:
        if c.parent_id is not None:
            kids.setdefault(c.parent_id, []).append(c)
    out: list[Chapter] = []
    for t in tops:
        out.append(t)
        out.extend(sorted(kids.get(t.id, []), key=lambda c: (c.order, c.start_page)))
    return out


def _spans_from_db(chapters: list[Chapter]) -> list[Span]:
    return [Span(c.id, c.parent_id, c.title, c.start_page, c.end_page, "") for c in chapters]


def _chapter_list(book: Book, chapters: list[Chapter]) -> ChapterList:
    layout = check_layout(_spans_from_db(chapters), book.last_page)
    return ChapterList(
        chapters=[ChapterRead.model_validate(c) for c in _tree_order(chapters)],
        chapter_count=layout.unit_count,
        total_pages=layout.covered_pages,
        warnings=layout.warnings,
    )


@router.get("/books/{book_id}/chapters", responses=_ERRORS)
def list_chapters(book_id: int, db: DB, user: CurrentUser) -> ChapterList:
    book = get_owned_book(db, user, book_id)
    return _chapter_list(book, list(book.chapters))


@router.put("/books/{book_id}/chapters", responses=_RANGE_ERRORS)
def save_chapters(book_id: int, body: ChaptersSave, db: DB, user: CurrentUser) -> ChapterList:
    """06. 단원 목록 전체를 교체한다. id·parent_id는 목록 안의 임시 번호.
    계획이 생긴 뒤에는 task가 단원을 참조하므로 전체 교체를 막는다 (PLAN_EXISTS → 23 사용)."""
    book = get_owned_book(db, user, book_id)
    if has_plan(db, book.goal_id):
        raise AppError(ErrorCode.PLAN_EXISTS)

    items = body.chapters
    seen: set[int] = set()
    for i, c in enumerate(items):
        if c.id is not None:
            if c.id in seen:
                raise AppError(ErrorCode.VALIDATION_ERROR,
                               fields={f"chapters.{i}.id": "같은 id가 두 번 있습니다."})
            seen.add(c.id)
    spans = [
        Span(c.id if c.id is not None else ("pos", i), c.parent_id, c.title,
             c.start_page, c.end_page, f"chapters.{i}.")
        for i, c in enumerate(items)
    ]
    check_layout(spans, book.last_page)

    for old in list(book.chapters):
        db.delete(old)
    db.flush()
    db.expire(book, ["chapters"])

    def make(c, parent: Chapter | None) -> Chapter:
        return Chapter(
            book=book, parent=parent, order=c.order, title=c.title,
            start_page=c.start_page, end_page=c.end_page, study_type=c.study_type,
            difficulty=c.difficulty, estimated_minutes=c.estimated_minutes,
            value_source=c.value_source,
        )

    by_temp: dict[int, Chapter] = {}
    for c in items:
        if c.parent_id is None:
            row = make(c, None)
            db.add(row)
            if c.id is not None:
                by_temp[c.id] = row
    for c in items:
        if c.parent_id is not None:
            db.add(make(c, by_temp[c.parent_id]))
    db.commit()
    db.refresh(book)
    return _chapter_list(book, list(book.chapters))


# ---------- 23 단원 정보 수정 ----------

def _recalc_if_planned(db, goal_id: int):
    """계획이 있으면 오늘부터 재계산 (데이터 형식 6장 제안). 없으면 None."""
    db.flush()
    return engine.recalculate_plan(db, goal_id, clock.today_seoul(), ChangeReason.GOAL_CHANGE)


@router.patch("/chapters/{chapter_id}", responses=_RANGE_ERRORS)
def update_chapter(chapter_id: int, body: ChapterPatch, db: DB, user: CurrentUser) -> ChapterSaved:
    """23. id를 유지한 채 고친다 → 완료 기록·task가 그대로 이어진다.
    난이도·예상 시간을 고치면 value_source = USER.
    페이지·예상 시간이 바뀌고 계획이 있으면 오늘부터 재계산 (이름·유형·난이도만 바뀌면 안 함)."""
    chapter = get_owned_chapter(db, user, chapter_id)
    book = chapter.book
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items()
               if v is not None and getattr(chapter, k) != v}

    new_start = changes.get("start_page", chapter.start_page)
    new_end = changes.get("end_page", chapter.end_page)
    if new_start > new_end:
        raise AppError(ErrorCode.VALIDATION_ERROR,
                       fields={"start_page": "시작 페이지는 끝 페이지보다 클 수 없습니다."})
    spans = [
        Span(c.id, c.parent_id, changes.get("title", c.title) if c.id == chapter.id else c.title,
             new_start if c.id == chapter.id else c.start_page,
             new_end if c.id == chapter.id else c.end_page, "")
        for c in book.chapters
    ]
    layout = check_layout(spans, book.last_page)

    plan_change = None
    if changes:
        for k, v in changes.items():
            setattr(chapter, k, v)
        if {"difficulty", "estimated_minutes"} & changes.keys():
            chapter.value_source = ValueSource.USER
        if {"start_page", "end_page", "estimated_minutes"} & changes.keys():  # 배분에 영향
            plan_change = _recalc_if_planned(db, book.goal_id)
    db.commit()
    return ChapterSaved(chapter=ChapterRead.model_validate(chapter),
                        warnings=layout.warnings, plan_change=plan_change)


@router.post("/books/{book_id}/chapters", status_code=status.HTTP_201_CREATED,
             responses=_RANGE_ERRORS)
def add_chapter(book_id: int, body: ChapterCreate, db: DB, user: CurrentUser) -> ChapterSaved:
    """23 단원 직접 추가. parent_id는 실제 단원 id (대단원이면 null)."""
    book = get_owned_book(db, user, book_id)
    if body.parent_id is not None:
        parent = db.get(Chapter, body.parent_id)
        if parent is None or parent.book_id != book.id:
            raise AppError(ErrorCode.VALIDATION_ERROR,
                           fields={"parent_id": "상위 단원을 찾을 수 없습니다."})
    new_key = ("new",)
    spans = _spans_from_db(list(book.chapters)) + [
        Span(new_key, body.parent_id, body.title, body.start_page, body.end_page, "")
    ]
    layout = check_layout(spans, book.last_page)

    chapter = Chapter(book=book, value_source=ValueSource.USER, **body.model_dump())
    db.add(chapter)
    plan_change = _recalc_if_planned(db, book.goal_id)
    db.commit()
    return ChapterSaved(chapter=ChapterRead.model_validate(chapter),
                        warnings=layout.warnings, plan_change=plan_change)
