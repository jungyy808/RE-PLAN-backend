"""06·23 단원 페이지 범위 검증 (A).

규칙
- 모든 단원: 1 ≤ start ≤ end ≤ 교재 마지막 페이지      → PAGE_OUT_OF_RANGE
- 하위 단원: 상위 단원은 대단원이어야 함(2단계까지)      → VALIDATION_ERROR
             상위 단원 범위 안에 있어야 함                → PAGE_OUT_OF_RANGE
- 대단원끼리, 같은 대단원의 하위 단원끼리 겹치면 안 됨   → PAGE_OVERLAP
  (이러면 배분 단위(하위 단원이 있으면 하위 단원)끼리도 겹치지 않는다)
- 배분 단위가 덮지 않는 페이지 구간                      → 경고 PAGE_GAP (저장은 허용)
"""
from dataclasses import dataclass

from app.core.errors import AppError, ErrorCode
from app.schemas.common import WarningItem


@dataclass(frozen=True)
class Span:
    key: object  # 06: 임시 id 또는 목록 위치, 23: DB id
    parent: object | None
    title: str
    start: int
    end: int
    field: str  # 오류를 붙일 입력란 접두어. 06: "chapters.3.", 23: ""


@dataclass(frozen=True)
class Layout:
    warnings: list[WarningItem]
    unit_count: int  # 배분 단위 수
    covered_pages: int


def check_layout(spans: list[Span], last_page: int) -> Layout:
    by_key = {s.key: s for s in spans}

    for s in spans:
        if s.end > last_page:
            raise AppError(
                ErrorCode.PAGE_OUT_OF_RANGE,
                fields={f"{s.field}end_page": f"교재 마지막 페이지({last_page}p) 이내여야 합니다."},
            )

    for s in spans:
        if s.parent is None:
            continue
        parent = by_key.get(s.parent)
        if parent is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                fields={f"{s.field}parent_id": "상위 단원을 찾을 수 없습니다."},
            )
        if parent.parent is not None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                fields={f"{s.field}parent_id": "하위 단원 아래에는 단원을 둘 수 없습니다."},
            )
        if s.start < parent.start or s.end > parent.end:
            raise AppError(
                ErrorCode.PAGE_OUT_OF_RANGE,
                fields={f"{s.field}start_page":
                        f"상위 단원 '{parent.title}' 범위({parent.start}~{parent.end}p) 안이어야 합니다."},
            )

    groups: dict[object, list[Span]] = {}
    for s in spans:
        groups.setdefault(s.parent, []).append(s)
    for siblings in groups.values():
        ordered = sorted(siblings, key=lambda s: (s.start, s.end))
        for prev, cur in zip(ordered, ordered[1:]):
            if cur.start <= prev.end:
                raise AppError(
                    ErrorCode.PAGE_OVERLAP,
                    fields={f"{cur.field}start_page":
                            f"'{prev.title}'({prev.start}~{prev.end}p)와 페이지가 겹칩니다."},
                )

    parents_with_children = {s.parent for s in spans if s.parent is not None}
    units = sorted(
        (s for s in spans if s.key not in parents_with_children), key=lambda s: s.start
    )
    gaps: list[tuple[int, int]] = []
    covered = 0
    cursor = 1
    for u in units:
        if u.start > cursor:
            gaps.append((cursor, u.start - 1))
        covered += u.end - u.start + 1
        cursor = max(cursor, u.end + 1)
    if cursor <= last_page:
        gaps.append((cursor, last_page))

    warnings = []
    if gaps:
        text = ", ".join(f"{a}p" if a == b else f"{a}~{b}p" for a, b in gaps)
        warnings.append(WarningItem(code="PAGE_GAP", message=f"단원에 포함되지 않은 페이지가 있어요: {text}"))
    return Layout(warnings=warnings, unit_count=len(units), covered_pages=covered)
