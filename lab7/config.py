# -*- coding: utf-8 -*-
"""Настройки Telegram-бота, читаемые из переменных окружения и файла .env."""

import os
import re

# Формат токена от @BotFather: числовой id, двоеточие и строка из латинских
# букв, цифр, «_» и «-» (обычно 35 символов).
_TOKEN_RE = re.compile(r"^\d+:[A-Za-z0-9_-]{10,}$")


class ConfigError(RuntimeError):
    """Ошибка конфигурации с понятным пользователю текстом."""


def load_token(environ=None):
    """Вернуть токен Telegram-бота или выбросить ConfigError.

    Аргументы:
        environ (Mapping | None): словарь переменных окружения
            (по умолчанию os.environ).
    """
    env = os.environ if environ is None else environ
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    if not token:
        raise ConfigError(
            "Не задан токен Telegram-бота (TELEGRAM_BOT_TOKEN).\n"
            "1. Создайте файл .env в папке lab7 (пример — в .env.example).\n"
            "2. Получите токен у @BotFather в Telegram командой /newbot\n"
            "   и запишите его в .env: TELEGRAM_BOT_TOKEN=123456789:AAH..."
        )
    if not _TOKEN_RE.match(token):
        raise ConfigError(
            "TELEGRAM_BOT_TOKEN имеет неверный формат. "
            "Токен от @BotFather выглядит так: 123456789:AAH... (цифры, двоеточие и латинские буквы/цифры). "
            "Убедитесь, что вы заменили placeholder в .env на настоящий токен."
        )
    return token


def get_api_base(environ=None):
    """Вернуть базовый URL Telegram Bot API или None (стандартный сервер).

    Нужен для локального или тестового Bot API сервера, например
    http://127.0.0.1:8081/bot. Если в адресе нет суффикса /bot, он добавляется.
    """
    env = os.environ if environ is None else environ
    base = (env.get("TELEGRAM_API_BASE") or "").strip()
    if not base:
        return None
    base = base.rstrip("/")
    if not base.endswith("/bot"):
        base += "/bot"
    return base
