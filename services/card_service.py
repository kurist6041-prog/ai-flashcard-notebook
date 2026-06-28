from datetime import datetime, timezone


class CardService:
    """Question generation and retrieval service."""

    def __init__(self, repository, ai_service, markdown_storage_service, user_id):
        self.repository = repository
        self.ai_service = ai_service
        self.markdown_storage_service = markdown_storage_service
        self.user_id = user_id

    def list_cards(self, deck_id):
        return self.repository.list_questions(self.user_id, deck_id)

    def get_card(self, question_id):
        question = self.repository.get_question(question_id)
        if question and question.get("user_id") == self.user_id:
            return question
        return None

    def create_cards_from_markdown_file(self, deck_id, topic, question_count, markdown_file):
        topic = topic.strip()
        if not topic:
            raise ValueError("Topic is required.")

        uploaded = self.markdown_storage_service.upload_markdown_file(deck_id, markdown_file)
        if self.ai_service.sync_after_upload:
            self.ai_service.sync_knowledge_base()

        now = datetime.now(timezone.utc).isoformat()
        questions = self.ai_service.generate_questions(
            topic=topic,
            question_count=question_count,
            source_title=uploaded["filename"],
            source_url=uploaded["s3_uri"],
        )
        if not questions:
            raise ValueError(
                "No questions were generated from the Knowledge Base. "
                "Check the sync status and topic."
            )
        for question in questions:
            question["deck_id"] = deck_id
            question["user_id"] = self.user_id
            question["created_at"] = now
            question["updated_at"] = now
        return self.repository.create_questions(questions)

    def create_cards_from_knowledge_base(self, deck_id, topic, question_count):
        topic = topic.strip()
        if not topic:
            raise ValueError("Topic is required.")

        now = datetime.now(timezone.utc).isoformat()
        questions = self.ai_service.generate_questions(
            topic=topic,
            question_count=question_count,
            source_title=topic,
            source_url="",
        )
        if not questions:
            raise ValueError(
                "No questions were generated from the Knowledge Base. "
                "Check the sync status and topic."
            )
        for question in questions:
            question["deck_id"] = deck_id
            question["user_id"] = self.user_id
            question["created_at"] = now
            question["updated_at"] = now
        return self.repository.create_questions(questions)
