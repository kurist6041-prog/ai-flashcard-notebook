import random

from flask import Flask, flash, jsonify, redirect, render_template, request, session, url_for

from config import Config
from repositories.aws_repository import AwsRepository
from repositories.local_repository import LocalRepository
from services.ai_service import AiService
from services.card_service import CardService
from services.deck_service import DeckService
from services.markdown_storage_service import MarkdownStorageService
from services.study_service import StudyService


QUESTION_COUNT_OPTIONS = ["10", "20", "30", "40", "50", "100", "ALL"]


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    repository = _create_repository(app)
    user_id = app.config["DEFAULT_USER_ID"]
    ai_service = AiService(app.config)
    markdown_storage_service = MarkdownStorageService(app.config)
    deck_service = DeckService(repository, user_id)
    card_service = CardService(repository, ai_service, markdown_storage_service, user_id)
    study_service = StudyService(repository, user_id)

    app.extensions["services"] = {
        "deck": deck_service,
        "card": card_service,
        "study": study_service,
    }

    @app.context_processor
    def inject_app_status():
        return {
            "is_local_mode": app.config["LOCAL_MODE"],
            "is_bedrock_ready": app.config["BEDROCK_CONFIGURED"],
        }

    @app.after_request
    def add_cors_headers(response):
        origin = app.config["FRONTEND_ORIGIN"]
        if origin:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
        return response

    @app.route("/", methods=["GET", "POST"])
    def index():
        if request.method == "POST":
            try:
                deck = deck_service.create_deck(request.form.get("deck_name", ""))
                flash("暗記帳を作成しました。", "success")
                return redirect(url_for("deck_detail", deck_id=deck["deck_id"]))
            except ValueError as error:
                flash(str(error), "error")
        return render_template("index.html", decks=deck_service.list_decks())

    @app.route("/decks/<deck_id>")
    def deck_detail(deck_id):
        deck = deck_service.get_deck(deck_id)
        if not deck:
            flash("指定された暗記帳が見つかりません。", "error")
            return redirect(url_for("index"))
        questions = card_service.list_cards(deck_id)
        stats = study_service.get_deck_statistics(deck_id)
        return render_template("deck_detail.html", deck=deck, questions=questions, stats=stats)

    @app.route("/decks/<deck_id>/materials/new", methods=["GET", "POST"])
    def create_card(deck_id):
        deck = deck_service.get_deck(deck_id)
        if not deck:
            flash("指定された暗記帳が見つかりません。", "error")
            return redirect(url_for("index"))
        if request.method == "POST":
            try:
                questions = card_service.create_cards_from_markdown_file(
                    deck_id=deck_id,
                    topic=request.form.get("topic", ""),
                    question_count=int(request.form.get("question_count", "3")),
                    markdown_file=request.files.get("markdown_file"),
                )
                flash(f"重要項目から{len(questions)}問を生成して保存しました。", "success")
                return redirect(url_for("deck_detail", deck_id=deck_id))
            except ValueError as error:
                flash(str(error), "error")
        return render_template("create_card.html", deck=deck)

    @app.route("/api/decks/<deck_id>/questions/generate", methods=["POST"])
    def api_generate_questions(deck_id):
        deck = deck_service.get_deck(deck_id)
        if not deck:
            return jsonify({"error": "deck not found"}), 404
        payload = request.get_json(silent=True) or {}
        try:
            questions = card_service.create_cards_from_knowledge_base(
                deck_id=deck_id,
                topic=payload.get("topic", ""),
                question_count=int(payload.get("question_count", 3)),
            )
            return jsonify(
                {
                    "questions": questions,
                    "source_type": "knowledge_base",
                    "knowledge_base_id": app.config["BEDROCK_KNOWLEDGE_BASE_ID"],
                    "model_arn": app.config["BEDROCK_GENERATION_MODEL_ARN"],
                }
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400

    @app.route("/decks/<deck_id>/practice", methods=["GET", "POST"])
    def practice_setup(deck_id):
        deck = deck_service.get_deck(deck_id)
        if not deck:
            flash("指定された暗記帳が見つかりません。", "error")
            return redirect(url_for("index"))
        if request.method == "POST":
            questions = card_service.list_cards(deck_id)
            selected_count = request.form.get("question_count", "10")
            question_ids = _select_question_ids(questions, selected_count)
            if not question_ids:
                flash("出題できる問題がありません。Markdown教材から問題を生成してください。", "error")
                return redirect(url_for("deck_detail", deck_id=deck_id))
            random.shuffle(question_ids)
            _start_study_session(deck_id, question_ids, "practice")
            return redirect(url_for("study_question"))
        return render_template(
            "study_setup.html",
            deck=deck,
            mode="practice",
            options=QUESTION_COUNT_OPTIONS,
        )

    @app.route("/decks/<deck_id>/review")
    def review_start(deck_id):
        deck = deck_service.get_deck(deck_id)
        if not deck:
            flash("指定された暗記帳が見つかりません。", "error")
            return redirect(url_for("index"))
        questions = study_service.list_review_questions(deck_id)
        if not questions:
            flash("現在の復習対象問題はありません。", "success")
            return redirect(url_for("deck_detail", deck_id=deck_id))
        _start_study_session(deck_id, [question["question_id"] for question in questions], "review")
        return redirect(url_for("study_question"))

    @app.route("/study/question", methods=["GET", "POST"])
    def study_question():
        question_ids = session.get("study_question_ids", [])
        current_index = session.get("study_index", 0)
        deck_id = session.get("study_deck_id")
        if not question_ids or not deck_id:
            flash("学習セッションがありません。暗記帳から学習を開始してください。", "error")
            return redirect(url_for("index"))

        if request.method == "POST":
            question = card_service.get_card(question_ids[current_index])
            result = study_service.record_answer(question, request.form.get("selected_answer", ""))
            session["last_result"] = {
                "is_correct": result["is_correct"],
                "selected_answer": result["selected_answer"],
                "correct_answer": question["correct_answer"],
                "explanation": question["explanation"],
                "next_review_at": result["next_review_at"],
            }
            session["study_index"] = current_index + 1
            return redirect(url_for("study_feedback"))

        question = card_service.get_card(question_ids[current_index])
        return render_template(
            "study_question.html",
            card=question,
            current_number=current_index + 1,
            total_questions=len(question_ids),
        )

    @app.route("/study/feedback")
    def study_feedback():
        result = session.get("last_result")
        question_ids = session.get("study_question_ids", [])
        current_index = session.get("study_index", 0)
        deck_id = session.get("study_deck_id")
        if not result or not deck_id:
            return redirect(url_for("index"))
        is_finished = current_index >= len(question_ids)
        return render_template(
            "study_feedback.html",
            result=result,
            is_finished=is_finished,
            deck_id=deck_id,
        )

    @app.route("/study/next")
    def study_next():
        question_ids = session.get("study_question_ids", [])
        current_index = session.get("study_index", 0)
        deck_id = session.get("study_deck_id")
        if current_index >= len(question_ids):
            _clear_study_session()
            return redirect(url_for("deck_detail", deck_id=deck_id))
        return redirect(url_for("study_question"))

    @app.route("/questions/<question_id>")
    def card_detail(question_id):
        question = card_service.get_card(question_id)
        if not question:
            flash("指定された問題が見つかりません。", "error")
            return redirect(url_for("index"))
        return render_template("card_detail.html", card=question)

    @app.errorhandler(413)
    def request_too_large(error):
        return render_template(
            "error.html",
            title="入力サイズが大きすぎます",
            message="Markdown本文は2MB以内にしてください。",
        ), 413

    @app.errorhandler(500)
    def internal_server_error(error):
        app.logger.error("Unexpected error: %s", error)
        return render_template(
            "error.html",
            title="処理中にエラーが発生しました",
            message="画面を更新して、もう一度お試しください。",
        ), 500

    return app


def _select_question_ids(questions, selected_count):
    if selected_count == "ALL":
        return [question["question_id"] for question in questions]
    count = int(selected_count) if selected_count in QUESTION_COUNT_OPTIONS else 10
    return [question["question_id"] for question in questions[:count]]


def _start_study_session(deck_id, question_ids, mode):
    session["study_deck_id"] = deck_id
    session["study_question_ids"] = question_ids
    session["study_index"] = 0
    session["study_mode"] = mode
    session.pop("last_result", None)


def _clear_study_session():
    for key in ["study_deck_id", "study_question_ids", "study_index", "study_mode", "last_result"]:
        session.pop(key, None)


def _create_repository(app):
    if app.config["AWS_CONFIGURED"]:
        try:
            app.config["LOCAL_MODE"] = False
            return AwsRepository(app.config)
        except Exception as error:
            app.logger.warning("AWS repository initialization failed. Falling back to SQLite: %s", error)
    app.config["LOCAL_MODE"] = True
    return LocalRepository(app.config["SQLITE_PATH"])


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=True)
