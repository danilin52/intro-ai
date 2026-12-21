# -*- coding: utf-8 -*-
"""Тесты Telegram-бота без обращения к Telegram API и реальной Ollama."""

import io
import json
import os
import sys
import unittest
import urllib.error
from types import SimpleNamespace
from unittest import mock

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import bot as bot_module  # noqa: E402
import handlers  # noqa: E402
import model as model_module  # noqa: E402
from config import ConfigError, get_api_base, load_token  # noqa: E402
from model import LLMService, LLMServiceError  # noqa: E402


def make_message(text="Привет", chat_id=1001, message_id=10):
    message = SimpleNamespace(
        text=text,
        chat_id=chat_id,
        message_id=message_id,
        chat=SimpleNamespace(id=chat_id),
        reply_text=mock.AsyncMock(),
        reply_html=mock.AsyncMock(),
    )
    message.reply_text.return_value = message
    message.reply_html.return_value = message
    return message


def make_update(text="Привет", first_name="Алексей", user_id=42, chat_id=1001, message=None):
    if message is None:
        message = make_message(text=text, chat_id=chat_id)
    user = SimpleNamespace(
        id=user_id,
        first_name=first_name,
        username="alex",
        mention_html=lambda: '<a href="tg://user?id=%s">%s</a>' % (user_id, first_name),
    )
    return SimpleNamespace(
        message=message,
        effective_user=user,
        effective_message=message,
        effective_chat=message.chat,
    )


def make_context(chat_data=None):
    return SimpleNamespace(
        chat_data=chat_data if chat_data is not None else {},
        bot=SimpleNamespace(
            send_chat_action=mock.AsyncMock(return_value=True),
            send_message=mock.AsyncMock(return_value=True),
        ),
    )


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
        url="http://localhost:11434/api/chat",
        code=code,
        msg="error",
        hdrs=None,
        fp=io.BytesIO(body.encode("utf-8")),
    )


class ConfigTestCase(unittest.TestCase):
    def test_load_token_ok(self):
        env = {"TELEGRAM_BOT_TOKEN": " 123456789:AAH-test-token-1234567890 "}
        self.assertEqual(load_token(env), "123456789:AAH-test-token-1234567890")

    def test_load_token_missing(self):
        for env in ({}, {"TELEGRAM_BOT_TOKEN": "   "}):
            with self.assertRaises(ConfigError) as ctx:
                load_token(env)
            message = str(ctx.exception)
            self.assertIn(".env", message)
            self.assertIn("@BotFather", message)

    def test_load_token_bad_format(self):
        for token in (
            "not-a-token",
            "123456:short",
            "abc:AAH-test-token-1234567890",
            "123456:",
            "123456789:ваш_токен_от_BotFather",
            "123456789:AAH token with spaces",
        ):
            with self.assertRaises(ConfigError, msg=token):
                load_token({"TELEGRAM_BOT_TOKEN": token})

    def test_get_api_base(self):
        self.assertIsNone(get_api_base({}))
        self.assertIsNone(get_api_base({"TELEGRAM_API_BASE": "  "}))
        self.assertEqual(
            get_api_base({"TELEGRAM_API_BASE": "http://127.0.0.1:8081/bot"}),
            "http://127.0.0.1:8081/bot",
        )
        self.assertEqual(
            get_api_base({"TELEGRAM_API_BASE": "http://127.0.0.1:8081/bot/"}),
            "http://127.0.0.1:8081/bot",
        )
        self.assertEqual(
            get_api_base({"TELEGRAM_API_BASE": "http://127.0.0.1:8081"}),
            "http://127.0.0.1:8081/bot",
        )


