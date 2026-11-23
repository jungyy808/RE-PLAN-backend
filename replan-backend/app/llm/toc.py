"""05 목차 분석 — LLM은 목차 분석만 담당한다 (R1). 일정 생성은 절대 맡기지 않음.

- 이미지는 저장하지 않는다 (메모리에서 바로 LLM으로 전달).
- 출력은 Pydantic 스키마(TocImageResult)로 강제·검증한다.
- LLM_MOCK=true 이거나 호출이 실패하면 SQLD 고정 응답으로 폴백한다.
  (일시적 오류를 화면에 TOC_ANALYSIS_FAILED로 보여줄지, 폴백할지는 fallback 인자로 선택)
"""
import base64
import logging

from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.llm.mock_sqld import sqld_mock
from app.schemas.chapter import ChapterIn, TocAnalysis

log = logging.getLogger(__name__)


class TocImageResult(BaseModel):
    """이미지 한 장에 대한 LLM 출력 스키마."""

    is_toc: bool  # 목차가 아닌 사진이면 False → 인식 실패 (21)
    chapters: list[ChapterIn]


SYSTEM_PROMPT = """너는 교재 목차 이미지를 구조화하는 도구다.
이미지에서 대단원과 하위 단원을 읽어 JSON으로만 답한다.
- id는 1부터 매기는 임시 번호, 하위 단원의 parent_id는 대단원의 임시 id
- order는 같은 부모 안에서의 순서(1부터)
- start_page/end_page는 정수. 끝 페이지가 안 보이면 다음 단원 시작 페이지 - 1
- study_type: CONCEPT / PROBLEM / MIXED, difficulty: EASY / NORMAL / HARD
- estimated_minutes: 분량과 난이도로 추정한 예상 학습 시간(분, 정수)
- 목차가 아닌 이미지면 is_toc=false, chapters=[]
날짜나 학습 일정은 절대 만들지 않는다."""


def analyze_toc(images: list[tuple[bytes, str]], *, fallback: bool | None = None) -> TocAnalysis:
    """images: (바이트, media_type) 목록, 화면에서 정한 순서 그대로.
    fallback을 생략하면 LLM_FALLBACK_ON_ERROR 설정을 따른다."""
    s = get_settings()
    if fallback is None:
        fallback = s.llm_fallback_on_error
    if s.llm_mock or not s.llm_api_key:
        return sqld_mock()

    try:
        return _analyze_with_llm(images)
    except Exception:  # noqa: BLE001 — SDK 오류·타임아웃·스키마 불일치 모두
        log.exception("TOC analysis failed")
        if fallback:
            return sqld_mock()
        raise AppError(ErrorCode.TOC_ANALYSIS_FAILED)


def _analyze_with_llm(images: list[tuple[bytes, str]]) -> TocAnalysis:
    import anthropic  # 공식 SDK. 다른 SDK로 바꾸면 이 함수만 교체

    s = get_settings()
    client = anthropic.Anthropic(api_key=s.llm_api_key, timeout=s.llm_timeout_seconds)
    schema = TocImageResult.model_json_schema()

    merged: list[ChapterIn] = []
    failed: list[int] = []
    for idx, (data, media_type) in enumerate(images, start=1):
        resp = client.messages.create(
            model=s.llm_model,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            tools=[{"name": "submit_toc", "description": "목차 분석 결과", "input_schema": schema}],
            tool_choice={"type": "tool", "name": "submit_toc"},
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {
                        "type": "base64", "media_type": media_type,
                        "data": base64.b64encode(data).decode(),
                    }},
                    {"type": "text", "text": f"{idx}번째 목차 이미지입니다."},
                ],
            }],
        )
        tool_input = next((b.input for b in resp.content if b.type == "tool_use"), None)
        try:
            result = TocImageResult.model_validate(tool_input)
        except ValidationError:
            failed.append(idx)
            continue
        if not result.is_toc or not result.chapters:
            failed.append(idx)
            continue
        merged.extend(_renumber(result.chapters, offset=len(merged)))

    failure_type = None
    if failed:
        failure_type = "ALL" if len(failed) == len(images) else "PARTIAL"
    return TocAnalysis(chapters=merged, failed_images=failed, failure_type=failure_type)


def _renumber(chapters: list[ChapterIn], offset: int) -> list[ChapterIn]:
    """이미지마다 1부터 매긴 임시 id를 전체 목록 기준으로 이어 붙인다."""
    id_map = {c.id: offset + i for i, c in enumerate(chapters, start=1)}
    return [
        c.model_copy(update={
            "id": id_map[c.id],
            "parent_id": id_map.get(c.parent_id) if c.parent_id is not None else None,
        })
        for c in chapters
    ]
