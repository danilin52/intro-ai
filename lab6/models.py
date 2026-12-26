# -*- coding: utf-8 -*-
"""Модели базы данных и сервис обращения к облачной модели YandexGPT.

Запросы идут по OpenAI-совместимому API Yandex Cloud AI Studio:
    POST https://llm.api.cloud.yandex.net/v1/chat/completions
с заголовком Authorization: Bearer <YA_API_KEY> и моделью
gpt://<YA_FOLDER_ID>/<YA_MODEL>/latest (по умолчанию yandexgpt-lite).
"""

import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import datetime

from flask_sqlalchemy import SQLAlchemy

logger = logging.getLogger(__name__)

# Инициализируем SQLAlchemy для работы с базой данных через Flask
db = SQLAlchemy()

DEFAULT_YANDEX_API_BASE = "https://llm.api.cloud.yandex.net/v1"
DEFAULT_YANDEX_MODEL = "yandexgpt-lite"
DEFAULT_HISTORY_MESSAGES = 8

DEFAULT_SYSTEM_PROMPT = (
    "Ты — Шеф, опытный и доброжелательный кулинарный консультант. "
    "Отвечай на русском языке, понятно и по делу: предлагай рецепты, "
    "подсказывай замены ингредиентов и идеи для блюд."
)


class ChatHistory(db.Model):
    """Модель SQLAlchemy для хранения истории общения пользователя с LLM.

    Атрибуты:
        id (int): Уникальный идентификатор записи.
        user_message (str): Сообщение пользователя.
        llm_reply (str): Ответ языковой модели.
        timestamp (datetime): Время создания записи.
    """

    __tablename__ = "chat_history"

    id = db.Column(db.Integer, primary_key=True)
    user_message = db.Column(db.Text, nullable=False)
    llm_reply = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, nullable=False, default=datetime.now)

    def to_dict(self):
        """Представить запись в виде словаря для JSON-ответа API."""
        return {
            "id": self.id,
            "user_message": self.user_message,
            "llm_reply": self.llm_reply,
            "timestamp": self.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            "time": self.timestamp.strftime("%H:%M"),
        }


class LLMServiceError(RuntimeError):
    """Понятная пользователю ошибка при обращении к языковой модели."""


def _env_int(name, default):
    """Прочитать целое число из переменной окружения с запасным значением."""
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_float(name, default):
    """Прочитать дробное число из переменной окружения с запасным значением."""
    try:
        return float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def clean_markdown(text):
    """Убрать простую Markdown-разметку из ответа модели.

    YandexGPT иногда оформляет ответ через **жирный**, # заголовки или
    * списки, хотя системный промпт просит обычный текст. Приложение
    выводит ответ как текст (textContent), поэтому разметку заменяем
    на обычные символы.
    """
    if not text:
        return text
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text, flags=re.S)
    text = re.sub(r"__(.+?)__", r"\1", text, flags=re.S)
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    lines = []
    for line in text.splitlines():
        line = re.sub(r"^\s{0,3}#{1,6}\s*", "", line)
        line = re.sub(r"^(\s*)[*•]\s+", r"\1— ", line)
        lines.append(line)
    return "\n".join(lines).strip()


