from datetime import datetime, timezone
from uuid import uuid4


class DeckService:
    def __init__(self, repository, user_id):
        self.repository = repository
        self.user_id = user_id

    def list_decks(self):
        return self.repository.list_decks(self.user_id)

    def get_deck(self, deck_id):
        deck = self.repository.get_deck(deck_id)
        if deck and deck.get("user_id") == self.user_id:
            return deck
        return None

    def create_deck(self, deck_name):
        deck_name = deck_name.strip()
        if not deck_name:
            raise ValueError("暗記帳名を入力してください。")
        now = datetime.now(timezone.utc).isoformat()
        deck = {
            "deck_id": str(uuid4()),
            "user_id": self.user_id,
            "deck_name": deck_name,
            "question_count": 0,
            "average_accuracy": 0,
            "review_question_count": 0,
            "created_at": now,
            "updated_at": now,
        }
        return self.repository.create_deck(deck)
