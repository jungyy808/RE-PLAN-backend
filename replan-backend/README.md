# RE:PLAN Backend

Python 3.12 · FastAPI · PostgreSQL + SQLAlchemy 2.0 · Pydantic v2 · PyJWT + bcrypt · pytest · Docker

## 실행

```bash
cp .env.example .env
docker compose up --build          # API :8000, Postgres :5432
# http://localhost:8000/docs        Swagger
# http://localhost:8000/health
docker compose exec api pytest     # 테스트
```

Docker 없이 실행하기: `python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements-dev.txt`
→ `pytest` (SQLite 메모리 DB로 실행돼서 Postgres가 없어도 됨) / `uvicorn app.main:app --reload` (Postgres 필요)

테이블은 앱이 시작될 때 `create_all`로 만들어집니다 (마이그레이션 도구는 시연 범위 밖이라 안 씀).
모델을 바꿨으면 `docker compose down -v`로 DB를 지우고 다시 띄우면 됩니다.

## 구조

```
app/
  main.py               앱 생성, CORS, 에러 핸들러, 라우터 등록
  core/
    config.py           환경변수 (.env)
    errors.py           ErrorCode·HTTP 상태 표, AppError, 422 → VALIDATION_ERROR 변환
    security.py         bcrypt 해시, JWT 발급·검증
    time.py             today_seoul() — '오늘'은 항상 이 함수로
  db/                   Base, 세션, init_db
  models/
    enums.py            데이터 형식 3장 enum (A·B 공용)
    user.py goal.py book.py availability.py   ← A 담당 테이블
    (plan.py)           ← B가 추가: study_plans, study_tasks, study_logs, plan_change_logs
  schemas/
    common.py auth.py goal.py chapter.py availability.py   ← A
    plan.py             Feasibility, PlanChange 초안 (B가 가져가서 Task 등 추가)
  api/
    deps.py             get_db, CurrentUser, get_owned_goal (남의 ID → NOT_FOUND)
    routes/             health만 있음. 화면별 라우터를 여기에 추가
  engine/__init__.py    recalculate_plan / create_plan — A↔B 유일한 접점 (B 구현 전까지 stub)
  llm/
    toc.py              05 목차 분석 (스키마 강제, R1)
    mock_sqld.py        SQLD 고정 응답
tests/
```

## 규칙 (요약)

- 실패: `raise AppError(ErrorCode.X, fields={...})` → `{"error": {"code", "message", "fields"?}}`
- 경고: 성공 응답의 `warnings: [{"code", "message"}]`
- 시간은 분 단위 정수 (`*_minutes`), 날짜는 `YYYY-MM-DD`, '오늘'은 `today_seoul()`
- A가 재계산할 때: 저장 → `recalculate_plan(...)` → commit (한 트랜잭션). 반환값은 응답의 `plan_change`에 그대로 넣음
- `LLM_MOCK=true`(기본값)면 05가 항상 SQLD 목차를 반환

## 팀에 확인할 것

1. **단원 임시 id** — 05 분석 결과에는 아직 DB id가 없어서, `id`를 목록 안에서만 쓰는 임시 번호로 두고 하위 단원의 `parent_id`가 그 번호를 가리키게 했음. 06 PUT은 목록 전체를 교체하고 서버가 실제 id를 새로 매김. 프론트와 맞춰야 함.
2. **LLM 실패 시 처리** — 05 명세는 "실패하면 SQLD로 폴백", 21 명세는 "타임아웃·스키마 불일치면 재시도 안내"라서 서로 다름. `analyze_toc(..., fallback=True)` 인자로 둘 다 가능하게 해둠. 시연 중엔 폴백, 개발 중엔 False 추천.
3. **LLM SDK** — 일단 Anthropic SDK로 넣어둠 (`llm/toc.py`의 `_analyze_with_llm`만 바꾸면 교체 가능).
