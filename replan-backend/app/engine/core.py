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

배분 방식 (allocate)
1. 회독 → 단원 → 페이지 순으로 '남은 페이지' 한 줄을 만든다. 페이지마다 정수 분을 매긴다.
   (단원 앞에서 k쪽까지 누적 분 = 반올림(k × 단원분 / 쪽수), 페이지 분 = 누적 차이
    → 어떻게 나눠도 조각의 합 = 단원 전체 분)
2. 날짜 d까지의 누적 목표 = 남은 분 × (d까지 가능 분 합 / 전체 가능 분)  (부족하면 가능 분 그대로)
   → 남은 분량이 기간 전체에 비례해서 퍼진다 (R7).
3. 날짜마다 누적 목표와 그날 상한 안에서 페이지를 순서대로 채운다.
4. 그날 마지막 조각이 단원(남은 구간)을 끝내지 못하고 30분 미만이면 빼고 다음 날로 넘긴다.
5. 시간은 충분한데 페이지가 남으면 목표를 단계적으로 올려 다시 배분한다 (최후엔 앞에서부터 채움).
   그래도 남으면 그 분량만큼 shortage로 보고한다 (achievable=false).
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from app.models.enums import RoundMode, Weekday
from app.schemas.plan import Feasibility

MIN_PIECE_MINUTES = 30
FINAL_REVIEW_DAYS = 2
SHORT_PERIOD_DAYS = 7  # 전체 기간이 이보다 짧으면 최종 점검 0일

_STRATEGIC_PERCENT = {1: 100, 2: 60}  # 3~5회독은 30
_STRATEGIC_REST_PERCENT = 30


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


# ---------- 단원 ----------

def leaf_chapters(nodes: Sequence[ChapterNode]) -> list[LeafChapter]:
    """트리를 order 순서로 펼쳐 하위 단원이 없는 단원만 돌려준다."""
    ids = {n.id for n in nodes}
    children: dict[int | None, list[ChapterNode]] = defaultdict(list)
    for n in nodes:
        parent = n.parent_id if n.parent_id in ids else None  # 부모가 목록에 없으면 대단원 취급
        children[parent].append(n)
    for kids in children.values():
        kids.sort(key=lambda n: (n.order, n.id))

    leaves: list[LeafChapter] = []

    def walk(node: ChapterNode, path: list[str]) -> None:
        titles = [*path, node.title]
        kids = children.get(node.id, [])
        if not kids:
            leaves.append(LeafChapter(
                node.id, " > ".join(titles), node.start_page, node.end_page,
                node.estimated_minutes,
            ))
        for kid in kids:
            walk(kid, titles)

    for root in children.get(None, []):
        walk(root, [])
    return leaves


# ---------- 회독·기간 ----------

def _round_percent(round_no: int, mode: RoundMode) -> int:
    if mode == RoundMode.FULL:
        return 100
    return _STRATEGIC_PERCENT.get(round_no, _STRATEGIC_REST_PERCENT)


def round_ratio(round_no: int, mode: RoundMode) -> float:
    return _round_percent(round_no, mode) / 100


def final_review_span(goal_start: date, exam_date: date) -> tuple[date, date] | None:
    """최종 점검 기간 (양끝 포함). 없으면 None."""
    if (exam_date - goal_start).days < SHORT_PERIOD_DAYS:
        return None
    return exam_date - timedelta(days=FINAL_REVIEW_DAYS), exam_date - timedelta(days=1)


def last_study_day(goal_start: date, exam_date: date) -> date:
    """학습을 배정할 수 있는 마지막 날 (시험 당일·최종 점검 제외)."""
    span = final_review_span(goal_start, exam_date)
    return (span[0] if span else exam_date) - timedelta(days=1)


def build_calendar(
    from_date: date,
    to_date: date,
    weekly: Mapping[Weekday, int],
    exceptions: Mapping[date, int],
) -> dict[date, int]:
    """from_date ~ to_date (양끝 포함) 날짜별 가능 분. 0분인 날도 0으로 포함."""
    cal: dict[date, int] = {}
    d = from_date
    while d <= to_date:
        cal[d] = exceptions[d] if d in exceptions else weekly.get(Weekday.from_date(d), 0)
        d += timedelta(days=1)
    return cal


# ---------- 배분 ----------

@dataclass(frozen=True)
class _Page:
    round: int
    chapter_id: int
    page: int
    minutes: int
    run: int  # 같은 회독·단원의 연속 구간 번호 (조각 경계 판단용)


def _half_up(numerator: int, denominator: int) -> int:
    """음이 아닌 분수의 반올림 (0.5 → 올림)."""
    return (2 * numerator + denominator) // (2 * denominator)


def _remaining_pages(
    chapters: Sequence[LeafChapter], rounds: int, mode: RoundMode, done: Sequence[DoneRange]
) -> list[_Page]:
    # (회독, 페이지)로 맞춘다: 배분 단위끼리는 페이지가 겹치지 않으므로, 완료 기록의 단원이
    # 나중에 하위 단원으로 쪼개져도(23) 그 페이지는 완료로 남는다.
    done_pages: dict[int, set[int]] = defaultdict(set)
    for r in done:
        done_pages[r.round].update(range(r.start_page, r.end_page + 1))

    pages: list[_Page] = []
    run = 0
    for round_no in range(1, rounds + 1):
        pct = _round_percent(round_no, mode)
        for ch in chapters:
            total = _half_up(ch.estimated_minutes * pct, 100)
            n = ch.end_page - ch.start_page + 1
            finished = done_pages[round_no]
            prev_done = True
            for k, page in enumerate(range(ch.start_page, ch.end_page + 1), start=1):
                if page in finished:
                    prev_done = True
                    continue
                if prev_done:
                    run += 1
                    prev_done = False
                minutes = _half_up(k * total, n) - _half_up((k - 1) * total, n)
                pages.append(_Page(round_no, ch.id, page, minutes, run))
    return pages


