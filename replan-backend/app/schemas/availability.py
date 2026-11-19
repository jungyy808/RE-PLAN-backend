import datetime as dt

from pydantic import BaseModel, Field, field_validator

from app.models.enums import Weekday
from app.schemas.common import WarningItem

Minutes = Field(ge=0, le=1440)  # 음수·24시간 초과 거부 (08)


class WeeklyAvailability(BaseModel):  # 08 PUT 요청/응답
    weekly: dict[Weekday, int]

    @field_validator("weekly")
    @classmethod
    def all_seven_days(cls, v: dict[Weekday, int]) -> dict[Weekday, int]:
        missing = [d.value for d in Weekday if d not in v]
        if missing:
            raise ValueError(f"요일 7개를 모두 보내야 합니다. 빠진 요일: {', '.join(missing)}")
        bad = [d.value for d, m in v.items() if not 0 <= m <= 1440]
        if bad:
            raise ValueError(f"0~1440분 사이여야 합니다: {', '.join(bad)}")
        # 응답 순서를 MON~SUN으로 고정
        return {d: v[d] for d in Weekday}


class WeeklyAvailabilitySaved(WeeklyAvailability):
    warnings: list[WarningItem] = []  # ALL_DAYS_OFF


class ScheduleExceptionIn(BaseModel):  # 09 POST, 17 PUT
    date: dt.date
    available_minutes: int = Minutes
    memo: str | None = Field(default=None, max_length=200)


class ScheduleExceptionRead(ScheduleExceptionIn):
    pass
