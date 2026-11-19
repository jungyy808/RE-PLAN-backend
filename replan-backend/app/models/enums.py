"""데이터 형식 3장 enum. A·B 공용 — 값 변경은 둘이 합의 후에만."""
from enum import StrEnum


class StudyType(StrEnum):
    CONCEPT = "CONCEPT"
    PROBLEM = "PROBLEM"
    MIXED = "MIXED"


class Difficulty(StrEnum):
    EASY = "EASY"
    NORMAL = "NORMAL"
    HARD = "HARD"


class RoundMode(StrEnum):
    STRATEGIC = "STRATEGIC"  # 기본값 (R13)
    FULL = "FULL"


class TaskStatus(StrEnum):  # 저장 (R5)
    PLANNED = "PLANNED"
    DONE = "DONE"
    PARTIAL = "PARTIAL"
    SKIPPED = "SKIPPED"


class DayStatus(StrEnum):  # 조회 시 계산만 (R3·R12) — DB에 저장하지 않음
    PLANNED = "PLANNED"
    DONE = "DONE"
    PARTIAL = "PARTIAL"
    SKIPPED = "SKIPPED"
    OFF = "OFF"
    UNRECORDED = "UNRECORDED"


class Weekday(StrEnum):
    MON = "MON"
    TUE = "TUE"
    WED = "WED"
    THU = "THU"
    FRI = "FRI"
    SAT = "SAT"
    SUN = "SUN"

    @classmethod
    def from_date(cls, d) -> "Weekday":
        return list(cls)[d.weekday()]


class ValueSource(StrEnum):  # 06: 난이도·예상 시간이 AI 추정인지
    AI = "AI"
    USER = "USER"


class ChangeReason(StrEnum):  # R9 트리거
    PARTIAL = "PARTIAL"
    SKIP = "SKIP"
    DAY_TIME_CHANGE = "DAY_TIME_CHANGE"
    GOAL_CHANGE = "GOAL_CHANGE"
    ADJUST = "ADJUST"
