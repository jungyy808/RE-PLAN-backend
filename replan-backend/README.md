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

## A API (입력 담당)

모든 API는 `Authorization: Bearer <token>` 필요 (01·02 제외). 재계산이 일어나는 API는 응답에 `plan_change`(없으면 `null`)가 들어감.

| 화면 | API | 비고 |
|---|---|---|
| 02 회원가입 | `POST /auth/signup` → 201 | `{access_token, token_type, has_goal}`. 입력 오류는 `fields`, 중복은 `EMAIL_TAKEN` |
| 01 로그인 | `POST /auth/login` | 계정 없음·비밀번호 틀림 모두 `INVALID_CREDENTIALS`. 이메일 대소문자 무시 |
| 03 | `GET /goals` | 목표 목록 (0~1개) |
| 04 | `POST /goals` → 201 | `{goal_id, book_id}`. 기본 3회독·STRATEGIC. 시험일 ≤ 시작일이면 `INVALID_DATE_RANGE` |
| 20 | `GET /goals/{id}` | 목표 + `weekly`(08 전이면 null) + `chapter_count` + `has_plan` |
| 07·20·18 | `PATCH /goals/{id}` | `exam_date`·`target_rounds`(1~5)·`round_mode`. 바뀌면 오늘부터 재계산 → `{goal, plan_change}` |
| 08·20 | `GET`·`PUT /goals/{id}/availability` | 7개 요일 한 번에. 전부 0이면 경고 `ALL_DAYS_OFF`. 바뀌면 오늘부터 재계산 |
| 09 | `GET`·`POST /goals/{id}/exceptions`, `DELETE …/exceptions/{date}` | 같은 날짜는 덮어씀. 그 날짜부터 재계산(계획 없으면 null) |
| 17 | `PUT /goals/{id}/exceptions/{date}` | 응답에 화면 카드용 `weekly` 포함. 메모만 바뀌면 재계산 안 함 |
| 05·21 | `POST /books/{id}/toc/analyze` (multipart `images` 여러 개) | JPG·PNG·WEBP·GIF, 1~10장, 장당 10MB. 저장 안 함. `failed_images`·`failure_type` |
| 06 | `GET`·`PUT /books/{id}/chapters` | 05 응답의 `chapters`를 그대로 PUT 가능. 누락 구간은 경고 `PAGE_GAP` |
| 23 | `PATCH /chapters/{id}`, `POST /books/{id}/chapters` | 페이지·예상 시간이 바뀌고 계획이 있으면 오늘부터 재계산 |

날짜 규칙 (09·17): 학습 시작일 ~ 시험 전날만 (`INVALID_DATE_RANGE`), 오늘 이전은 `PAST_DATE_LOCKED`.

## 팀에 확인할 것

1. **단원 임시 id (05→06)** — 05 결과의 `id`는 목록 안에서만 쓰는 임시 번호이고, 하위 단원의 `parent_id`가 그 번호를 가리킴. 06 PUT은 목록 전체를 교체하고 서버가 실제 id를 새로 매김. 프론트에서 새로 추가한 대단원에 하위 단원을 붙이려면 임의의 안 겹치는 번호를 `id`로 주면 됨.
2. **계획 생성 후 06 PUT → `PLAN_EXISTS`(409, 새 에러 코드)** — task가 단원을 참조해서 전체 교체를 하면 DB가 막음. 계획이 생긴 뒤 목차 수정은 23(PATCH·POST)만.
3. **LLM 실패 시 처리** — `LLM_FALLBACK_ON_ERROR=true`(기본)면 SQLD 고정 응답, `false`면 `TOC_ANALYSIS_FAILED`(502)로 21 재시도 안내.
4. **LLM SDK** — 일단 Anthropic SDK (`llm/toc.py`의 `_analyze_with_llm`만 바꾸면 교체 가능).
5. **목표 여러 개** — 막지 않음. 프론트는 `GET /goals`의 첫 번째 목표를 쓰면 됨.