class LLMService:
    """Взаимодействие с облачной моделью YandexGPT по API Yandex Cloud.

    Параметры (берутся из переменных окружения при каждом обращении):
        YA_API_KEY — API-ключ сервисного аккаунта Yandex Cloud (обязателен);
        YA_FOLDER_ID — идентификатор каталога Yandex Cloud (обязателен,
            если YA_MODEL не задан полным URI gpt://...);
        YA_MODEL — модель: yandexgpt-lite (Lite, по умолчанию), yandexgpt
            (Pro) или полный URI gpt://<folder>/<model>/latest;
        YANDEX_API_BASE — базовый URL OpenAI-совместимого API
            (по умолчанию https://llm.api.cloud.yandex.net/v1);
        LLM_TIMEOUT — таймаут ожидания ответа, секунд (120);
        LLM_TEMPERATURE — температура генерации (0.3);
        LLM_MAX_TOKENS — максимальная длина ответа в токенах (800);
        LLM_HISTORY_MESSAGES — сколько последних сообщений диалога
            передавать модели (8, то есть 4 пары «вопрос — ответ»).
    """

    def __init__(self, prompt_file=None):
        """Инициализация сервиса LLM.

        Аргументы:
            prompt_file (str | None): Путь к файлу с системным промптом
                (относительно папки lab6 или абсолютный).
        """
        self.prompt_file = prompt_file
        self.system_prompt = self._load_prompt(prompt_file)

    @staticmethod
    def _load_prompt(prompt_file):
        """Прочитать системный промпт из файла или вернуть промпт по умолчанию."""
        if not prompt_file:
            return DEFAULT_SYSTEM_PROMPT
        path = prompt_file
        if not os.path.isabs(path):
            base_dir = os.path.dirname(os.path.abspath(__file__))
            path = os.path.join(base_dir, path)
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read().strip()
            return text or DEFAULT_SYSTEM_PROMPT
        except FileNotFoundError:
            logger.warning("Файл системного промпта не найден: %s", path)
            return DEFAULT_SYSTEM_PROMPT

    @property
    def api_key(self):
        """API-ключ сервисного аккаунта Yandex Cloud (YA_API_KEY)."""
        return (os.environ.get("YA_API_KEY") or "").strip()

    @property
    def folder_id(self):
        """Идентификатор каталога Yandex Cloud (YA_FOLDER_ID)."""
        return (os.environ.get("YA_FOLDER_ID") or "").strip()

    @property
    def base_url(self):
        """Базовый URL API YandexGPT (YANDEX_API_BASE)."""
        return (os.environ.get("YANDEX_API_BASE") or DEFAULT_YANDEX_API_BASE).rstrip("/")

    @property
    def model(self):
        """Имя модели YandexGPT (YA_MODEL, по умолчанию yandexgpt-lite)."""
        value = (os.environ.get("YA_MODEL") or DEFAULT_YANDEX_MODEL).strip()
        return value or DEFAULT_YANDEX_MODEL

    @property
    def model_uri(self):
        """Полный URI модели для API: gpt://<folder_id>/<model>/latest."""
        model = self.model
        if model.startswith("gpt://"):
            return model
        return "gpt://%s/%s/latest" % (self.folder_id, model.strip("/"))

    @property
    def timeout(self):
        """Таймаут ожидания ответа модели в секундах (LLM_TIMEOUT)."""
        return _env_int("LLM_TIMEOUT", 120)

    @property
    def temperature(self):
        """Температура генерации (LLM_TEMPERATURE)."""
        return _env_float("LLM_TEMPERATURE", 0.3)

    @property
    def max_tokens(self):
        """Максимальная длина ответа в токенах (LLM_MAX_TOKENS)."""
        return _env_int("LLM_MAX_TOKENS", 800)

    @property
    def history_limit(self):
        """Сколько последних сообщений истории передавать модели."""
        return _env_int("LLM_HISTORY_MESSAGES", DEFAULT_HISTORY_MESSAGES)

    @property
    def config_error(self):
        """Текст ошибки настройки доступа к YandexGPT или None, если всё задано."""
        if not self.api_key:
            return (
                "Не задан API-ключ Yandex Cloud (YA_API_KEY). Добавьте его в файл .env: "
                "YA_API_KEY=... Ключ создаётся в консоли Yandex Cloud для сервисного аккаунта "
                "с ролью ai.languageModels.user (область действия yc.ai.languageModels.execute)."
            )
        if not self.model.startswith("gpt://") and not self.folder_id:
            return (
                "Не задан идентификатор каталога Yandex Cloud (YA_FOLDER_ID). "
                "Скопируйте его из консоли Yandex Cloud (вид b1g...) и добавьте в .env: "
                "YA_FOLDER_ID=b1g..."
            )
        return None

    def is_available(self):
        """Проверить, настроен ли доступ к YandexGPT (заданы ключ и каталог).

        Сетевые запросы не выполняются: метод показывает, хватает ли настроек
        для обращения к облачному API.
        """
        return self.config_error is None

    def build_messages(self, message, history=None):
        """Собрать список сообщений: system + последняя история + вопрос.

        В историю попадают только корректные сообщения с ролями user/assistant;
        передаются последние history_limit сообщений, чтобы не перегружать
        контекст модели.
        """
        messages = [{"role": "system", "content": self.system_prompt}]
        recent = []
        for item in history or []:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = item.get("content")
            if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                recent.append({"role": role, "content": content})
        limit = self.history_limit
        if limit > 0:
            recent = recent[-limit:]
        elif limit == 0:
            recent = []
        messages.extend(recent)
        messages.append({"role": "user", "content": message})
        return messages

    @staticmethod
    def _extract_error(exc):
        """Достать текст ошибки из тела HTTP-ответа YandexGPT."""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            return str(exc)
        try:
            data = json.loads(body)
        except (ValueError, TypeError):
            data = None
        if isinstance(data, dict):
            error = data.get("error")
            if isinstance(error, dict):
                message = error.get("message") or error.get("detail")
                if message:
                    return str(message)
            elif error:
                return str(error)
            if data.get("message"):
                return str(data["message"])
            if data.get("detail"):
                return str(data["detail"])
        return body.strip()[:300] or "HTTP %s" % getattr(exc, "code", "?")

    def _friendly_http_error(self, code, detail):
        """Превратить HTTP-ошибку YandexGPT в понятное пользователю исключение."""
        if code == 401:
            return LLMServiceError(
                "YandexGPT отклонил API-ключ (401 Unauthorized). Проверьте YA_API_KEY в файле .env: "
                "нужен действующий API-ключ сервисного аккаунта Yandex Cloud. Подробности: %s" % detail
            )
        if code == 403:
            return LLMServiceError(
                "YandexGPT запретил доступ (403 Forbidden). Проверьте, что сервисному аккаунту "
                "назначена роль ai.languageModels.user и верно указан YA_FOLDER_ID. Подробности: %s" % detail
            )
        if code == 404:
            return LLMServiceError(
                "Модель «%s» не найдена в YandexGPT (404). Проверьте YA_MODEL и YA_FOLDER_ID. "
                "Подробности: %s" % (self.model_uri, detail)
            )
        if code == 429:
            return LLMServiceError(
                "Превышен лимит запросов к YandexGPT (429). Подождите немного и повторите вопрос. "
                "Подробности: %s" % detail
            )
        if code == 400:
            return LLMServiceError("YandexGPT отклонил запрос (400): %s" % detail)
        if code >= 500:
            return LLMServiceError(
                "Сервис YandexGPT временно недоступен (код %s). Повторите попытку чуть позже. "
                "Подробности: %s" % (code, detail)
            )
        return LLMServiceError("YandexGPT вернул ошибку %s: %s" % (code, detail))

    def chat(self, message, history=None):
        """Отправить сообщение в YandexGPT и вернуть ответ модели.

        Аргументы:
            message (str): Сообщение пользователя.
            history (list | None): Предыдущие сообщения диалога
                (словари с ключами role и content).

        Возвращает:
            str: Ответ языковой модели.

        Исключения:
            LLMServiceError: Если доступ не настроен, сервис недоступен
                или вернул ошибку.
        """
        message = (message or "").strip()
        if not message:
            raise LLMServiceError("Сообщение не должно быть пустым.")
        config_error = self.config_error
        if config_error:
            raise LLMServiceError(config_error)

        payload = {
            "model": self.model_uri,
            "messages": self.build_messages(message, history),
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        request = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": "Bearer " + self.api_key,
                "Content-Type": "application/json; charset=utf-8",
                "Accept": "application/json",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = self._extract_error(exc)
            logger.error("YandexGPT HTTP %s: %s", exc.code, detail)
            raise self._friendly_http_error(exc.code, detail) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            logger.error("YandexGPT API недоступен (%s): %s", self.base_url, reason)
            raise LLMServiceError(
                "Не удалось подключиться к YandexGPT API по адресу %s. "
                "Проверьте подключение к интернету и повторите попытку." % self.base_url
            ) from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.error("YandexGPT вернул не JSON: %s", raw[:200])
            raise LLMServiceError("YandexGPT вернул некорректный ответ (не JSON).") from exc

        if not isinstance(data, dict):
            raise LLMServiceError("YandexGPT вернул некорректный ответ.")

        error = data.get("error")
        if error:
            if isinstance(error, dict):
                error = error.get("message") or str(error)
            raise LLMServiceError("YandexGPT вернул ошибку: %s" % error)

        reply = ""
        finish_reason = None
        choices = data.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            first = choices[0]
            finish_reason = first.get("finish_reason")
            message_obj = first.get("message")
            if isinstance(message_obj, dict) and isinstance(message_obj.get("content"), str):
                reply = message_obj["content"].strip()
        if not reply:
            if finish_reason and finish_reason not in ("stop", "length", None):
                raise LLMServiceError(
                    "Модель не смогла подготовить ответ (причина: %s). "
                    "Попробуйте переформулировать вопрос." % finish_reason
                )
            raise LLMServiceError(
                "Модель вернула пустой ответ. Попробуйте переформулировать вопрос."
            )
        cleaned = clean_markdown(reply)
        return cleaned or reply


llm_service = LLMService("prompts/prompt_1.txt")


def chat_with_llm(user_message, history=None):
    """Чат с использованием сервиса LLM.

    Аргументы:
        user_message (str): Сообщение пользователя.
        history (list | None): Предыдущие сообщения диалога
            (словари с ключами role и content).

    Возвращает:
        str: Ответ LLM.
    """
    return llm_service.chat(user_message, history)
