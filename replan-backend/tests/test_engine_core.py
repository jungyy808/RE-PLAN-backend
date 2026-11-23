"""엔진 순수 함수 테스트 (3단계, 구현 전 작성).

예상 시간은 페이지 비율로 나눈다: 단원 앞에서 k쪽까지의 누적 분 = round(k × 단원분 / 쪽수),
조각의 분 = 누적(끝) - 누적(시작-1). 그래서 조각을 합치면 항상 단원 전체 분과 같다.
"""
from collections import defaultdict
from datetime import date, timedelta

import pytest

from app.engine.core import (
    ChapterNode,
    DoneRange,
    LeafChapter,
    allocate,
    build_calendar,
    final_review_span,
    last_study_day,
    leaf_chapters,
    round_ratio,
)
from app.models.enums import RoundMode, Weekday

D0 = date(2026, 11, 16)  # 월요일


def days_from(start: date, caps: list[int]) -> dict[date, int]:
    return {start + timedelta(days=i): c for i, c in enumerate(caps)}


def per_day_minutes(tasks) -> dict[date, int]:
    out: dict[date, int] = defaultdict(int)
    for t in tasks:
        out[t.date] += t.estimated_minutes
    return out


def pages_of(tasks, round_no: int, chapter_id: int) -> list[int]:
    pages: list[int] = []
    for t in tasks:
        if t.round == round_no and t.chapter_id == chapter_id:
            pages.extend(range(t.start_page, t.end_page + 1))
    return pages


def as_tuples(tasks):
    return [(t.date, t.round, t.chapter_id, t.start_page, t.end_page, t.estimated_minutes)
            for t in tasks]


# ---------- leaf 단원 ----------

def test_leaf_chapters_from_tree_sorted_by_order():
    nodes = [  # 일부러 순서를 섞어서 넣는다
        ChapterNode(4, None, 2, "SQL 기본", 61, 90, 120),
        ChapterNode(3, 1, 2, "데이터 모델과 성능", 31, 60, 150),
        ChapterNode(1, None, 1, "데이터 모델링의 이해", 1, 60, 300),
        ChapterNode(2, 1, 1, "데이터 모델의 이해", 1, 30, 150),
    ]
    leaves = leaf_chapters(nodes)
    assert [(c.id, c.title) for c in leaves] == [
        (2, "데이터 모델링의 이해 > 데이터 모델의 이해"),
        (3, "데이터 모델링의 이해 > 데이터 모델과 성능"),
        (4, "SQL 기본"),  # 하위 단원 없는 대단원은 그 자체가 leaf
    ]


def test_leaf_chapters_flat_list():
    nodes = [
        ChapterNode(11, None, 2, "B", 11, 20, 60),
        ChapterNode(10, None, 1, "A", 1, 10, 60),
    ]
    assert [(c.id, c.title) for c in leaf_chapters(nodes)] == [(10, "A"), (11, "B")]


# ---------- 가능 시간 (R2·R3) ----------

WEEKLY = {
    Weekday.MON: 60, Weekday.TUE: 60, Weekday.WED: 60, Weekday.THU: 60,
    Weekday.FRI: 60, Weekday.SAT: 180, Weekday.SUN: 0,
}


def test_calendar_weekly_default_and_exceptions():
    cal = build_calendar(
        D0, D0 + timedelta(days=6), WEEKLY,
        {date(2026, 11, 18): 0, date(2026, 11, 22): 120},
    )
    assert cal == {
        date(2026, 11, 16): 60,
        date(2026, 11, 17): 60,
        date(2026, 11, 18): 0,    # 예외로 0분 → 학습 불가일
        date(2026, 11, 19): 60,
        date(2026, 11, 20): 60,
        date(2026, 11, 21): 180,
        date(2026, 11, 22): 120,  # 일요일 기본 0분이지만 예외가 우선
    }


def test_zero_minute_days_get_no_tasks():
    cal = build_calendar(
        D0, D0 + timedelta(days=6), WEEKLY,
        {date(2026, 11, 18): 0, date(2026, 11, 22): 120},
    )
    ch = [LeafChapter(1, "A", 1, 100, 1000)]  # 시간 부족 → 모든 날을 꽉 채우려 함
    result = allocate(ch, rounds=1, mode=RoundMode.FULL, days=cal)
    used = per_day_minutes(result.tasks)
    assert date(2026, 11, 18) not in used
    assert date(2026, 11, 22) in used
    assert result.feasibility.available_minutes == 540  # 0분인 날은 더해도 0


# ---------- 하루 상한·순서 (R4·R7) ----------

def test_daily_cap_respected():
    ch = [
        LeafChapter(1, "A", 1, 37, 170),
        LeafChapter(2, "B", 38, 70, 230),
        LeafChapter(3, "C", 71, 90, 95),
    ]
    caps = [90, 45, 0, 120, 60, 200, 75, 30, 150, 100]
    days = days_from(D0, caps)
    result = allocate(ch, rounds=2, mode=RoundMode.STRATEGIC, days=days)
    for d, used in per_day_minutes(result.tasks).items():
        assert used <= days[d], d


