"""'오늘'은 항상 서버가 Asia/Seoul 기준으로 판단한다 (데이터 형식 1장)."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

SEOUL = ZoneInfo("Asia/Seoul")


def now_seoul() -> datetime:
    return datetime.now(SEOUL)


def today_seoul() -> date:
    return now_seoul().date()
