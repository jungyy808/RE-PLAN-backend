"""SQLD 교재 목차 고정 응답 — LLM_MOCK=true이거나 LLM 호출 실패 시 사용 (05).

페이지는 시연용 가상값. 기획서 예시(SQL 기본 > SELECT문 91–115p, JOIN 116–140p)에 맞춤.
id/parent_id는 목록 안에서만 쓰는 임시 번호 (schemas.chapter.ChapterIn 참고).
"""
from app.models.enums import Difficulty as D
from app.models.enums import StudyType as T
from app.schemas.chapter import ChapterIn, TocAnalysis

_ROWS = [
    # id, parent, order, title, start, end, type, diff, minutes
    (1, None, 1, "데이터 모델링의 이해", 1, 60, T.CONCEPT, D.NORMAL, 300),
    (2, 1, 1, "데이터 모델의 이해", 1, 30, T.CONCEPT, D.NORMAL, 150),
    (3, 1, 2, "데이터 모델과 성능", 31, 60, T.CONCEPT, D.HARD, 150),
    (4, None, 2, "SQL 기본", 61, 160, T.MIXED, D.NORMAL, 540),
    (5, 4, 1, "관계형 데이터베이스 개요", 61, 90, T.CONCEPT, D.EASY, 120),
    (6, 4, 2, "SELECT문", 91, 115, T.MIXED, D.NORMAL, 120),
    (7, 4, 3, "JOIN", 116, 140, T.MIXED, D.NORMAL, 120),
    (8, 4, 4, "함수와 GROUP BY", 141, 160, T.MIXED, D.NORMAL, 180),
    (9, None, 3, "SQL 활용", 161, 240, T.MIXED, D.HARD, 480),
    (10, 9, 1, "서브쿼리", 161, 190, T.MIXED, D.HARD, 180),
    (11, 9, 2, "윈도우 함수", 191, 215, T.MIXED, D.HARD, 150),
    (12, 9, 3, "관리 구문 (DML·TCL·DDL·DCL)", 216, 240, T.CONCEPT, D.NORMAL, 150),
    (13, None, 4, "기출 모의고사", 241, 300, T.PROBLEM, D.HARD, 360),
]


def sqld_mock() -> TocAnalysis:
    chapters = [
        ChapterIn(
            id=i, parent_id=p, order=o, title=t, start_page=s, end_page=e,
            study_type=st, difficulty=d, estimated_minutes=m,
        )
        for i, p, o, t, s, e, st, d, m in _ROWS
    ]
    return TocAnalysis(chapters=chapters, failed_images=[], failure_type=None)