def test_order_and_pages_preserved():
    ch = [
        LeafChapter(1, "A", 1, 37, 170),
        LeafChapter(2, "B", 38, 70, 230),
        LeafChapter(3, "C", 71, 90, 95),
    ]
    days = days_from(D0, [120] * 20)
    result = allocate(ch, rounds=2, mode=RoundMode.STRATEGIC, days=days)

    # 진행 순서: (회독, 단원 순서, 페이지)가 날짜를 따라 줄어들지 않는다
    index = {c.id: i for i, c in enumerate(ch)}
    keys = [(t.round, index[t.chapter_id], t.start_page) for t in result.tasks]
    assert keys == sorted(keys)
    assert [t.date for t in result.tasks] == sorted(t.date for t in result.tasks)

    # 회독·단원마다 모든 페이지가 정확히 한 번, 오름차순
    for r in (1, 2):
        for c in ch:
            assert pages_of(result.tasks, r, c.id) == list(range(c.start_page, c.end_page + 1))


def test_spread_until_last_day_not_front_loaded():
    """R7: 100분을 60분짜리 10일에 → 첫날에 몰지 않고 마지막 날까지 퍼진다."""
    ch = [LeafChapter(1, "A", 1, 100, 100)]
    days = days_from(D0, [60] * 10)
    result = allocate(ch, rounds=1, mode=RoundMode.FULL, days=days)
    used = per_day_minutes(result.tasks)
    assert max(used.values()) <= 30
    assert max(used) == D0 + timedelta(days=9)
    assert pages_of(result.tasks, 1, 1) == list(range(1, 101))


# ---------- 30분 미만 조각 이월 ----------

def test_split_piece_under_30_moves_to_next_day():
    # 1일차 목표 90분: A 80분 다음 B를 10분만 넣게 되면 → 넣지 않고 B는 다음 날 통째로
    ch = [LeafChapter(1, "A", 1, 8, 80), LeafChapter(2, "B", 9, 18, 100)]
    days = days_from(D0, [100, 100])
    result = allocate(ch, rounds=1, mode=RoundMode.FULL, days=days)
    assert as_tuples(result.tasks) == [
        (D0, 1, 1, 1, 8, 80),
        (D0 + timedelta(days=1), 1, 2, 9, 18, 100),
    ]


def test_split_piece_of_30_or_more_is_kept():
    ch = [LeafChapter(1, "A", 1, 4, 40), LeafChapter(2, "B", 5, 18, 140)]
    days = days_from(D0, [100, 100])
    result = allocate(ch, rounds=1, mode=RoundMode.FULL, days=days)
    assert as_tuples(result.tasks) == [
        (D0, 1, 1, 1, 4, 40),
        (D0, 1, 2, 5, 9, 50),
        (D0 + timedelta(days=1), 1, 2, 10, 18, 90),
    ]


def test_small_whole_chapter_under_30_is_not_a_split():
    ch = [LeafChapter(1, "A", 1, 2, 20)]
    result = allocate(ch, rounds=1, mode=RoundMode.FULL, days=days_from(D0, [60]))
    assert as_tuples(result.tasks) == [(D0, 1, 1, 1, 2, 20)]


# ---------- 회독 비율 (R13) ----------

def test_round_ratio_values():
    assert [round_ratio(r, RoundMode.STRATEGIC) for r in range(1, 6)] == [1.0, 0.6, 0.3, 0.3, 0.3]
    assert [round_ratio(r, RoundMode.FULL) for r in range(1, 6)] == [1.0] * 5


@pytest.mark.parametrize(("mode", "expected"), [
    (RoundMode.STRATEGIC, {1: 100, 2: 60, 3: 30}),
    (RoundMode.FULL, {1: 100, 2: 100, 3: 100}),
])
def test_round_ratio_applied(mode, expected):
    ch = [LeafChapter(1, "A", 1, 10, 100)]
    result = allocate(ch, rounds=3, mode=mode, days=days_from(D0, [120] * 10))
    per_round: dict[int, int] = defaultdict(int)
    for t in result.tasks:
        per_round[t.round] += t.estimated_minutes
    assert dict(per_round) == expected
    assert result.feasibility.remaining_minutes == sum(expected.values())


# ---------- 최종 점검 (R13) ----------

def test_final_review_two_days_before_exam():
    start, exam = date(2026, 10, 29), date(2026, 12, 12)
    assert final_review_span(start, exam) == (date(2026, 12, 10), date(2026, 12, 11))
    assert last_study_day(start, exam) == date(2026, 12, 9)


def test_final_review_with_exactly_seven_days():
    start, exam = date(2026, 12, 5), date(2026, 12, 12)
    assert final_review_span(start, exam) == (date(2026, 12, 10), date(2026, 12, 11))


