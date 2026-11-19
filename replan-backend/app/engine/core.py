"""계획 엔진 핵심 — DB 없이 도는 순수 함수 (B).

입력: leaf 단원 목록, 날짜별 가능 분, 회독 설정, 완료 범위
출력: task 목록 + feasibility

규칙 요약
- R2  그날 가능 분 = 날짜 예외 > 요일 기본값
- R3  가능 분 0인 날은 배정하지 않는다
- R4  하루 배정 합 ≤ 그날 가능 분
- R6  완료한 페이지는 다시 배정하지 않는다
- R7  남은 분량을 앞날에 몰지 않고 마지막 학습일까지 고르게 배분. 단원·페이지 순서 유지
- R10 회독별 완료 범위는 따로
- R11 남은 예상 분 > 남은 가능 분 → achievable=false (목표는 바꾸지 않음)
- R13 STRATEGIC 1회독 100% · 2회독 60% · 3~5회독 30%, FULL 모두 100%.
      최종 점검 = 시험 전 2일 (전체 기간 7일 미만이면 0일), 학습 배정 없음
- 단원은 1페이지 단위로 나누고 예상 시간은 페이지 비율. 나눈 조각이 30분 미만이면 다음 날로.

4단계에서 구현한다. 지금은 시그니처만.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from app.models.enums import RoundMode, Weekday
from app.schemas.plan import Feasibility

MIN_PIECE_MINUTES = 30
FINAL_REVIEW_DAYS = 2
SHORT_PERIOD_DAYS = 7  # 전체 기간이 이보다 짧으면 최종 점검 0일


@dataclass(frozen=True)
class ChapterNode:
    """A의 Chapter 행에서 엔진에 필요한 값만. parent_id=None이면 대단원."""

    id: int
    parent_id: int | None
    order: int
    title: str
    start_page: int
    end_page: int
    estimated_minutes: int


@dataclass(frozen=True)
class LeafChapter:
    """배분 단위. title은 '대단원 > 하위 단원' (하위 없는 대단원은 제목 그대로)."""

    id: int
    title: str
    start_page: int
    end_page: int
    estimated_minutes: int


@dataclass(frozen=True)
class DoneRange:
    """완료한 페이지 범위 (양끝 포함). study_logs의 start_page ~ completed_page."""

    round: int
    chapter_id: int
    start_page: int
    end_page: int


@dataclass(frozen=True)
class TaskDraft:
    date: date
    round: int
    chapter_id: int
    start_page: int
    end_page: int
    estimated_minutes: int


@dataclass(frozen=True)
class Allocation:
    tasks: list[TaskDraft]
    feasibility: Feasibility


def leaf_chapters(nodes: Sequence[ChapterNode]) -> list[LeafChapter]:
    """트리를 order 순서로 펼쳐 하위 단원이 없는 단원만 돌려준다."""
    raise NotImplementedError


def round_ratio(round_no: int, mode: RoundMode) -> float:
    raise NotImplementedError


def final_review_span(goal_start: date, exam_date: date) -> tuple[date, date] | None:
    """최종 점검 기간 (양끝 포함). 없으면 None."""
    raise NotImplementedError


def last_study_day(goal_start: date, exam_date: date) -> date:
    """학습을 배정할 수 있는 마지막 날 (시험 당일·최종 점검 제외)."""
    raise NotImplementedError


def build_calendar(
    from_date: date,
    to_date: date,
    weekly: Mapping[Weekday, int],
    exceptions: Mapping[date, int],
) -> dict[date, int]:
    """from_date ~ to_date (양끝 포함) 날짜별 가능 분. 0분인 날도 0으로 포함."""
    raise NotImplementedError


def allocate(
    chapters: Sequence[LeafChapter],
    *,
    rounds: int,
    mode: RoundMode,
    days: Mapping[date, int],
    done: Sequence[DoneRange] = (),
) -> Allocation:
    """남은 범위를 days(날짜 오름차순 가능 분)에 배분한다.

    task는 date → round → 단원 순서 → 페이지 순서로 정렬해 돌려준다.
    feasibility: remaining_minutes = 남은 예상 분 합, available_minutes = days 합.
    """
    raise NotImplementedError
