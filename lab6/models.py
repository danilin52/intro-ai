# -*- coding: utf-8 -*-
"""Модели базы данных и сервис обращения к языковой модели (Ollama)."""

import json
import logging
import os
import urllib.error
import urllib.request
from datetime import datetime

from flask_sqlalchemy import SQLAlchemy

logger = logging.getLogger(__name__)

# Инициализируем SQLAlchemy для работы с базой данных через Flask
db = SQLAlchemy()

DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "gemma3:1b"

DEFAULT_SYSTEM_PROMPT = (
    "Ты — дружелюбный и компетентный ИИ-помощник. "
    "Отвечай на русском языке, понятно и по делу."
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


class LLMService:
    """Класс для взаимодействия с локальной языковой моделью через Ollama.

    Атрибуты:
        system_prompt (str): Системный промпт для LLM.
        prompt_file (str | None): Путь к файлу с системным промптом.
    """

    def __init__(self, prompt_file=None):
        """Инициализация сервиса LLM.

        Аргументы:
            prompt_file (str): Путь к файлу с системным промптом для LLM.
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
    def base_url(self):
        """Адрес API Ollama (можно переопределить переменной OLLAMA_URL)."""
        return os.environ.get("OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")

    @property
    def model(self):
        """Имя модели (можно переопределить переменной OLLAMA_MODEL)."""
        return os.environ.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)

    @property
    def timeout(self):
        """Таймаут ожидания ответа модели в секундах."""
        try:
            return int(os.environ.get("LLM_TIMEOUT", "180"))
        except ValueError:
            return 180

    def _http_json(self, path, payload=None, timeout=5):
        """Выполнить GET или POST-запрос к Ollama и разобрать JSON-ответ."""
        data = None
        headers = {"Accept": "application/json"}
        method = "GET"
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
            method = "POST"
        request = urllib.request.Request(
            self.base_url + path, data=data, headers=headers, method=method
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise LLMServiceError("Ollama вернула некорректный ответ.") from exc

    def is_available(self):
        """Проверить, запущена ли Ollama и отвечает ли её API."""
        try:
            data = self._http_json("/api/tags", timeout=2)
            return isinstance(data, dict) and "models" in data
        except Exception:
            return False

    def list_models(self):
        """Вернуть список локально загруженных моделей Ollama."""
        try:
            data = self._http_json("/api/tags", timeout=3)
        except Exception:
            return []
        models = data.get("models", []) if isinstance(data, dict) else []
        return [item.get("name") or item.get("model") for item in models if item]

    @staticmethod
    def _extract_error(exc):
        """Достать текст ошибки из тела HTTP-ответа Ollama."""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            return str(exc)
        try:
            data = json.loads(body)
            if isinstance(data, dict) and data.get("error"):
                return str(data["error"])
        except (ValueError, TypeError):
            pass
        return body.strip()[:300] or "HTTP %s" % exc.code

    def chat(self, message):
        """Отправить сообщение языковой модели и вернуть её ответ.

        Аргументы:
            message (str): Сообщение пользователя.

        Возвращает:
            str: Ответ языковой модели.

        Исключения:
            LLMServiceError: Если модель недоступна или вернула ошибку.
        """
        message = (message or "").strip()
        if not message:
            raise LLMServiceError("Сообщение не должно быть пустым.")

        try:
            temperature = float(os.environ.get("LLM_TEMPERATURE", "0.5"))
        except ValueError:
            temperature = 0.5
        try:
            max_tokens = int(os.environ.get("LLM_MAX_TOKENS", "512"))
        except ValueError:
            max_tokens = 512

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": message},
            ],
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }

        try:
            data = self._http_json("/api/chat", payload, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            detail = self._extract_error(exc)
            logger.error("Ollama HTTP %s: %s", exc.code, detail)
            if exc.code == 404:
                raise LLMServiceError(
                    "Модель «%s» не найдена в Ollama. Загрузите её командой: "
                    "ollama pull %s." % (self.model, self.model)
                ) from exc
            raise LLMServiceError(
                "Ollama вернула ошибку %s: %s" % (exc.code, detail)
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            logger.error("Ollama недоступна (%s): %s", self.base_url, reason)
            raise LLMServiceError(
                "Не удалось подключиться к Ollama по адресу %s. "
                "Убедитесь, что Ollama запущена, и повторите попытку."
                % self.base_url
            ) from exc

        if isinstance(data, dict) and data.get("error") and not data.get("message"):
            raise LLMServiceError("Ollama вернула ошибку: %s" % data["error"])

        reply = ""
        if isinstance(data, dict):
            reply = ((data.get("message") or {}).get("content") or "").strip()
        if not reply:
            raise LLMServiceError(
                "Модель вернула пустой ответ. Попробуйте переформулировать вопрос."
            )
        return reply


llm_service = LLMService("prompts/prompt_1.txt")


def chat_with_llm(user_message):
    """Чат с использованием сервиса LLM.

    Аргументы:
        user_message (str): Сообщение пользователя.

    Возвращает:
        str: Ответ LLM.
    """
    return llm_service.chat(user_message)
