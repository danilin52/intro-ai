# -*- coding: utf-8 -*-
"""Локальная проверка диалога с Шефом без Telegram (консольный чат).

Использует тот же системный промпт и сервис LLM (YandexGPT), что и бот.
Удобно, чтобы убедиться, что ключ Yandex Cloud работает, ещё до запуска бота.

Запуск:
    python demo.py
Команды в чате: /reset — очистить контекст, /exit — выход.
"""

import os
import sys

import dotenv

from model import LLMServiceError, chat_with_llm, llm_service

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _configure_stdout():
    """Включить UTF-8 в консоли Windows, чтобы корректно печатать кириллицу."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main():
    _configure_stdout()
    dotenv.load_dotenv(os.path.join(BASE_DIR, ".env"), override=False)

    print("Консольный чат с Шефом (YandexGPT, без Telegram). Команды: /reset, /exit.")
    print("YandexGPT: %s, модель: %s\n" % (llm_service.base_url, llm_service.model))

    history = []
    while True:
        try:
            text = input("Вы: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text.lower() in ("/exit", "/quit", "выход"):
            break
        if text.lower() in ("/reset", "сбросить диалог"):
            history.clear()
            print("Бот: Контекст диалога очищен.\n")
            continue

        llm_message = "%s\n\n[Имя пользователя: Гость]" % text
        try:
            reply = chat_with_llm(llm_message, history)
        except LLMServiceError as exc:
            print("Бот: Не удалось получить ответ: %s\n" % exc)
            continue
        print("Бот: %s\n" % reply)

    print("До встречи!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