class SplitMessageTestCase(unittest.TestCase):
    def test_short_text_is_not_changed(self):
        self.assertEqual(handlers.split_message("  Привет, мир!  "), ["Привет, мир!"])
        self.assertEqual(handlers.split_message(""), [])
        self.assertEqual(handlers.split_message(None), [])

    def test_exact_limit_is_single_chunk(self):
        text = "а" * 4096
        self.assertEqual(handlers.split_message(text), [text])

    def test_splits_long_unbroken_text(self):
        text = "а" * 9000
        chunks = handlers.split_message(text)
        self.assertEqual([len(chunk) for chunk in chunks], [4096, 4096, 808])
        self.assertEqual("".join(chunks), text)

    def test_splits_by_paragraphs(self):
        paragraphs = [("Абзац %d: %s" % (i, "текст " * 20)).strip() for i in range(12)]
        text = "\n\n".join(paragraphs)
        chunks = handlers.split_message(text, limit=250)
        self.assertGreater(len(chunks), 3)
        for chunk in chunks:
            self.assertLessEqual(handlers._utf16_len(chunk), 250)
            self.assertTrue(chunk.startswith("Абзац "))
        self.assertEqual(chunks, paragraphs)

    def test_prefers_spaces_and_keeps_words(self):
        words = ["слово%03d" % i for i in range(400)]
        text = " ".join(words)
        chunks = handlers.split_message(text, limit=100)
        self.assertGreater(len(chunks), 5)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 100)
            self.assertEqual(chunk, chunk.strip())
            self.assertNotIn("  ", chunk)
        self.assertEqual(" ".join(chunks).split(), words)

    def test_splits_by_utf16_length_for_emoji(self):
        text = "😀" * 3000  # каждый эмодзи занимает 2 единицы UTF-16
        chunks = handlers.split_message(text)
        self.assertEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertLessEqual(handlers._utf16_len(chunk), 4096)
        self.assertEqual("".join(chunks), text)

    def test_long_word_without_spaces(self):
        text = "x" * 5000
        chunks = handlers.split_message(text)
        self.assertEqual([len(chunk) for chunk in chunks], [4096, 904])
        self.assertEqual("".join(chunks), text)


class HandlerTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_start_sends_greeting_and_keyboard(self):
        update = make_update(text="/start", first_name="Алексей")
        context = make_context()

        await handlers.start(update, context)

        update.message.reply_html.assert_awaited_once()
        text = update.message.reply_html.await_args.args[0]
        self.assertIn("Здравствуйте", text)
        self.assertIn("Алексей", text)
        keyboard = update.message.reply_html.await_args.kwargs["reply_markup"]
        buttons = [button.text for row in keyboard.keyboard for button in row]
        self.assertIn(handlers.SUGGESTION_TARIFFS, buttons)
        self.assertIn(handlers.SUGGESTION_GAMES, buttons)
        self.assertIn(handlers.RESET_BUTTON_TEXT, buttons)
        self.assertTrue(keyboard.resize_keyboard)

    async def test_start_escapes_html_in_name(self):
        update = make_update(text="/start", first_name="<b>Хакер</b>")
        context = make_context()

        await handlers.start(update, context)

        text = update.message.reply_html.await_args.args[0]
        self.assertNotIn("<b>Хакер</b>", text)
        self.assertIn("&lt;b&gt;Хакер&lt;/b&gt;", text)

    async def test_help_lists_commands(self):
        update = make_update(text="/help")
        context = make_context()

        await handlers.help_command(update, context)

        text = update.message.reply_html.await_args.args[0]
        for command in ("/start", "/help", "/reset"):
            self.assertIn(command, text)

    async def test_chat_calls_llm_with_name_and_history(self):
        update = make_update(text="  Какие тарифы есть?  ", first_name="Алексей")
        history = [{"role": "user", "content": "Прошлый вопрос"}]
        context = make_context({"history": history})

        with mock.patch.object(handlers, "chat_with_llm", return_value="Ответ модели") as chat_mock:
            await handlers.chat(update, context)

        chat_mock.assert_called_once_with(
            "Какие тарифы есть?\n\n[Имя пользователя: Алексей]", history
        )
        context.bot.send_chat_action.assert_awaited_once()
        action_kwargs = context.bot.send_chat_action.await_args.kwargs
        self.assertEqual(action_kwargs["chat_id"], 1001)
        update.message.reply_text.assert_awaited_once_with("Ответ модели")
        context.bot.send_message.assert_not_awaited()

    async def test_chat_without_name_does_not_add_name_marker(self):
        update = make_update(text="Привет", first_name="   ")
        context = make_context()

        with mock.patch.object(handlers, "chat_with_llm", return_value="Ответ") as chat_mock:
            await handlers.chat(update, context)

        chat_mock.assert_called_once_with("Привет", [])

    async def test_chat_rejects_too_long_message(self):
        update = make_update(text="х" * 25)
        context = make_context()

        with mock.patch.dict(os.environ, {"MAX_USER_MESSAGE_LENGTH": "20"}):
            with mock.patch.object(handlers, "chat_with_llm") as chat_mock:
                await handlers.chat(update, context)

        chat_mock.assert_not_called()
        context.bot.send_chat_action.assert_not_awaited()
        text = update.message.reply_text.await_args.args[0]
        self.assertIn("слишком длинное", text)
        self.assertIn("20", text)

    async def test_chat_handles_llm_error_without_saving_history(self):
        update = make_update(text="Привет")
        chat_data = {"history": []}
        context = make_context(chat_data)
        error = LLMServiceError("Не удалось подключиться к Ollama по адресу http://localhost:11434.")

        with mock.patch.object(handlers, "chat_with_llm", side_effect=error):
            await handlers.chat(update, context)

        text = update.message.reply_text.await_args.args[0]
        self.assertIn("Не удалось получить ответ", text)
        self.assertIn("Ollama", text)
        self.assertEqual(chat_data["history"], [])
        context.bot.send_chat_action.assert_awaited_once()

    async def test_chat_handles_unexpected_error(self):
        update = make_update(text="Привет")
        context = make_context()

        with mock.patch.object(handlers, "chat_with_llm", side_effect=RuntimeError("boom")):
            with self.assertLogs("handlers", level="ERROR"):
                await handlers.chat(update, context)

        text = update.message.reply_text.await_args.args[0]
        self.assertIn("непредвиденная ошибка", text)

    async def test_chat_handles_empty_llm_reply(self):
        update = make_update(text="Привет")
        context = make_context()

        with mock.patch.object(handlers, "chat_with_llm", return_value="   \n  "):
            await handlers.chat(update, context)

        text = update.message.reply_text.await_args.args[0]
        self.assertIn("пустой ответ", text)

    async def test_chat_splits_long_reply_into_parts(self):
        update = make_update(text="Расскажи подробно")
        context = make_context()
        long_reply = "\n\n".join(
            "Абзац %02d: %s" % (i, "подробный текст " * 30) for i in range(30)
        )
        self.assertGreater(len(long_reply), 12000)

        with mock.patch.object(handlers, "chat_with_llm", return_value=long_reply):
            await handlers.chat(update, context)

        update.message.reply_text.assert_awaited_once()
        parts = [update.message.reply_text.await_args.args[0]]
        for call in context.bot.send_message.await_args_list:
            self.assertEqual(call.kwargs["chat_id"], 1001)
            parts.append(call.kwargs["text"])
        self.assertGreaterEqual(len(parts), 3)
        for part in parts:
            self.assertLessEqual(handlers._utf16_len(part), handlers.TELEGRAM_MAX_MESSAGE_LENGTH)
        self.assertEqual(" ".join(" ".join(parts).split()), " ".join(long_reply.split()))

    async def test_chat_keeps_dialog_history_between_messages(self):
        context = make_context({"history": []})
        first_update = make_update(text="Первый вопрос", first_name="Алексей")
        second_update = make_update(text="А второй?", first_name="Алексей")

        seen_histories = []

        def fake_chat(message, history):
            seen_histories.append([dict(item) for item in history])
            return "Первый ответ" if len(seen_histories) == 1 else "Второй ответ"

        with mock.patch.object(model_module.llm_service, "chat", side_effect=fake_chat) as service_chat:
            await handlers.chat(first_update, context)
            await handlers.chat(second_update, context)

        history = context.chat_data["history"]
        self.assertEqual(
            history,
            [
                {"role": "user", "content": "Первый вопрос\n\n[Имя пользователя: Алексей]"},
                {"role": "assistant", "content": "Первый ответ"},
                {"role": "user", "content": "А второй?\n\n[Имя пользователя: Алексей]"},
                {"role": "assistant", "content": "Второй ответ"},
            ],
        )
        self.assertEqual(service_chat.call_count, 2)
        # Во втором запросе модель уже видит первую пару сообщений.
        self.assertEqual(seen_histories[0], [])
        self.assertEqual(
            seen_histories[1],
            [
                {"role": "user", "content": "Первый вопрос\n\n[Имя пользователя: Алексей]"},
                {"role": "assistant", "content": "Первый ответ"},
            ],
        )

    async def test_chat_does_not_save_failed_exchange(self):
        context = make_context({"history": []})
        update = make_update(text="Привет")

        with mock.patch.object(
            model_module.llm_service, "chat", side_effect=LLMServiceError("Ollama недоступна")
        ):
            await handlers.chat(update, context)

        self.assertEqual(context.chat_data["history"], [])

    async def test_reset_clears_history(self):
        context = make_context({"history": [{"role": "user", "content": "старое"}]})
        update = make_update(text="/reset")

        await handlers.reset(update, context)

        self.assertEqual(context.chat_data["history"], [])
        text = update.message.reply_text.await_args.args[0]
        self.assertIn("очищен", text.lower())

    async def test_reset_works_without_chat_data(self):
        context = make_context()
        context.chat_data = None
        update = make_update(text="Сбросить диалог")

        await handlers.reset(update, context)

        update.message.reply_text.assert_awaited_once()

    async def test_unknown_command(self):
        update = make_update(text="/unknown")
        context = make_context()

        await handlers.unknown_command(update, context)

        text = update.message.reply_text.await_args.args[0]
        self.assertIn("/start", text)
        self.assertIn("/reset", text)

    async def test_unsupported_message(self):
        update = make_update(text=None)
        context = make_context()

        await handlers.unsupported(update, context)

        text = update.message.reply_text.await_args.args[0]
        self.assertIn("только текстовые", text)

    async def test_error_handler_notifies_user(self):
        update = make_update(text="Привет")
        context = make_context()
        context.error = RuntimeError("boom")

        with self.assertLogs("handlers", level="ERROR"):
            await handlers.error_handler(update, context)

        text = update.message.reply_text.await_args.args[0]
        self.assertIn("непредвиденная ошибка", text)

    async def test_error_handler_without_update_does_not_fail(self):
        context = make_context()
        context.error = RuntimeError("boom")

        with self.assertLogs("handlers", level="ERROR"):
            await handlers.error_handler(None, context)

    async def test_post_init_sets_commands_and_checks_ollama(self):
        application = SimpleNamespace(
            bot=SimpleNamespace(set_my_commands=mock.AsyncMock(return_value=True))
        )
        with mock.patch.object(handlers.llm_service, "is_available", return_value=True):
            with self.assertLogs("handlers", level="INFO") as logs:
                await handlers.post_init(application)

        application.bot.set_my_commands.assert_awaited_once()
        commands = application.bot.set_my_commands.await_args.args[0]
        self.assertEqual([c.command for c in commands], ["start", "help", "reset"])
        self.assertTrue(any("Ollama доступна" in line for line in logs.output))

    async def test_post_init_warns_when_ollama_is_unavailable(self):
        application = SimpleNamespace(
            bot=SimpleNamespace(set_my_commands=mock.AsyncMock(side_effect=RuntimeError("network")))
        )
        with mock.patch.object(handlers.llm_service, "is_available", return_value=False):
            with self.assertLogs("handlers", level="WARNING") as logs:
                await handlers.post_init(application)

        joined = "\n".join(logs.output)
        self.assertIn("меню команд", joined)
        self.assertIn("Ollama недоступна", joined)


