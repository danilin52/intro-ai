# -*- coding: utf-8 -*-
"""Тесты Flask-приложения «Шеф-повар» (без обращения к реальному YandexGPT)."""

import io
import json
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
import models as models_module  # noqa: E402
from models import ChatHistory, LLMService, LLMServiceError, db  # noqa: E402


def fake_urlopen_response(payload, status=200):
    """Создать контекстный менеджер, который возвращает JSON как urllib."""
    raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    response = mock.MagicMock()
    response.read.return_value = raw
    response.status = status
    cm = mock.MagicMock()
    cm.__enter__.return_value = response
    cm.__exit__.return_value = False
    return cm


def http_error(code, body):
    return urllib.error.HTTPError(
        url="https://llm.api.cloud.yandex.net/v1/chat/completions",
        code=code,
        msg="error",
        hdrs=None,
        fp=io.BytesIO(body.encode("utf-8")),
    )


class ChefWebChatTestCase(unittest.TestCase):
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
        self.assertIn("Шеф-повар", html)
        self.assertIn("Что приготовим?", html)
        self.assertIn("Что приготовить из курицы и риса?", html)
        self.assertIn("YandexGPT", html)
        self.assertNotIn("тариф", html.lower())
        self.assertNotIn("Ollama", html)
        self.assertIn("нет сообщений", html)

    @mock.patch.object(app_module, "chat_with_llm", return_value="Привет! Давайте приготовим плов.")
    def test_chat_saves_to_database_and_renders_history(self, chat_mock):
        response = self.client.post("/chat", json={"message": "Что приготовить из курицы и риса?"})
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["reply"], "Привет! Давайте приготовим плов.")
        self.assertEqual(data["entry"]["user_message"], "Что приготовить из курицы и риса?")
        chat_mock.assert_called_once_with("Что приготовить из курицы и риса?", [])

        with self.app.app_context():
            rows = ChatHistory.query.all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].llm_reply, "Привет! Давайте приготовим плов.")
            self.assertIsNotNone(rows[0].timestamp)

        history = self.client.get("/api/history").get_json()["history"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["id"], rows[0].id)

        page = self.client.get("/").get_data(as_text=True)
        self.assertIn("Что приготовить из курицы и риса?", page)
        self.assertIn("Привет! Давайте приготовим плов.", page)
        self.assertIn('id="empty-state" hidden', page)
        self.assertIn("сообщений: 2", page)

    @mock.patch.object(
        app_module,
        "chat_with_llm",
        side_effect=["Первый ответ", "Второй ответ", "Третий ответ"],
    )
    def test_chat_passes_recent_history_to_llm(self, chat_mock):
        with mock.patch.dict(os.environ, {"LLM_HISTORY_MESSAGES": "4"}):
            for text in ("Вопрос 1", "Вопрос 2", "Вопрос 3"):
                response = self.client.post("/chat", json={"message": text})
                self.assertEqual(response.status_code, 200)

        calls = [call.args for call in chat_mock.call_args_list]
        self.assertEqual(calls[0], ("Вопрос 1", []))
        self.assertEqual(
            calls[1],
            (
                "Вопрос 2",
                [
                    {"role": "user", "content": "Вопрос 1"},
                    {"role": "assistant", "content": "Первый ответ"},
                ],
            ),
        )
        self.assertEqual(
            calls[2],
            (
                "Вопрос 3",
                [
                    {"role": "user", "content": "Вопрос 1"},
                    {"role": "assistant", "content": "Первый ответ"},
                    {"role": "user", "content": "Вопрос 2"},
                    {"role": "assistant", "content": "Второй ответ"},
                ],
            ),
        )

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
        side_effect=LLMServiceError("YandexGPT отклонил API-ключ (401 Unauthorized)."),
    )
    def test_chat_handles_llm_error_without_saving(self, chat_mock):
        response = self.client.post("/chat", json={"message": "Привет"})
        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.get_json()["error"], "YandexGPT отклонил API-ключ (401 Unauthorized)."
        )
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
    @mock.patch("models.LLMService.config_error", new_callable=mock.PropertyMock, return_value=None)
    def test_health_endpoint_online(self, _config_mock, _available_mock):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["service"], "chef-web-chat")
        self.assertIn("model", data)
        self.assertIn("llm.api.cloud.yandex.net", data["api_base"])
        self.assertIsNone(data["error"])

    @mock.patch.object(app_module.llm_service, "is_available", return_value=False)
    @mock.patch(
        "models.LLMService.config_error",
        new_callable=mock.PropertyMock,
        return_value="Не задан API-ключ Yandex Cloud (YA_API_KEY).",
    )
    def test_health_endpoint_offline(self, _config_mock, _available_mock):
        data = self.client.get("/api/health").get_json()
        self.assertFalse(data["ok"])
        self.assertIn("YA_API_KEY", data["error"])


class YandexLLMServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.service = LLMService(prompt_file="prompts/prompt_1.txt")
        self.env = {
            "YA_API_KEY": "test-api-key",
            "YA_FOLDER_ID": "b1gtestfolder",
            "YA_MODEL": "yandexgpt-lite",
            "YANDEX_API_BASE": "https://llm.api.cloud.yandex.net/v1",
            "LLM_TEMPERATURE": "0.2",
            "LLM_MAX_TOKENS": "128",
            "LLM_TIMEOUT": "30",
            "LLM_HISTORY_MESSAGES": "4",
        }

    def test_system_prompt_loaded_from_file(self):
        self.assertIn("Шеф", self.service.system_prompt)
        self.assertIn("Проверенные рецепты", self.service.system_prompt)
        self.assertIn("Паста карбонара", self.service.system_prompt)
        self.assertEqual(LLMService(prompt_file=None).system_prompt, models_module.DEFAULT_SYSTEM_PROMPT)

    def test_missing_config_reports_error(self):
        with mock.patch.dict(os.environ, {"YA_API_KEY": "", "YA_FOLDER_ID": "", "YA_MODEL": ""}):
            self.assertFalse(self.service.is_available())
            self.assertIn("YA_API_KEY", self.service.config_error)
            with mock.patch("models.urllib.request.urlopen") as urlopen_mock:
                with self.assertRaises(LLMServiceError) as ctx:
                    self.service.chat("Привет")
        urlopen_mock.assert_not_called()
        self.assertIn("YA_API_KEY", str(ctx.exception))

        with mock.patch.dict(
            os.environ, {"YA_API_KEY": "key", "YA_FOLDER_ID": "", "YA_MODEL": "yandexgpt-lite"}
        ):
            self.assertFalse(self.service.is_available())
            self.assertIn("YA_FOLDER_ID", self.service.config_error)

        with mock.patch.dict(
            os.environ,
            {"YA_API_KEY": "key", "YA_FOLDER_ID": "", "YA_MODEL": "gpt://b1gother/yandexgpt/latest"},
        ):
            self.assertTrue(self.service.is_available())
            self.assertEqual(self.service.model_uri, "gpt://b1gother/yandexgpt/latest")

    def test_chat_sends_payload_and_returns_reply(self):
        history = [{"role": "user", "content": "Привет"}, {"role": "assistant", "content": "Здравствуйте"}]
        payload = {"choices": [{"message": {"role": "assistant", "content": "  Ответ Шефа  "}, "finish_reason": "stop"}]}
        with mock.patch.dict(os.environ, self.env):
            with mock.patch(
                "models.urllib.request.urlopen", return_value=fake_urlopen_response(payload)
            ) as urlopen_mock:
                reply = self.service.chat("Что приготовить?", history)

        self.assertEqual(reply, "Ответ Шефа")
        request = urlopen_mock.call_args.args[0]
        self.assertEqual(request.full_url, "https://llm.api.cloud.yandex.net/v1/chat/completions")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-api-key")
        self.assertEqual(request.get_header("Content-type"), "application/json; charset=utf-8")
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["model"], "gpt://b1gtestfolder/yandexgpt-lite/latest")
        self.assertEqual(body["temperature"], 0.2)
        self.assertEqual(body["max_tokens"], 128)
        self.assertEqual(
            body["messages"],
            [
                {"role": "system", "content": self.service.system_prompt},
                {"role": "user", "content": "Привет"},
                {"role": "assistant", "content": "Здравствуйте"},
                {"role": "user", "content": "Что приготовить?"},
            ],
        )
        self.assertEqual(urlopen_mock.call_args.kwargs["timeout"], 30)

    def test_reply_markdown_is_cleaned(self):
        payload = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "**Ингредиенты:**\n* рис — 300 г\n# Приготовление\n`варите` 20 минут",
                    },
                    "finish_reason": "stop",
                }
            ]
        }
        with mock.patch.dict(os.environ, self.env):
            with mock.patch(
                "models.urllib.request.urlopen", return_value=fake_urlopen_response(payload)
            ):
                reply = self.service.chat("Что приготовить?")

        self.assertEqual(
            reply,
            "Ингредиенты:\n— рис — 300 г\nПриготовление\nварите 20 минут",
        )
        self.assertNotIn("**", reply)

    def test_build_messages_trims_history_and_skips_invalid_items(self):
        history = [
            {"role": "system", "content": "нельзя"},
            {"role": "user", "content": "вопрос 1"},
            {"role": "assistant", "content": "ответ 2"},
            {"role": "user", "content": "вопрос 3"},
            {"role": "assistant", "content": "ответ 4"},
            {"role": "user", "content": "   "},
            {"role": "tool", "content": "нельзя"},
            "мусор",
        ]
        with mock.patch.dict(os.environ, {"LLM_HISTORY_MESSAGES": "2"}):
            messages = self.service.build_messages("Новый вопрос", history)
        self.assertEqual(
            messages,
            [
                {"role": "system", "content": self.service.system_prompt},
                {"role": "user", "content": "вопрос 3"},
                {"role": "assistant", "content": "ответ 4"},
                {"role": "user", "content": "Новый вопрос"},
            ],
        )

    def test_chat_rejects_empty_message(self):
        with mock.patch("models.urllib.request.urlopen") as urlopen_mock:
            with self.assertRaises(LLMServiceError) as ctx:
                self.service.chat("   ")
        urlopen_mock.assert_not_called()
        self.assertIn("пустым", str(ctx.exception))

    def test_chat_http_errors_are_friendly(self):
        cases = [
            (401, '{"error": {"message": "invalid api key"}}', "401", "invalid api key"),
            (403, '{"error": {"message": "permission denied"}}', "403", "ai.languageModels.user"),
            (404, '{"error": {"message": "model not found"}}', "404", "yandexgpt-lite"),
            (429, '{"error": {"message": "rate limit"}}', "429", "лимит"),
            (400, '{"error": {"message": "bad request"}}', "400", "bad request"),
            (500, '{"error": {"message": "internal failure"}}', "500", "временно недоступен"),
        ]
        for code, body, expected_code, expected_text in cases:
            with self.subTest(code=code):
                with mock.patch.dict(os.environ, self.env):
                    with mock.patch(
                        "models.urllib.request.urlopen", side_effect=http_error(code, body)
                    ):
                        with self.assertRaises(LLMServiceError) as ctx:
                            self.service.chat("Привет")
                message = str(ctx.exception)
                self.assertIn(expected_code, message)
                self.assertIn(expected_text, message)

    def test_chat_connection_error_and_timeout(self):
        refused = urllib.error.URLError(ConnectionRefusedError("connection refused"))
        with mock.patch.dict(os.environ, self.env):
            with mock.patch("models.urllib.request.urlopen", side_effect=refused):
                with self.assertRaises(LLMServiceError) as ctx:
                    self.service.chat("Привет")
            self.assertIn("Не удалось подключиться к YandexGPT API", str(ctx.exception))
            self.assertIn("https://llm.api.cloud.yandex.net/v1", str(ctx.exception))

            with mock.patch("models.urllib.request.urlopen", side_effect=TimeoutError("timed out")):
                with self.assertRaises(LLMServiceError) as ctx:
                    self.service.chat("Привет")
            self.assertIn("Не удалось подключиться к YandexGPT API", str(ctx.exception))

    def test_chat_handles_bad_responses(self):
        payloads = [
            ({"choices": [{"message": {"content": "   "}}]}, "пустой ответ"),
            ({"choices": [{"message": {"content": ""}, "finish_reason": "content_filter"}]}, "content_filter"),
            ({"error": {"message": "something went wrong"}}, "something went wrong"),
            (b"<html>oops</html>", "некорректный ответ"),
            ({"unexpected": True}, "пустой ответ"),
        ]
        for payload, expected in payloads:
            with self.subTest(expected=expected):
                with mock.patch.dict(os.environ, self.env):
                    with mock.patch(
                        "models.urllib.request.urlopen", return_value=fake_urlopen_response(payload)
                    ):
                        with self.assertRaises(LLMServiceError) as ctx:
                            self.service.chat("Привет")
                self.assertIn(expected, str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
