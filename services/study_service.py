from datetime import datetime, timedelta, timezone
from uuid import uuid4


class StudyService:
    def __init__(self, repository, user_id):
        self.repository = repository
        self.user_id = user_id

    def get_deck_statistics(self, deck_id):
        now = datetime.now(timezone.utc)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = today_start - timedelta(days=today_start.weekday())
        month_start = today_start.replace(day=1)
        return self.repository.get_deck_statistics(
            self.user_id,
            deck_id,
            today_start.isoformat(),
            week_start.isoformat(),
            month_start.isoformat(),
        )

    def list_review_questions(self, deck_id):
        return self.repository.list_review_questions(
            self.user_id,
            deck_id,
            datetime.now(timezone.utc).isoformat(),
            limit=40,
        )

    def record_answer(self, question, selected_answer):
        selected_answer = selected_answer.upper()
        if selected_answer not in {"A", "B", "C", "D"}:
            raise ValueError("A〜Dのいずれかを選択してください。")

        reviewed_at = datetime.now(timezone.utc)
        is_correct = selected_answer == question["correct_answer"]
        result = {
            "result_id": str(uuid4()),
            "user_id": self.user_id,
            "deck_id": question["deck_id"],
            "question_id": question["question_id"],
            "selected_answer": selected_answer,
            "is_correct": is_correct,
            "reviewed_at": reviewed_at.isoformat(),
        }
        self.repository.create_study_result(result)
        stat = self._next_stat(question, is_correct, reviewed_at)
        self.repository.upsert_study_stat(stat)
        return {**result, **stat}

    def _next_stat(self, question, is_correct, reviewed_at):
        existing = self.repository.get_study_stat(self.user_id, question["question_id"])
        now = reviewed_at.isoformat()
        if existing:
            stat_id = existing["stat_id"]
            created_at = existing["created_at"]
            total_attempts = int(existing["total_attempts"]) + 1
            correct_count = int(existing["correct_count"]) + (1 if is_correct else 0)
            incorrect_count = int(existing["incorrect_count"]) + (0 if is_correct else 1)
            consecutive_correct_count = (
                int(existing["consecutive_correct_count"]) + 1 if is_correct else 0
            )
        else:
            stat_id = str(uuid4())
            created_at = now
            total_attempts = 1
            correct_count = 1 if is_correct else 0
            incorrect_count = 0 if is_correct else 1
            consecutive_correct_count = 1 if is_correct else 0

        accuracy_rate = round(correct_count / total_attempts * 100, 1)
        next_review_at = self._next_review_at(
            reviewed_at,
            is_correct,
            accuracy_rate,
            consecutive_correct_count,
            incorrect_count,
        )
        is_review_target = self._is_review_target(
            is_correct,
            accuracy_rate,
            consecutive_correct_count,
            incorrect_count,
        )
        return {
            "stat_id": stat_id,
            "user_id": self.user_id,
            "deck_id": question["deck_id"],
            "question_id": question["question_id"],
            "total_attempts": total_attempts,
            "correct_count": correct_count,
            "incorrect_count": incorrect_count,
            "accuracy_rate": accuracy_rate,
            "consecutive_correct_count": consecutive_correct_count,
            "last_answered_at": now,
            "next_review_at": next_review_at.isoformat(),
            "is_review_target": is_review_target,
            "created_at": created_at,
            "updated_at": now,
        }

    def _is_review_target(self, is_correct, accuracy_rate, consecutive_correct_count, incorrect_count):
        if not is_correct:
            return True
        if consecutive_correct_count >= 3 and accuracy_rate >= 80:
            return False
        return accuracy_rate < 70 or incorrect_count >= 2

    def _next_review_at(self, reviewed_at, is_correct, accuracy_rate, consecutive_correct_count, incorrect_count):
        if not is_correct:
            return reviewed_at + timedelta(hours=12 if incorrect_count >= 2 else 24)
        if accuracy_rate < 60:
            return reviewed_at + timedelta(days=1)
        intervals = [2, 4, 7, 14, 30, 60]
        index = min(consecutive_correct_count - 1, len(intervals) - 1)
        return reviewed_at + timedelta(days=intervals[index])