def test_short_period_has_no_final_review():
    start, exam = date(2026, 12, 6), date(2026, 12, 12)  # 6일
    assert final_review_span(start, exam) is None
    assert last_study_day(start, exam) == date(2026, 12, 11)  # 시험 당일만 제외


def test_no_tasks_in_final_review():
    start, exam = date(2026, 10, 29), date(2026, 12, 12)
    cal = build_calendar(start, last_study_day(start, exam), {d: 60 for d in Weekday}, {})
    ch = [LeafChapter(1, "A", 1, 300, 5000)]  # 시간 부족 → 가능한 날을 전부 씀
    result = allocate(ch, rounds=1, mode=RoundMode.FULL, days=cal)
    assert max(t.date for t in result.tasks) == date(2026, 12, 9)


# ---------- 시간 부족 (R11) ----------

def test_shortage_reports_without_changing_goal():
    ch = [LeafChapter(1, "A", 1, 30, 300)]
    days = days_from(D0, [100, 100])
    result = allocate(ch, rounds=1, mode=RoundMode.FULL, days=days)
    f = result.feasibility
    assert (f.achievable, f.remaining_minutes, f.available_minutes, f.shortage_minutes) == (
        False, 300, 200, 100
    )
    # 들어가는 만큼은 순서대로 배정하고 하루 상한을 지킨다
    assert as_tuples(result.tasks) == [
        (D0, 1, 1, 1, 10, 100),
        (D0 + timedelta(days=1), 1, 1, 11, 20, 100),
    ]


def test_enough_time_is_achievable():
    ch = [LeafChapter(1, "A", 1, 10, 100)]
    f = allocate(ch, rounds=1, mode=RoundMode.FULL, days=days_from(D0, [60, 60])).feasibility
    assert (f.achievable, f.remaining_minutes, f.available_minutes, f.shortage_minutes) == (
        True, 100, 120, 0
    )


def test_no_chapters_gives_empty_plan():
    result = allocate([], rounds=3, mode=RoundMode.STRATEGIC, days=days_from(D0, [60]))
    assert result.tasks == []
    assert result.feasibility.achievable and result.feasibility.remaining_minutes == 0


# ---------- 완료 범위 유지 (R6·R10) — 기획서 예시 ----------

SELECT = LeafChapter(6, "SQL 기본 > SELECT문", 91, 115, 120)


def test_spec_example_partial_then_reallocate():
    """10/29에 91~115p(120분) 배정 → 100p까지 완료 → 101~115p가 10/30 이후로, 91~100p는 재배정 안 됨."""
    done = [DoneRange(round=1, chapter_id=6, start_page=91, end_page=100)]
    days = days_from(date(2026, 10, 30), [120] * 5)
    result = allocate([SELECT], rounds=1, mode=RoundMode.FULL, days=days, done=done)

    assert pages_of(result.tasks, 1, 6) == list(range(101, 116))
    assert min(t.date for t in result.tasks) >= date(2026, 10, 30)
    # 25쪽 120분 → 100p까지 누적 48분, 남은 15쪽 = 72분
    assert sum(t.estimated_minutes for t in result.tasks) == 72
    assert result.feasibility.remaining_minutes == 72


def test_done_range_is_per_round():
    done = [DoneRange(round=1, chapter_id=6, start_page=91, end_page=100)]
    days = days_from(date(2026, 10, 30), [120] * 5)
    result = allocate([SELECT], rounds=2, mode=RoundMode.FULL, days=days, done=done)
    assert pages_of(result.tasks, 1, 6) == list(range(101, 116))
    assert pages_of(result.tasks, 2, 6) == list(range(91, 116))  # 2회독은 처음부터


def test_fully_done_chapter_is_skipped():
    done = [DoneRange(round=1, chapter_id=6, start_page=91, end_page=115)]
    result = allocate([SELECT], rounds=1, mode=RoundMode.FULL,
                      days=days_from(D0, [120]), done=done)
    assert result.tasks == []
    assert result.feasibility.remaining_minutes == 0


def test_done_pages_count_even_if_chapter_was_split():
    """완료 기록의 단원이 나중에 하위 단원으로 쪼개져도(23 단원 추가) 그 페이지는 완료로 본다.
    배분 단위끼리는 페이지가 겹치지 않으므로 (회독, 페이지)로 맞춘다."""
    from app.engine.core import progress_minutes

    leaves = [LeafChapter(11, "A > A-1", 1, 10, 100)]  # 원래 단원 1(1~10p)이 11로 쪼개짐
    done = [DoneRange(1, 1, 1, 4)]  # 완료 기록은 옛 단원 id 1
    assert progress_minutes(leaves, rounds=1, mode=RoundMode.FULL, done=done) == (40, 100)
    result = allocate(leaves, rounds=1, mode=RoundMode.FULL, done=done,
                      days=days_from(D0, [100, 100]))
    assert min(t.start_page for t in result.tasks) == 5
