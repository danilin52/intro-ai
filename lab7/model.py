# -*- coding: utf-8 -*-
"""Сервис обращения к языковой модели через локальную Ollama.

API-ключи не используются: запросы идут на локальный адрес Ollama
(http://localhost:11434/api/chat), модель по умолчанию — gemma3:1b.
"""

import json
import logging
import os
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "gemma3:1b"
DEFAULT_HISTORY_MESSAGES = 8

DEFAULT_SYSTEM_PROMPT = (
    "Ты — дружелюбный и компетентный ИИ-помощник. "
    "Отвечай на русском языке, понятно и по делу."
)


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


class LLMService:
    """Взаимодействие с локальной языковой моделью через Ollama.

    Параметры (берутся из переменных окружения при каждом обращении):
        OLLAMA_URL — адрес Ollama (по умолчанию http://localhost:11434);
        OLLAMA_MODEL — имя модели (по умолчанию gemma3:1b);
        LLM_TIMEOUT — таймаут ожидания ответа, секунд (180);
        LLM_TEMPERATURE — температура генерации (0.3);
        LLM_MAX_TOKENS — максимальная длина ответа (512);
        LLM_HISTORY_MESSAGES — сколько последних сообщений диалога
            передавать модели (8, то есть 4 пары «вопрос — ответ»).
    """

    def __init__(self, prompt_file=None):
        """Инициализация сервиса LLM.

        Аргументы:
            prompt_file (str | None): путь к файлу с системным промптом
                (относительно папки lab7 или абсолютный).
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
        """Адрес API Ollama (переменная OLLAMA_URL)."""
        return os.environ.get("OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")

    @property
    def model(self):
        """Имя модели Ollama (переменная OLLAMA_MODEL)."""
        return os.environ.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)

    @property
    def timeout(self):
        """Таймаут ожидания ответа модели в секундах (LLM_TIMEOUT)."""
        return _env_int("LLM_TIMEOUT", 180)

    @property
    def temperature(self):
        """Температура генерации (LLM_TEMPERATURE)."""
        return _env_float("LLM_TEMPERATURE", 0.3)

    @property
    def max_tokens(self):
        """Максимальная длина ответа в токенах (LLM_MAX_TOKENS)."""
        return _env_int("LLM_MAX_TOKENS", 512)

    @property
    def history_limit(self):
        """Сколько последних сообщений истории передавать модели."""
        return _env_int("LLM_HISTORY_MESSAGES", DEFAULT_HISTORY_MESSAGES)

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

    def build_messages(self, message, history=None):
        """Собрать список сообщений для Ollama: system + история + вопрос.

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

    def chat(self, message, history=None):
        """Отправить сообщение языковой модели и вернуть её ответ.

        Аргументы:
            message (str): Сообщение пользователя.
            history (list | None): предыдущие сообщения диалога
                (словари с ключами role и content).

        Возвращает:
            str: Ответ языковой модели.

        Исключения:
            LLMServiceError: если модель недоступна или вернула ошибку.
        """
        message = (message or "").strip()
        if not message:
            raise LLMServiceError("Сообщение не должно быть пустым.")

        payload = {
            "model": self.model,
            "messages": self.build_messages(message, history),
            "stream": False,
            "options": {
                "temperature": self.temperature,
                "num_predict": self.max_tokens,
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


def chat_with_llm(user_message, history=None):
    """Чат с использованием сервиса LLM.

    В историю добавляется сообщение пользователя и ответ модели — только
    если запрос к модели прошёл успешно. История обрезается до последних
    LLM_HISTORY_MESSAGES сообщений.

    Аргументы:
        user_message (str): Сообщение пользователя.
        history (list | None): История сообщений (изменяется на месте).

    Возвращает:
        str: Ответ LLM.
    """
    reply = llm_service.chat(user_message, history)
    if history is not None:
        history.append({"role": "user", "content": user_message})
        history.append({"role": "assistant", "content": reply})
        limit = llm_service.history_limit
        if limit == 0:
            history.clear()
        elif limit > 0 and len(history) > limit:
            del history[:-limit]
    return reply
