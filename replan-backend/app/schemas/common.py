from pydantic import BaseModel


class ErrorDetail(BaseModel):
    code: str
    message: str
    fields: dict[str, str] | None = None


class ErrorResponse(BaseModel):
    """모든 실패 응답의 형식. OpenAPI 문서용."""

    error: ErrorDetail


class WarningItem(BaseModel):
    """저장은 하되 알려줄 것 — 성공 응답의 warnings: [...] 에 넣는다.

    예: 06 PAGE_GAP(누락 구간), 08 ALL_DAYS_OFF(일주일 전체 0)
    """

    code: str
    message: str
