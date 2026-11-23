import datetime as dt

from pydantic import BaseModel, Field, field_validator

from app.models.enums import Weekday
from app.schemas.common import WarningItem
from app.schemas.plan import PlanChange


class WeeklyAvailability(BaseModel):  # 08 PUT 요청, GET 응답
    weekly: dict[Weekday, int]

    @field_validator("weekly")
    @classmethod
    def all_seven_days(cls, v: dict[Weekday, int]) -> dict[Weekday, int]:
        missing = [d.value for d in Weekday if d not in v]
        if missing:
            raise ValueError(f"요일 7개를 모두 보내야 합니다. 빠진 요일: {', '.join(missing)}")
        bad = [d.value for d, m in v.items() if not 0 <= m <= 1440]  # 음수·24시간 초과 거부
        if bad:
            raise ValueError(f"0~1440분 사이여야 합니다: {', '.join(bad)}")
        return {d: v[d] for d in Weekday}  # 응답 순서를 MON~SUN으로 고정


class WeeklyAvailabilitySaved(WeeklyAvailability):  # 08·20 PUT 응답
    warnings: list[WarningItem] = []  # ALL_DAYS_OFF
    plan_change: PlanChange | None = None


class ScheduleExceptionIn(BaseModel):  # 09 POST
    date: dt.date
    available_minutes: int = Field(ge=0, le=1440)
    memo: str | None = Field(default=None, max_length=200)


class ScheduleExceptionUpdate(BaseModel):  # 17 PUT /exceptions/{date} — 날짜는 경로에
    available_minutes: int = Field(ge=0, le=1440)
    memo: str | None = Field(default=None, max_length=200)


class ScheduleExceptionRead(ScheduleExceptionIn):
    pass


class ScheduleExceptionList(BaseModel):  # 09 목록 (날짜순)
    exceptions: list[ScheduleExceptionRead]


class ScheduleExceptionSaved(BaseModel):  # 09 POST · 17 PUT 응답
    exception: ScheduleExceptionRead
    weekly: dict[Weekday, int] | None  # 17 화면 카드용 요일별 기본 시간 (08 전이면 null)
    plan_change: PlanChange | None


class ScheduleExceptionDeleted(BaseModel):  # 09 DELETE 응답
    date: dt.date
    plan_change: PlanChange | None
