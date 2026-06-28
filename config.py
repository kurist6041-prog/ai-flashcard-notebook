import os
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "local-development-secret-key")
    APP_ENV = os.getenv("APP_ENV", "dev")
    DEFAULT_USER_ID = os.getenv("DEFAULT_USER_ID", "local-user")
    FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "")

    AWS_REGION = os.getenv("AWS_REGION", "")
    AWS_PROFILE = os.getenv("AWS_PROFILE", "")
    DYNAMODB_DECKS_TABLE = os.getenv("DYNAMODB_DECKS_TABLE", "")
    DYNAMODB_QUESTIONS_TABLE = os.getenv("DYNAMODB_QUESTIONS_TABLE", "")
    DYNAMODB_STUDY_STATS_TABLE = os.getenv("DYNAMODB_STUDY_STATS_TABLE", "")
    DYNAMODB_STUDY_RESULTS_TABLE = os.getenv("DYNAMODB_STUDY_RESULTS_TABLE", "")
    MARKDOWN_S3_BUCKET = os.getenv("MARKDOWN_S3_BUCKET", "")
    MARKDOWN_S3_PREFIX = os.getenv("MARKDOWN_S3_PREFIX", "materials")
    BEDROCK_KNOWLEDGE_BASE_ID = os.getenv("BEDROCK_KNOWLEDGE_BASE_ID", "")
    BEDROCK_DATA_SOURCE_ID = os.getenv("BEDROCK_DATA_SOURCE_ID", "")
    BEDROCK_GENERATION_MODEL_ARN = os.getenv("BEDROCK_GENERATION_MODEL_ARN", "")
    BEDROCK_RETRIEVAL_RESULTS = int(os.getenv("BEDROCK_RETRIEVAL_RESULTS", "5") or "5")
    BEDROCK_SYNC_AFTER_UPLOAD = os.getenv("BEDROCK_SYNC_AFTER_UPLOAD", "true").lower() == "true"
    BEDROCK_SYNC_WAIT_SECONDS = int(os.getenv("BEDROCK_SYNC_WAIT_SECONDS", "120") or "120")
    BEDROCK_SYNC_POLL_SECONDS = int(os.getenv("BEDROCK_SYNC_POLL_SECONDS", "5") or "5")

    SQLITE_PATH = BASE_DIR / "local_data.db"
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024

    AWS_CONFIGURED = all(
        [
            AWS_REGION,
            DYNAMODB_DECKS_TABLE,
            DYNAMODB_QUESTIONS_TABLE,
            DYNAMODB_STUDY_STATS_TABLE,
            DYNAMODB_STUDY_RESULTS_TABLE,
        ]
    )
    BEDROCK_CONFIGURED = AWS_CONFIGURED and all(
        [BEDROCK_KNOWLEDGE_BASE_ID, BEDROCK_GENERATION_MODEL_ARN]
    )
    LOCAL_MODE = not AWS_CONFIGURED
