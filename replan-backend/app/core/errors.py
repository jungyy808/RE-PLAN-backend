"""공통 에러 형식 (데이터 형식 2장).

실패는 모두 {"error": {"code", "message", "fields"?}} 하나로 통일한다.
화면은 message를 그대로 보여주고, 분기는 code로 한다.
"""
from enum import StrEnum

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    UNAUTHORIZED = "UNAUTHORIZED"
    EMAIL_TAKEN = "EMAIL_TAKEN"
    NOT_FOUND = "NOT_FOUND"
    INVALID_DATE_RANGE = "INVALID_DATE_RANGE"
    PAST_DATE_LOCKED = "PAST_DATE_LOCKED"
    PAGE_OVERLAP = "PAGE_OVERLAP"
    PAGE_OUT_OF_RANGE = "PAGE_OUT_OF_RANGE"
    NO_CHAPTERS = "NO_CHAPTERS"
    TOC_ANALYSIS_FAILED = "TOC_ANALYSIS_FAILED"
    ANALYSIS_IN_PROGRESS = "ANALYSIS_IN_PROGRESS"
    RECALC_IN_PROGRESS = "RECALC_IN_PROGRESS"
    PLAN_EXISTS = "PLAN_EXISTS"  # A 추가: 계획 생성 후 06 전체 교체 시도


HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_ERROR: 422,
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.EMAIL_TAKEN: 409,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.INVALID_DATE_RANGE: 422,
    ErrorCode.PAST_DATE_LOCKED: 409,
    ErrorCode.PAGE_OVERLAP: 422,
    ErrorCode.PAGE_OUT_OF_RANGE: 422,
    ErrorCode.NO_CHAPTERS: 409,
    ErrorCode.TOC_ANALYSIS_FAILED: 502,
    ErrorCode.ANALYSIS_IN_PROGRESS: 409,
    ErrorCode.RECALC_IN_PROGRESS: 409,
    ErrorCode.PLAN_EXISTS: 409,
}

DEFAULT_MESSAGE: dict[ErrorCode, str] = {
    ErrorCode.VALIDATION_ERROR: "입력값을 확인해 주세요.",
    ErrorCode.INVALID_CREDENTIALS: "이메일 또는 비밀번호가 올바르지 않습니다.",
    ErrorCode.UNAUTHORIZED: "로그인이 필요합니다.",
    ErrorCode.EMAIL_TAKEN: "이미 가입된 이메일입니다.",
    ErrorCode.NOT_FOUND: "요청한 항목을 찾을 수 없습니다.",
    ErrorCode.INVALID_DATE_RANGE: "날짜 범위가 올바르지 않습니다.",
    ErrorCode.PAST_DATE_LOCKED: "지난 날짜는 변경할 수 없습니다.",
    ErrorCode.PAGE_OVERLAP: "단원 페이지 범위가 겹칩니다.",
    ErrorCode.PAGE_OUT_OF_RANGE: "페이지가 범위를 벗어났습니다.",
    ErrorCode.NO_CHAPTERS: "단원을 먼저 등록해 주세요.",
    ErrorCode.TOC_ANALYSIS_FAILED: "목차 분석에 실패했습니다. 잠시 후 다시 시도해 주세요.",
    ErrorCode.ANALYSIS_IN_PROGRESS: "목차를 분석하는 중입니다.",
    ErrorCode.RECALC_IN_PROGRESS: "계획을 다시 계산하는 중입니다. 잠시 후 다시 시도해 주세요.",
    ErrorCode.PLAN_EXISTS: "계획이 만들어진 뒤에는 목차 전체를 다시 저장할 수 없어요. 단원 정보 수정에서 바꿔 주세요.",
}


class AppError(Exception):
    """라우터·서비스에서 raise AppError(ErrorCode.X, fields={...}) 로 사용."""

    def __init__(
        self,
        code: ErrorCode,
        message: str | None = None,
        fields: dict[str, str] | None = None,
    ):
        self.code = code
        self.message = message or DEFAULT_MESSAGE[code]
        self.fields = fields
        super().__init__(self.message)


def error_body(code: ErrorCode, message: str, fields: dict[str, str] | None = None) -> dict:
    err: dict = {"code": code.value, "message": message}
    if fields:  # fields는 입력란별 오류가 있을 때만 넣는다
        err["fields"] = fields
    return {"error": err}


def _field_name(loc: tuple) -> str:
    # ("body", "password_confirm") → "password_confirm", ("body", "weekly", "MON") → "weekly.MON"
    parts = [str(p) for p in loc if p not in ("body", "query", "path", "header")]
    return ".".join(parts) or "_"


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=HTTP_STATUS[exc.code],
        content=error_body(exc.code, exc.message, exc.fields),
    )


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields: dict[str, str] = {}
    for e in exc.errors():
        name = _field_name(tuple(e.get("loc", ())))
        msg = e.get("msg", "올바르지 않은 값입니다.").removeprefix("Value error, ")
        fields.setdefault(name, msg)
    code = ErrorCode.VALIDATION_ERROR
    return JSONResponse(status_code=422, content=error_body(code, DEFAULT_MESSAGE[code], fields))


async def http_error_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {401: ErrorCode.UNAUTHORIZED, 404: ErrorCode.NOT_FOUND}.get(exc.status_code)
    if code is None:
        body = {"error": {"code": "HTTP_ERROR", "message": str(exc.detail)}}
        return JSONResponse(status_code=exc.status_code, content=body)
    return JSONResponse(status_code=exc.status_code, content=error_body(code, DEFAULT_MESSAGE[code]))


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
