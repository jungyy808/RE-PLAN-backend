"""모든 모델을 여기서 import해야 init_db()의 create_all에 잡힌다.

A 담당: users, study_goals, books, chapters, goal_availability, schedule_exceptions
B 담당: study_plans, study_tasks, study_logs, plan_change_logs → B가 파일 추가 후 아래에 import
"""
from app.models.availability import GoalAvailability, ScheduleException
from app.models.book import Book, Chapter
from app.models.goal import StudyGoal
from app.models.plan import PlanChangeLog, StudyLog, StudyPlan, StudyTask  # B
from app.models.user import User

__all__ = [
    "User",
    "StudyGoal",
    "Book",
    "Chapter",
    "GoalAvailability",
    "ScheduleException",
    "StudyPlan",
    "StudyTask",
    "StudyLog",
    "PlanChangeLog",
]