def progress_minutes(
    chapters: Sequence[LeafChapter], *, rounds: int, mode: RoundMode,
    done: Sequence[DoneRange] = (),
) -> tuple[int, int]:
    """(완료한 예상 분, 전체 예상 분). 진행률은 페이지가 아니라 예상 시간 기준."""
    total = sum(p.minutes for p in _remaining_pages(chapters, rounds, mode, ()))
    remaining = sum(p.minutes for p in _remaining_pages(chapters, rounds, mode, done))
    return total - remaining, total


def round_progress(
    chapters: Sequence[LeafChapter], *, rounds: int, mode: RoundMode,
    done: Sequence[DoneRange] = (),
) -> list[tuple[int, int, int]]:
    """회독별 (회독, 완료 분, 전체 분). R10: 회독마다 따로 계산."""
    total: dict[int, int] = defaultdict(int)
    remaining: dict[int, int] = defaultdict(int)
    for p in _remaining_pages(chapters, rounds, mode, ()):
        total[p.round] += p.minutes
    for p in _remaining_pages(chapters, rounds, mode, done):
        remaining[p.round] += p.minutes
    return [(r, total[r] - remaining[r], total[r]) for r in range(1, rounds + 1)]


def _to_tasks(day: date, pages: list[_Page]) -> list[TaskDraft]:
    tasks: list[TaskDraft] = []
    for p in pages:
        last = tasks[-1] if tasks else None
        if last and last.round == p.round and last.chapter_id == p.chapter_id \
                and last.end_page + 1 == p.page:
            tasks[-1] = TaskDraft(day, p.round, p.chapter_id, last.start_page, p.page,
                                  last.estimated_minutes + p.minutes)
        else:
            tasks.append(TaskDraft(day, p.round, p.chapter_id, p.page, p.page, p.minutes))
    return tasks


def allocate(
    chapters: Sequence[LeafChapter],
    *,
    rounds: int,
    mode: RoundMode,
    days: Mapping[date, int],
    done: Sequence[DoneRange] = (),
) -> Allocation:
    """남은 범위를 days(날짜별 가능 분)에 배분한다.

    task는 date → round → 단원 순서 → 페이지 순서로 정렬해 돌려준다.
    feasibility: remaining_minutes = 남은 예상 분 합, available_minutes = days 합.
    """
    pages = _remaining_pages(chapters, rounds, mode, done)
    remaining = sum(p.minutes for p in pages)
    available = sum(max(m, 0) for m in days.values())

    # 고르게 퍼뜨린 결과 페이지가 남으면(30분 규칙·페이지 단위 때문에) 목표를 조금씩 올려 다시 배분.
    # 마지막 시도는 target = available (앞에서부터 꽉 채움).
    target = min(remaining, available)
    best: tuple[list[TaskDraft], int] | None = None
    for attempt in range(_MAX_RETARGET):
        tasks, assigned = _fill(pages, days, target, available)
        if best is None or assigned > best[1]:
            best = (tasks, assigned)
        if assigned == remaining or target >= available:
            break
        step = remaining - assigned
        target = available if attempt == _MAX_RETARGET - 2 else min(available, target + step)
    tasks, assigned = best if best else ([], 0)

    # 시간이 모자라면 shortage = 남은 분 - 가능 분 (R11).
    # 시간은 충분한데 규칙(30분·하루 상한) 때문에 못 넣은 분량이 있으면 그 분량.
    unassigned = remaining - assigned
    shortage = remaining - available if remaining > available else unassigned
    return Allocation(
        tasks=tasks,
        feasibility=Feasibility(
            achievable=shortage == 0,
            remaining_minutes=remaining,
            available_minutes=available,
            shortage_minutes=shortage,
        ),
    )


_MAX_RETARGET = 12


def _fill(
    pages: list[_Page], days: Mapping[date, int], target: int, available: int
) -> tuple[list[TaskDraft], int]:
    """누적 목표 = target × (누적 가능 분 / available) 안에서 날짜별로 채운다.
    정수 비교로 부동소수 오차를 피한다."""
    tasks: list[TaskDraft] = []
    i = 0
    assigned = 0
    cum_available = 0
    for day in sorted(days):
        cap = days[day]
        if cap <= 0:
            continue  # R3
        cum_available += cap
        start_i, used = i, 0
        while i < len(pages):
            m = pages[i].minutes
            if used + m > cap:  # R4
                break
            if (assigned + m) * available > target * cum_available:  # R7
                break
            used += m
            assigned += m
            i += 1

        # 30분 규칙: 마지막 조각이 구간을 끝내지 못했고 30분 미만이면 다음 날로
        if i > start_i and i < len(pages) and pages[i].run == pages[i - 1].run:
            run = pages[i - 1].run
            j = i
            while j > start_i and pages[j - 1].run == run:
                j -= 1
            piece = sum(p.minutes for p in pages[j:i])
            if piece < MIN_PIECE_MINUTES:
                assigned -= piece
                i = j

        if i > start_i:
            tasks.extend(_to_tasks(day, pages[start_i:i]))
        if i >= len(pages):
            break
    return tasks, assigned
