# -*- coding: utf-8 -*-
"""Точка входа Telegram-бота «ШефБот» — кулинарного помощника.

Бот написан на Python с библиотекой python-telegram-bot и отвечает на
сообщения с помощью облачной языковой модели YandexGPT (API Yandex Cloud).
Перед запуском создайте файл .env по образцу .env.example и укажите
TELEGRAM_BOT_TOKEN (от @BotFather), YA_API_KEY и YA_FOLDER_ID.
"""

import logging
from logging.handlers import RotatingFileHandler
import os
import sys

import dotenv
from telegram import Update
from telegram.ext import Application

from config import ConfigError, get_api_base, load_token
from handlers import post_init, register_handlers
from model import llm_service

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
ENV_FILE = os.path.join(BASE_DIR, ".env")

logger = logging.getLogger(__name__)


def setup_logging():
    """Настроить логирование: файл logs/bot.log (ротация) и вывод в консоль."""
    log_formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    os.makedirs(LOG_DIR, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    # Убираем прежние обработчики, чтобы не дублировать вывод при повторном импорте.
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    file_handler = RotatingFileHandler(
        os.path.join(LOG_DIR, "bot.log"),
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(log_formatter)
    file_handler.setLevel(logging.DEBUG)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(log_formatter)
    stream_handler.setLevel(logging.INFO)

    root_logger.addHandler(file_handler)
    root_logger.addHandler(stream_handler)

    # Отключаем подробные логи HTTP-библиотек.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return root_logger


def build_application(token, api_base=None):
    """Собрать приложение python-telegram-bot с зарегистрированными обработчиками.

    Аргументы:
        token (str): токен Telegram-бота.
        api_base (str | None): базовый URL Bot API (для локального сервера);
            по умолчанию используется https://api.telegram.org/bot.
    """
    builder = Application.builder().token(token).post_init(post_init)
    if api_base:
        builder = builder.base_url(api_base)
        if api_base.endswith("/bot"):
            builder = builder.base_file_url(api_base[:-4] + "/file/bot")
        else:
            builder = builder.base_file_url(api_base)
    application = builder.build()
    register_handlers(application)
    return application


def main():
    """Точка входа: настройка логирования, проверка токена и запуск polling."""
    setup_logging()
    dotenv.load_dotenv(ENV_FILE, override=False)

    try:
        token = load_token()
    except ConfigError as exc:
        logger.error("%s", exc)
        return 2

    api_base = get_api_base()
    if api_base:
        logger.info("Используется Telegram Bot API: %s", api_base)

    application = build_application(token, api_base)
    logger.info(
        "Запуск бота. LLM: YandexGPT, модель %s (%s)", llm_service.model, llm_service.base_url
    )

    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        text = str(exc)
        if "Unauthorized" in text or exc.__class__.__name__ == "InvalidToken":
            logger.error(
                "Telegram отклонил токен бота. Проверьте TELEGRAM_BOT_TOKEN в файле .env "
                "(токен выдаёт @BotFather командой /newbot)."
            )
        else:
            logger.error("Бот остановлен из-за ошибки: %s", text)
        logger.debug("Подробности ошибки", exc_info=True)
        return 1

    logger.info("Бот остановлен")
    return 0


if __name__ == "__main__":
    sys.exit(main())
