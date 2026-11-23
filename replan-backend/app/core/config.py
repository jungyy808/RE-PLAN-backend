from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "RE:PLAN API"
    database_url: str = "postgresql+psycopg://replan:replan@localhost:5432/replan"

    # 인증 (Refresh 토큰은 시연 범위 밖)
    jwt_secret: str = "change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24

    # LLM (R1: 목차 분석만 담당). LLM_MOCK=true면 SQLD 고정 응답
    llm_mock: bool = True
    llm_api_key: str | None = None
    llm_model: str = "claude-sonnet-4-5"
    llm_timeout_seconds: float = 60.0
    # LLM 호출이 실패하면 true: SQLD 고정 응답으로 폴백(시연용) / false: TOC_ANALYSIS_FAILED(21 재시도 안내)
    llm_fallback_on_error: bool = True

    # CORS (프론트 개발 서버)
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
