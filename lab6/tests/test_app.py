# -*- coding: utf-8 -*-
"""Тесты Flask-приложения «Flask LLM Chat» (без обращения к реальной Ollama)."""

import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import app as app_module  # noqa: E402
from models import ChatHistory, LLMService, LLMServiceError, db  # noqa: E402


class FlaskLLMChatTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test.db").replace("\\", "/")
        self.app = app_module.create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///" + db_path,
                "MAX_MESSAGE_LENGTH": 40,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()
        self.temp_dir.cleanup()

    def test_home_page_renders_empty_state(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Flask LLM Chat", html)
        self.assertIn("Чем помочь?", html)
        self.assertIn("нет сообщений", html)

    @mock.patch.object(app_module, "chat_with_llm", return_value="Здравствуйте! Чем могу помочь?")
    def test_chat_saves_to_database_and_renders_history(self, chat_mock):
        response = self.client.post("/chat", json={"message": "Какие тарифы есть?"})
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["reply"], "Здравствуйте! Чем могу помочь?")
        self.assertEqual(data["entry"]["user_message"], "Какие тарифы есть?")
        chat_mock.assert_called_once_with("Какие тарифы есть?")

        with self.app.app_context():
            rows = ChatHistory.query.all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].llm_reply, "Здравствуйте! Чем могу помочь?")
            self.assertIsNotNone(rows[0].timestamp)

        history = self.client.get("/api/history").get_json()["history"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["id"], rows[0].id)

        page = self.client.get("/").get_data(as_text=True)
        self.assertIn("Какие тарифы есть?", page)
        self.assertIn("Здравствуйте! Чем могу помочь?", page)
        self.assertIn('id="empty-state" hidden', page)
        self.assertIn("сообщений: 2", page)

    @mock.patch.object(app_module, "chat_with_llm", return_value="ok")
    def test_chat_rejects_invalid_requests(self, chat_mock):
        cases = [
            ({"data": "not json", "content_type": "text/plain"}, 400),
            ({"json": {}}, 400),
            ({"json": {"message": ""}}, 400),
            ({"json": {"message": "   "}}, 400),
            ({"json": {"message": 123}}, 400),
            ({"json": {"message": "x" * 41}}, 413),
        ]
        for kwargs, expected_status in cases:
            response = self.client.post("/chat", **kwargs)
            self.assertEqual(response.status_code, expected_status, msg=str(kwargs))
            self.assertIn("error", response.get_json())
        chat_mock.assert_not_called()

    @mock.patch.object(
        app_module,
        "chat_with_llm",
        side_effect=LLMServiceError("Не удалось подключиться к Ollama."),
    )
    def test_chat_handles_llm_error_without_saving(self, chat_mock):
        response = self.client.post("/chat", json={"message": "Привет"})
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.get_json()["error"], "Не удалось подключиться к Ollama.")
        with self.app.app_context():
            self.assertEqual(ChatHistory.query.count(), 0)

    @mock.patch.object(app_module, "chat_with_llm", return_value="<b>Ответ</b>")
    def test_html_escaping_of_user_and_llm_text(self, chat_mock):
        message = "<script>alert(1)</script>"
        response = self.client.post("/chat", json={"message": message})
        self.assertEqual(response.status_code, 200)

        page = self.client.get("/").get_data(as_text=True)
        self.assertNotIn(message, page)
        self.assertNotIn("<b>Ответ</b>", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertIn("&lt;b&gt;Ответ&lt;/b&gt;", page)

    @mock.patch.object(app_module, "chat_with_llm", return_value="Ответ")
    def test_clear_history(self, chat_mock):
        self.client.post("/chat", json={"message": "Первый вопрос"})
        self.client.post("/chat", json={"message": "Второй вопрос"})
        self.assertEqual(len(self.client.get("/api/history").get_json()["history"]), 2)

        response = self.client.delete("/api/history")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["cleared"], 2)
        self.assertEqual(self.client.get("/api/history").get_json()["history"], [])

        page = self.client.get("/").get_data(as_text=True)
        self.assertNotIn('id="empty-state" hidden', page)
        self.assertIn("нет сообщений", page)
        self.assertNotIn("Первый вопрос", page)

    def test_missing_api_route_returns_json_404(self):
        response = self.client.get("/api/unknown")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.get_json())

    @mock.patch.object(app_module.llm_service, "is_available", return_value=True)
    def test_health_endpoint_online(self, _available_mock):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["service"], "flask-llm")
        self.assertIn("model", data)

    @mock.patch.object(app_module.llm_service, "is_available", return_value=False)
    def test_health_endpoint_offline(self, _available_mock):
        data = self.client.get("/api/health").get_json()
        self.assertFalse(data["ok"])

    def test_llm_service_unreachable_ollama(self):
        service = LLMService(prompt_file=None)
        refused = urllib.error.URLError(ConnectionRefusedError("connection refused"))
        with mock.patch("models.urllib.request.urlopen", side_effect=refused):
            with self.assertRaises(LLMServiceError) as ctx:
                service.chat("Привет")
            self.assertFalse(service.is_available())
        self.assertIn("Не удалось подключиться к Ollama", str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