class ModelTestCase(unittest.TestCase):
    def setUp(self):
        self.service = LLMService(prompt_file="prompts/prompt_1.txt")

    def test_system_prompt_loaded_from_file(self):
        self.assertIn("консультант по интернет-тарифам", self.service.system_prompt)
        self.assertIn("Гигабитный тариф", self.service.system_prompt)
        self.assertEqual(LLMService(prompt_file=None).system_prompt, model_module.DEFAULT_SYSTEM_PROMPT)

    def test_build_messages_uses_system_prompt_and_trims_history(self):
        history = [
            {"role": "user", "content": "вопрос %d" % i}
            if i % 2 == 0
            else {"role": "assistant", "content": "ответ %d" % i}
            for i in range(10)
        ]
        history.insert(0, {"role": "system", "content": "нельзя"})
        history.append({"role": "user", "content": "   "})
        history.append("мусор")
        history.append({"role": "tool", "content": "нельзя"})

        with mock.patch.dict(os.environ, {"LLM_HISTORY_MESSAGES": "4"}):
            messages = self.service.build_messages("Новый вопрос", history)

        self.assertEqual(len(messages), 6)
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("консультант", messages[0]["content"])
        self.assertEqual(
            [m["content"] for m in messages[1:5]],
            ["вопрос 6", "ответ 7", "вопрос 8", "ответ 9"],
        )
        self.assertEqual(messages[-1], {"role": "user", "content": "Новый вопрос"})

    def test_build_messages_with_zero_history_limit(self):
        history = [{"role": "user", "content": "старое"}]
        with mock.patch.dict(os.environ, {"LLM_HISTORY_MESSAGES": "0"}):
            messages = self.service.build_messages("Новый", history)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[-1]["content"], "Новый")

    def test_chat_sends_payload_and_returns_reply(self):
        history = [{"role": "user", "content": "Привет"}, {"role": "assistant", "content": "Здравствуйте"}]
        with mock.patch.dict(
            os.environ,
            {
                "OLLAMA_URL": "http://localhost:11434",
                "OLLAMA_MODEL": "gemma3:1b",
                "LLM_TEMPERATURE": "0.2",
                "LLM_MAX_TOKENS": "128",
                "LLM_TIMEOUT": "30",
            },
        ):
            with mock.patch(
                "model.urllib.request.urlopen",
                return_value=fake_urlopen_response({"message": {"content": "  Ответ модели  "}}),
            ) as urlopen_mock:
                reply = self.service.chat("Вопрос", history)

        self.assertEqual(reply, "Ответ модели")
        request = urlopen_mock.call_args.args[0]
        self.assertEqual(request.full_url, "http://localhost:11434/api/chat")
        self.assertEqual(request.get_method(), "POST")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "gemma3:1b")
        self.assertEqual(payload["stream"], False)
        self.assertEqual(payload["options"], {"temperature": 0.2, "num_predict": 128})
        self.assertEqual(
            [m["content"] for m in payload["messages"]],
            [self.service.system_prompt, "Привет", "Здравствуйте", "Вопрос"],
        )
        self.assertEqual(urlopen_mock.call_args.kwargs["timeout"], 30)

    def test_chat_rejects_empty_message(self):
        with mock.patch("model.urllib.request.urlopen") as urlopen_mock:
            with self.assertRaises(LLMServiceError) as ctx:
                self.service.chat("   ")
        urlopen_mock.assert_not_called()
        self.assertIn("пустым", str(ctx.exception))

    def test_chat_http_404_reports_missing_model(self):
        with mock.patch.dict(os.environ, {"OLLAMA_MODEL": "missing-model"}):
            with mock.patch(
                "model.urllib.request.urlopen",
                side_effect=http_error(404, '{"error": "model not found"}'),
            ):
                with self.assertRaises(LLMServiceError) as ctx:
                    self.service.chat("Привет")
        message = str(ctx.exception)
        self.assertIn("missing-model", message)
        self.assertIn("ollama pull missing-model", message)

    def test_chat_http_500_reports_error_detail(self):
        with mock.patch(
            "model.urllib.request.urlopen",
            side_effect=http_error(500, '{"error": "internal failure"}'),
        ):
            with self.assertRaises(LLMServiceError) as ctx:
                self.service.chat("Привет")
        message = str(ctx.exception)
        self.assertIn("500", message)
        self.assertIn("internal failure", message)

    def test_chat_connection_error(self):
        refused = urllib.error.URLError(ConnectionRefusedError("connection refused"))
        with mock.patch.dict(os.environ, {"OLLAMA_URL": "http://127.0.0.1:9"}):
            with mock.patch("model.urllib.request.urlopen", side_effect=refused):
                with self.assertRaises(LLMServiceError) as ctx:
                    self.service.chat("Привет")
                self.assertFalse(self.service.is_available())
        message = str(ctx.exception)
        self.assertIn("Не удалось подключиться к Ollama", message)
        self.assertIn("http://127.0.0.1:9", message)

    def test_chat_timeout_error(self):
        with mock.patch("model.urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(LLMServiceError) as ctx:
                self.service.chat("Привет")
        self.assertIn("Не удалось подключиться к Ollama", str(ctx.exception))

    def test_chat_empty_reply(self):
        with mock.patch(
            "model.urllib.request.urlopen",
            return_value=fake_urlopen_response({"message": {"content": "   "}}),
        ):
            with self.assertRaises(LLMServiceError) as ctx:
                self.service.chat("Привет")
        self.assertIn("пустой ответ", str(ctx.exception))

    def test_chat_invalid_json(self):
        with mock.patch(
            "model.urllib.request.urlopen", return_value=fake_urlopen_response(b"<html>oops</html>")
        ):
            with self.assertRaises(LLMServiceError) as ctx:
                self.service.chat("Привет")
        self.assertIn("некорректный ответ", str(ctx.exception))

    def test_chat_error_field_without_message(self):
        with mock.patch(
            "model.urllib.request.urlopen",
            return_value=fake_urlopen_response({"error": "something went wrong"}),
        ):
            with self.assertRaises(LLMServiceError) as ctx:
                self.service.chat("Привет")
        self.assertIn("something went wrong", str(ctx.exception))

    def test_is_available_and_list_models(self):
        with mock.patch.object(
            self.service, "_http_json", return_value={"models": [{"name": "gemma3:1b"}, {"model": "qwen:1b"}]}
        ):
            self.assertTrue(self.service.is_available())
            self.assertEqual(self.service.list_models(), ["gemma3:1b", "qwen:1b"])
        with mock.patch.object(self.service, "_http_json", side_effect=OSError("down")):
            self.assertFalse(self.service.is_available())
            self.assertEqual(self.service.list_models(), [])

    def test_chat_with_llm_appends_and_trims_history(self):
        history = []
        with mock.patch.dict(os.environ, {"LLM_HISTORY_MESSAGES": "4"}):
            with mock.patch.object(model_module.llm_service, "chat", return_value="Ответ") as chat_mock:
                for i in range(1, 4):
                    result = model_module.chat_with_llm("Вопрос %d" % i, history)
                    self.assertEqual(result, "Ответ")

        self.assertEqual(
            history,
            [
                {"role": "user", "content": "Вопрос 2"},
                {"role": "assistant", "content": "Ответ"},
                {"role": "user", "content": "Вопрос 3"},
                {"role": "assistant", "content": "Ответ"},
            ],
        )
        self.assertEqual(chat_mock.call_count, 3)

    def test_chat_with_llm_without_history(self):
        with mock.patch.object(model_module.llm_service, "chat", return_value="Ответ") as chat_mock:
            self.assertEqual(model_module.chat_with_llm("Вопрос"), "Ответ")
        chat_mock.assert_called_once_with("Вопрос", None)

    def test_chat_with_llm_does_not_change_history_on_error(self):
        history = [{"role": "user", "content": "старое"}]
        with mock.patch.object(
            model_module.llm_service, "chat", side_effect=LLMServiceError("Ollama недоступна")
        ):
            with self.assertRaises(LLMServiceError):
                model_module.chat_with_llm("Вопрос", history)
        self.assertEqual(history, [{"role": "user", "content": "старое"}])


class BotFactoryTestCase(unittest.TestCase):
    def test_build_application_registers_handlers_and_uses_api_base(self):
        application = bot_module.build_application(
            "123456:TEST-token-abcdefghij", "http://127.0.0.1:9000/bot"
        )
        self.assertEqual(len(application.handlers[0]), 7)
        self.assertEqual(len(application.error_handlers), 1)
        self.assertEqual(
            application.bot.base_url, "http://127.0.0.1:9000/bot123456:TEST-token-abcdefghij"
        )
        self.assertEqual(
            application.bot.base_file_url,
            "http://127.0.0.1:9000/file/bot123456:TEST-token-abcdefghij",
        )

    def test_build_application_default_telegram_api(self):
        application = bot_module.build_application("123456:TEST-token-abcdefghij")
        self.assertEqual(
            application.bot.base_url, "https://api.telegram.org/bot123456:TEST-token-abcdefghij"
        )

    def test_build_application_with_api_base_without_bot_suffix(self):
        api_base = get_api_base({"TELEGRAM_API_BASE": "http://127.0.0.1:9000"})
        application = bot_module.build_application("123456:TEST-token-abcdefghij", api_base)
        self.assertEqual(
            application.bot.base_url, "http://127.0.0.1:9000/bot123456:TEST-token-abcdefghij"
        )

    def test_main_without_token_returns_config_error_code(self):
        with mock.patch.object(bot_module, "setup_logging"), mock.patch.object(
            bot_module.dotenv, "load_dotenv"
        ), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TELEGRAM_BOT_TOKEN", None)
            with self.assertLogs("bot", level="ERROR") as logs:
                code = bot_module.main()
        self.assertEqual(code, 2)
        self.assertIn("TELEGRAM_BOT_TOKEN", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main(verbosity=2)
