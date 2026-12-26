# -*- coding: utf-8 -*-
"""Flask-приложение «Шеф-повар»: чат с YandexGPT и историей в БД."""

import logging
import os

from flask import Flask, jsonify, render_template, request

try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=False)
except ImportError:  # python-dotenv не установлен — читаем переменные окружения как есть
    pass

from models import ChatHistory, LLMServiceError, chat_with_llm, db, llm_service

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def create_app(test_config=None):
    """Создать и настроить экземпляр Flask-приложения."""
    app = Flask(__name__)
    app.config.from_mapping(
        # По умолчанию SQLite-файл site.db создаётся в папке instance/
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///site.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MAX_CONTENT_LENGTH=64 * 1024,
        MAX_MESSAGE_LENGTH=int(os.environ.get("MAX_MESSAGE_LENGTH", "4000")),
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)

    @app.route("/")
    def home():
        """Главная страница: интерфейс чата и история из базы данных."""
        chat_history = ChatHistory.query.order_by(
            ChatHistory.timestamp.asc(), ChatHistory.id.asc()
        ).all()
        return render_template(
            "index.html",
            chat_history=chat_history,
            llm_model=llm_service.model,
            llm_available=llm_service.is_available(),
            llm_base_url=llm_service.base_url,
        )

    @app.route("/chat", methods=["POST"])
    def chat():
        """Принять сообщение, получить ответ LLM и сохранить пару в БД."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Ожидается JSON-объект с полем message."}), 400

        message = data.get("message", "")
        if not isinstance(message, str):
            return jsonify({"error": "Поле message должно быть строкой."}), 400

        message = message.strip()
        if not message:
            return jsonify({"error": "Введите сообщение — оно не должно быть пустым."}), 400

        max_length = app.config["MAX_MESSAGE_LENGTH"]
        if len(message) > max_length:
            return (
                jsonify(
                    {
                        "error": "Сообщение слишком длинное: %d символов. Максимум — %d."
                        % (len(message), max_length)
                    }
                ),
                413,
            )

        history_limit = llm_service.history_limit
        history = []
        if history_limit > 0:
            previous = (
                ChatHistory.query.order_by(ChatHistory.id.desc())
                .limit(history_limit)
                .all()
            )
            previous.reverse()
            for entry in previous:
                history.append({"role": "user", "content": entry.user_message})
                history.append({"role": "assistant", "content": entry.llm_reply})
            history = history[-history_limit:]

        try:
            llm_reply = chat_with_llm(message, history)
        except LLMServiceError as exc:
            logger.warning("Ошибка LLM: %s", exc)
            return jsonify({"error": str(exc)}), 502

        new_entry = ChatHistory(user_message=message, llm_reply=llm_reply)
        db.session.add(new_entry)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            logger.exception("Не удалось сохранить сообщение в базе данных")
            return (
                jsonify({"error": "Не удалось сохранить сообщение в базе данных."}),
                500,
            )

        return jsonify({"reply": llm_reply, "entry": new_entry.to_dict()})

    @app.route("/api/history", methods=["GET"])
    def api_history():
        """Вернуть всю историю чата в формате JSON."""
        entries = ChatHistory.query.order_by(
            ChatHistory.timestamp.asc(), ChatHistory.id.asc()
        ).all()
        return jsonify({"history": [entry.to_dict() for entry in entries]})

    @app.route("/api/history", methods=["DELETE"])
    def api_history_clear():
        """Очистить историю чата в базе данных."""
        deleted = ChatHistory.query.delete()
        db.session.commit()
        return jsonify({"cleared": deleted})

    @app.route("/api/health")
    def api_health():
        """Проверка состояния сервера и настроек доступа к YandexGPT."""
        available = llm_service.is_available()
        return jsonify(
            {
                "ok": available,
                "service": "chef-web-chat",
                "model": llm_service.model,
                "api_base": llm_service.base_url,
                "error": llm_service.config_error,
            }
        )

    @app.errorhandler(413)
    def request_too_large(_error):
        return jsonify({"error": "Слишком большой запрос."}), 413

    @app.errorhandler(404)
    def not_found(_error):
        if request.path.startswith("/api/") or request.path == "/chat":
            return jsonify({"error": "Ресурс не найден."}), 404
        return "Страница не найдена", 404

    with app.app_context():
        db.create_all()

    return app


app = create_app()


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )
    app.run(host=host, port=port, debug=debug)
