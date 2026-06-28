from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config as BotoConfig


class AwsRepository:
    """DynamoDB repository for decks, generated questions, stats, and results."""

    def __init__(self, config):
        session = boto3.Session(
            profile_name=config["AWS_PROFILE"] or None,
            region_name=config["AWS_REGION"],
        )
        dynamodb = session.resource("dynamodb", config=BotoConfig(proxies={}))
        self.decks = dynamodb.Table(config["DYNAMODB_DECKS_TABLE"])
        self.questions = dynamodb.Table(config["DYNAMODB_QUESTIONS_TABLE"])
        self.study_stats = dynamodb.Table(config["DYNAMODB_STUDY_STATS_TABLE"])
        self.study_results = dynamodb.Table(config["DYNAMODB_STUDY_RESULTS_TABLE"])

    def create_deck(self, deck):
        self.decks.put_item(Item=self._decimalize(deck))
        return deck

    def list_decks(self, user_id):
        items = self._query_or_scan(self.decks, "user_id-index", "user_id", user_id)
        return sorted(items, key=lambda item: item["updated_at"], reverse=True)

    def get_deck(self, deck_id):
        return self.decks.get_item(Key={"deck_id": deck_id}).get("Item")

    def update_deck_summary(self, deck_id, user_id):
        questions = self.list_questions(user_id, deck_id)
        question_count = len(questions)
        attempted = [question for question in questions if question["total_attempts"] > 0]
        average_accuracy = (
            round(sum(float(question["accuracy_rate"]) for question in attempted) / len(attempted), 1)
            if attempted
            else 0
        )
        review_question_count = sum(1 for question in questions if question["is_review_target"])
        self.decks.update_item(
            Key={"deck_id": deck_id},
            UpdateExpression=(
                "SET question_count = :question_count, average_accuracy = :average_accuracy, "
                "review_question_count = :review_question_count, updated_at = :updated_at"
            ),
            ExpressionAttributeValues={
                ":question_count": question_count,
                ":average_accuracy": Decimal(str(average_accuracy)),
                ":review_question_count": review_question_count,
                ":updated_at": questions[0]["updated_at"] if questions else "",
            },
        )

    def create_questions(self, questions):
        with self.questions.batch_writer() as batch:
            for question in questions:
                batch.put_item(Item=self._decimalize(question))
        if questions:
            self.update_deck_summary(questions[0]["deck_id"], questions[0]["user_id"])
        return questions

    def list_questions(self, user_id, deck_id=None):
        if deck_id:
            items = self._query_or_scan(self.questions, "deck_id-index", "deck_id", deck_id)
            items = [item for item in items if item.get("user_id") == user_id]
        else:
            items = self._query_or_scan(self.questions, "user_id-index", "user_id", user_id)
        questions = sorted(items, key=lambda item: item["created_at"], reverse=True)
        for question in questions:
            stat = self.get_study_stat(user_id, question["question_id"]) or {}
            self._attach_stat(question, stat)
        return questions

    def get_question(self, question_id):
        question = self.questions.get_item(Key={"question_id": question_id}).get("Item")
        if question:
            stat = self.get_study_stat(question["user_id"], question_id) or {}
            self._attach_stat(question, stat)
        return question

    def get_study_stat(self, user_id, question_id):
        items = self._query_or_scan(self.study_stats, "question_id-index", "question_id", question_id)
        for item in items:
            if item.get("user_id") == user_id:
                return item
        return None

    def upsert_study_stat(self, stat):
        self.study_stats.put_item(Item=self._decimalize(stat))
        self.update_deck_summary(stat["deck_id"], stat["user_id"])
        return stat

    def create_study_result(self, result):
        self.study_results.put_item(Item=result)
        return result

    def list_review_questions(self, user_id, deck_id, reviewed_before, limit=40):
        stats = self._query_or_scan(self.study_stats, "deck_id-index", "deck_id", deck_id)
        stats = [
            stat
            for stat in stats
            if stat.get("user_id") == user_id
            and (stat.get("is_review_target") or stat.get("next_review_at", "") <= reviewed_before)
        ]
        stats = sorted(
            stats,
            key=lambda item: (
                float(item.get("accuracy_rate", 0)),
                item.get("next_review_at", ""),
                -int(item.get("incorrect_count", 0)),
            ),
        )[:limit]
        questions = []
        for stat in stats:
            question = self.get_question(stat["question_id"])
            if question:
                self._attach_stat(question, stat)
                questions.append(question)
        return questions

    def get_deck_statistics(self, user_id, deck_id, today_start, week_start, month_start):
        questions = self.list_questions(user_id, deck_id)
        results = self._query_or_scan(self.study_results, "user_id-index", "user_id", user_id)
        results = [result for result in results if result.get("deck_id") == deck_id]
        total_attempts = sum(int(question.get("total_attempts", 0)) for question in questions)
        total_correct = sum(int(question.get("correct_count", 0)) for question in questions)
        total_incorrect = sum(int(question.get("incorrect_count", 0)) for question in questions)
        return {
            "total_questions": len(questions),
            "total_attempts": total_attempts,
            "total_correct": total_correct,
            "total_incorrect": total_incorrect,
            "average_accuracy": round(total_correct / total_attempts * 100, 1) if total_attempts else 0,
            "review_question_count": sum(1 for question in questions if question.get("is_review_target")),
            "today_count": sum(1 for result in results if result.get("reviewed_at", "") >= today_start),
            "week_count": sum(1 for result in results if result.get("reviewed_at", "") >= week_start),
            "month_count": sum(1 for result in results if result.get("reviewed_at", "") >= month_start),
        }

    def _query_or_scan(self, table, index_name, key_name, value):
        try:
            return table.query(
                IndexName=index_name,
                KeyConditionExpression=Key(key_name).eq(value),
            ).get("Items", [])
        except Exception:
            return [item for item in table.scan().get("Items", []) if item.get(key_name) == value]

    def _attach_stat(self, question, stat):
        question["total_attempts"] = int(stat.get("total_attempts", 0))
        question["correct_count"] = int(stat.get("correct_count", 0))
        question["incorrect_count"] = int(stat.get("incorrect_count", 0))
        question["accuracy_rate"] = float(stat.get("accuracy_rate", 0))
        question["consecutive_correct_count"] = int(stat.get("consecutive_correct_count", 0))
        question["last_answered_at"] = stat.get("last_answered_at", "")
        question["next_review_at"] = stat.get("next_review_at", "")
        question["is_review_target"] = bool(stat.get("is_review_target", False))

    def _decimalize(self, item):
        converted = dict(item)
        for key, value in converted.items():
            if isinstance(value, float):
                converted[key] = Decimal(str(value))
        return converted
