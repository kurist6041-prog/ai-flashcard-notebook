import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def now_iso():
    return datetime.now(timezone.utc).isoformat()


class LocalRepository:
    """SQLite repository used when DynamoDB settings are not present."""

    def __init__(self, database_path):
        self.database_path = Path(database_path)
        self._create_tables()

    def _connect(self):
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _create_tables(self):
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS decks (
                    deck_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    deck_name TEXT NOT NULL,
                    question_count INTEGER NOT NULL DEFAULT 0,
                    average_accuracy REAL NOT NULL DEFAULT 0,
                    review_question_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS questions (
                    question_id TEXT PRIMARY KEY,
                    deck_id TEXT NOT NULL DEFAULT '',
                    user_id TEXT NOT NULL,
                    source_title TEXT NOT NULL,
                    source_url TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT '',
                    importance TEXT NOT NULL DEFAULT 'medium',
                    question TEXT NOT NULL,
                    choices TEXT NOT NULL,
                    correct_answer TEXT NOT NULL,
                    explanation TEXT NOT NULL,
                    difficulty TEXT NOT NULL DEFAULT 'normal',
                    source_type TEXT NOT NULL DEFAULT '',
                    knowledge_base_id TEXT NOT NULL DEFAULT '',
                    model_arn TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS study_stats (
                    stat_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    deck_id TEXT NOT NULL,
                    question_id TEXT NOT NULL,
                    total_attempts INTEGER NOT NULL DEFAULT 0,
                    correct_count INTEGER NOT NULL DEFAULT 0,
                    incorrect_count INTEGER NOT NULL DEFAULT 0,
                    accuracy_rate REAL NOT NULL DEFAULT 0,
                    consecutive_correct_count INTEGER NOT NULL DEFAULT 0,
                    last_answered_at TEXT NOT NULL DEFAULT '',
                    next_review_at TEXT NOT NULL DEFAULT '',
                    is_review_target INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS study_results (
                    result_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    deck_id TEXT NOT NULL DEFAULT '',
                    question_id TEXT NOT NULL,
                    selected_answer TEXT NOT NULL,
                    is_correct INTEGER NOT NULL,
                    reviewed_at TEXT NOT NULL
                );
                """
            )
            self._add_missing_columns(
                connection,
                "questions",
                {
                    "deck_id": "TEXT NOT NULL DEFAULT ''",
                    "importance": "TEXT NOT NULL DEFAULT 'medium'",
                    "source_type": "TEXT NOT NULL DEFAULT ''",
                    "knowledge_base_id": "TEXT NOT NULL DEFAULT ''",
                    "model_arn": "TEXT NOT NULL DEFAULT ''",
                },
            )
            self._add_missing_columns(
                connection,
                "study_results",
                {
                    "user_id": "TEXT NOT NULL DEFAULT ''",
                    "deck_id": "TEXT NOT NULL DEFAULT ''",
                    "question_id": "TEXT NOT NULL DEFAULT ''",
                    "selected_answer": "TEXT NOT NULL DEFAULT ''",
                    "reviewed_at": "TEXT NOT NULL DEFAULT ''",
                },
            )

    def _add_missing_columns(self, connection, table_name, columns):
        existing = {
            row["name"] for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
        for column_name, definition in columns.items():
            if column_name not in existing:
                connection.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")

    def create_deck(self, deck):
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO decks
                (deck_id, user_id, deck_name, question_count, average_accuracy,
                 review_question_count, created_at, updated_at)
                VALUES
                (:deck_id, :user_id, :deck_name, :question_count, :average_accuracy,
                 :review_question_count, :created_at, :updated_at)
                """,
                deck,
            )
        return deck

    def list_decks(self, user_id):
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM decks WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_deck(self, deck_id):
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM decks WHERE deck_id = ?", (deck_id,)).fetchone()
        return dict(row) if row else None

    def update_deck_summary(self, deck_id, user_id):
        questions = self.list_questions(user_id, deck_id)
        question_count = len(questions)
        attempted = [question for question in questions if question["total_attempts"] > 0]
        average_accuracy = (
            round(sum(question["accuracy_rate"] for question in attempted) / len(attempted), 1)
            if attempted
            else 0
        )
        review_question_count = sum(1 for question in questions if question["is_review_target"])
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE decks
                SET question_count = ?, average_accuracy = ?, review_question_count = ?, updated_at = ?
                WHERE deck_id = ?
                """,
                (question_count, average_accuracy, review_question_count, now_iso(), deck_id),
            )

    def create_questions(self, questions):
        with self._connect() as connection:
            connection.executemany(
                """
                INSERT INTO questions
                (question_id, deck_id, user_id, source_title, source_url, category,
                 importance, question, choices, correct_answer, explanation, difficulty,
                 source_type, knowledge_base_id, model_arn, created_at, updated_at)
                VALUES
                (:question_id, :deck_id, :user_id, :source_title, :source_url, :category,
                 :importance, :question, :choices, :correct_answer, :explanation, :difficulty,
                 :source_type, :knowledge_base_id, :model_arn, :created_at, :updated_at)
                """,
                [self._serialize_question(question) for question in questions],
            )
        if questions:
            self.update_deck_summary(questions[0]["deck_id"], questions[0]["user_id"])
        return questions

    def list_questions(self, user_id, deck_id=None):
        where = "questions.user_id = ?"
        params = [user_id]
        if deck_id:
            where += " AND questions.deck_id = ?"
            params.append(deck_id)
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT questions.*,
                       COALESCE(study_stats.total_attempts, 0) AS total_attempts,
                       COALESCE(study_stats.correct_count, 0) AS correct_count,
                       COALESCE(study_stats.incorrect_count, 0) AS incorrect_count,
                       COALESCE(study_stats.accuracy_rate, 0) AS accuracy_rate,
                       COALESCE(study_stats.consecutive_correct_count, 0) AS consecutive_correct_count,
                       COALESCE(study_stats.last_answered_at, '') AS last_answered_at,
                       COALESCE(study_stats.next_review_at, '') AS next_review_at,
                       COALESCE(study_stats.is_review_target, 0) AS is_review_target
                FROM questions
                LEFT JOIN study_stats ON questions.question_id = study_stats.question_id
                WHERE {where}
                ORDER BY questions.created_at DESC
                """,
                params,
            ).fetchall()
        return [self._deserialize_question(dict(row)) for row in rows]

    def get_question(self, question_id):
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT questions.*,
                       COALESCE(study_stats.total_attempts, 0) AS total_attempts,
                       COALESCE(study_stats.correct_count, 0) AS correct_count,
                       COALESCE(study_stats.incorrect_count, 0) AS incorrect_count,
                       COALESCE(study_stats.accuracy_rate, 0) AS accuracy_rate,
                       COALESCE(study_stats.consecutive_correct_count, 0) AS consecutive_correct_count,
                       COALESCE(study_stats.last_answered_at, '') AS last_answered_at,
                       COALESCE(study_stats.next_review_at, '') AS next_review_at,
                       COALESCE(study_stats.is_review_target, 0) AS is_review_target
                FROM questions
                LEFT JOIN study_stats ON questions.question_id = study_stats.question_id
                WHERE questions.question_id = ?
                """,
                (question_id,),
            ).fetchone()
        return self._deserialize_question(dict(row)) if row else None

    def get_study_stat(self, user_id, question_id):
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM study_stats WHERE user_id = ? AND question_id = ?",
                (user_id, question_id),
            ).fetchone()
        return dict(row) if row else None

    def upsert_study_stat(self, stat):
        existing = self.get_study_stat(stat["user_id"], stat["question_id"])
        with self._connect() as connection:
            if existing:
                connection.execute(
                    """
                    UPDATE study_stats
                    SET total_attempts = :total_attempts,
                        correct_count = :correct_count,
                        incorrect_count = :incorrect_count,
                        accuracy_rate = :accuracy_rate,
                        consecutive_correct_count = :consecutive_correct_count,
                        last_answered_at = :last_answered_at,
                        next_review_at = :next_review_at,
                        is_review_target = :is_review_target,
                        updated_at = :updated_at
                    WHERE stat_id = :stat_id
                    """,
                    stat,
                )
            else:
                connection.execute(
                    """
                    INSERT INTO study_stats
                    (stat_id, user_id, deck_id, question_id, total_attempts, correct_count,
                     incorrect_count, accuracy_rate, consecutive_correct_count, last_answered_at,
                     next_review_at, is_review_target, created_at, updated_at)
                    VALUES
                    (:stat_id, :user_id, :deck_id, :question_id, :total_attempts, :correct_count,
                     :incorrect_count, :accuracy_rate, :consecutive_correct_count, :last_answered_at,
                     :next_review_at, :is_review_target, :created_at, :updated_at)
                    """,
                    stat,
                )
        self.update_deck_summary(stat["deck_id"], stat["user_id"])
        return stat

    def create_study_result(self, result):
        item = {
            **result,
            "session_id": result["question_id"],
            "card_id": result["question_id"],
            "selected_choice": result["selected_answer"],
            "correct_choice": "",
            "created_at": result["reviewed_at"],
        }
        columns = [
            column
            for column in [
                "result_id",
                "user_id",
                "session_id",
                "card_id",
                "deck_id",
                "question_id",
                "selected_choice",
                "selected_answer",
                "correct_choice",
                "is_correct",
                "created_at",
                "reviewed_at",
            ]
            if column in self._table_columns("study_results")
        ]
        placeholders = ", ".join(f":{column}" for column in columns)
        with self._connect() as connection:
            connection.execute(
                f"INSERT INTO study_results ({', '.join(columns)}) VALUES ({placeholders})",
                item,
            )
        return result

    def list_review_questions(self, user_id, deck_id, reviewed_before, limit=40):
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT questions.*,
                       study_stats.total_attempts,
                       study_stats.correct_count,
                       study_stats.incorrect_count,
                       study_stats.accuracy_rate,
                       study_stats.consecutive_correct_count,
                       study_stats.last_answered_at,
                       study_stats.next_review_at,
                       study_stats.is_review_target
                FROM study_stats
                JOIN questions ON study_stats.question_id = questions.question_id
                WHERE study_stats.user_id = ?
                  AND study_stats.deck_id = ?
                  AND (study_stats.is_review_target = 1 OR study_stats.next_review_at <= ?)
                ORDER BY study_stats.accuracy_rate ASC,
                         study_stats.next_review_at ASC,
                         study_stats.incorrect_count DESC
                LIMIT ?
                """,
                (user_id, deck_id, reviewed_before, limit),
            ).fetchall()
        return [self._deserialize_question(dict(row)) for row in rows]

    def get_deck_statistics(self, user_id, deck_id, today_start, week_start, month_start):
        with self._connect() as connection:
            stats = connection.execute(
                """
                SELECT
                    COUNT(questions.question_id) AS total_questions,
                    COALESCE(SUM(study_stats.total_attempts), 0) AS total_attempts,
                    COALESCE(SUM(study_stats.correct_count), 0) AS total_correct,
                    COALESCE(SUM(study_stats.incorrect_count), 0) AS total_incorrect,
                    COALESCE(SUM(CASE WHEN study_stats.is_review_target = 1 THEN 1 ELSE 0 END), 0) AS review_targets
                FROM questions
                LEFT JOIN study_stats ON questions.question_id = study_stats.question_id
                WHERE questions.user_id = ? AND questions.deck_id = ?
                """,
                (user_id, deck_id),
            ).fetchone()
            period_counts = connection.execute(
                """
                SELECT
                    SUM(CASE WHEN reviewed_at >= ? THEN 1 ELSE 0 END) AS today_count,
                    SUM(CASE WHEN reviewed_at >= ? THEN 1 ELSE 0 END) AS week_count,
                    SUM(CASE WHEN reviewed_at >= ? THEN 1 ELSE 0 END) AS month_count
                FROM study_results
                WHERE user_id = ? AND deck_id = ?
                """,
                (today_start, week_start, month_start, user_id, deck_id),
            ).fetchone()

        total_attempts = stats["total_attempts"] or 0
        total_correct = stats["total_correct"] or 0
        return {
            "total_questions": stats["total_questions"] or 0,
            "total_attempts": total_attempts,
            "total_correct": total_correct,
            "total_incorrect": stats["total_incorrect"] or 0,
            "average_accuracy": round(total_correct / total_attempts * 100, 1) if total_attempts else 0,
            "review_question_count": stats["review_targets"] or 0,
            "today_count": period_counts["today_count"] or 0,
            "week_count": period_counts["week_count"] or 0,
            "month_count": period_counts["month_count"] or 0,
        }

    def _serialize_question(self, question):
        item = dict(question)
        item["choices"] = json.dumps(item["choices"], ensure_ascii=False)
        return item

    def _table_columns(self, table_name):
        with self._connect() as connection:
            return {
                row["name"] for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
            }

    def _deserialize_question(self, question):
        question["choices"] = json.loads(question["choices"])
        question["is_review_target"] = bool(question.get("is_review_target"))
        return question
