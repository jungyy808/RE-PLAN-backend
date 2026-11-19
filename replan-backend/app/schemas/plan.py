"""B 담당 스키마 — A가 응답에 plan_change를 넣으려면 형식이 필요해서 데이터 형식 4장 그대로 초안만 둠.

B가 Task·진도 기록 스키마를 추가하고 이 파일을 가져가면 됨.
"""
import datetime as dt

from pydantic import BaseModel

from app.models.enums import ChangeReason


class Feasibility(BaseModel):  # R11
    achievable: bool
    remaining_minutes: int
    available_minutes: int
    shortage_minutes: int


class PreservedRange(BaseModel):
    round: int
    start_page: int
    end_page: int


class ChangedTask(BaseModel):
    chapter_title: str
    start_page: int
    end_page: int
    estimated_minutes: int


class DayChange(BaseModel):
    date: dt.date
    before: list[ChangedTask]
    after: list[ChangedTask]


class PlanChange(BaseModel):
    """12·13·17·18·20·22 응답의 plan_change 키. 재계산이 없으면 null."""

    version: int
    reason: ChangeReason
    from_date: dt.date
    preserved: list[PreservedRange] = []
    changes: list[DayChange] = []  # 바뀐 날짜만
    feasibility: Feasibility
