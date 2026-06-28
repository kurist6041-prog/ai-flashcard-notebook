from pathlib import PurePosixPath
from uuid import uuid4

import boto3
from botocore.config import Config as BotoConfig


class MarkdownStorageService:
    def __init__(self, config):
        self.bucket = config["MARKDOWN_S3_BUCKET"].strip()
        self.prefix = config["MARKDOWN_S3_PREFIX"].strip("/")
        self.enabled = bool(config["AWS_REGION"] and self.bucket)
        self.client = None
        if self.enabled:
            session = boto3.Session(
                profile_name=config["AWS_PROFILE"] or None,
                region_name=config["AWS_REGION"],
            )
            self.client = session.client("s3", config=BotoConfig(proxies={}))

    def upload_markdown_file(self, deck_id, file_storage):
        if not self.enabled:
            raise ValueError("MARKDOWN_S3_BUCKET must be set.")
        if not file_storage or not file_storage.filename:
            raise ValueError("Select a Markdown file.")
        if not file_storage.filename.lower().endswith((".md", ".markdown")):
            raise ValueError("Only .md and .markdown files can be uploaded.")

        safe_name = PurePosixPath(file_storage.filename).name.replace(" ", "_")
        key_parts = [part for part in [self.prefix, deck_id, f"{uuid4()}_{safe_name}"] if part]
        key = "/".join(key_parts)
        self.client.upload_fileobj(
            file_storage,
            self.bucket,
            key,
            ExtraArgs={"ContentType": "text/markdown; charset=utf-8"},
        )
        return {
            "bucket": self.bucket,
            "key": key,
            "s3_uri": f"s3://{self.bucket}/{key}",
            "filename": safe_name,
        }
