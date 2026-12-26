# -*- coding: utf-8 -*-
"""Обработчики команд и сообщений Telegram-бота «ШефБот»."""

import asyncio
import html
import logging
import os

from telegram import (
    BotCommand,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from model import LLMServiceError, chat_with_llm, llm_service

logger = logging.getLogger(__name__)

# Ограничение Telegram на длину одного текстового сообщения.
TELEGRAM_MAX_MESSAGE_LENGTH = 4096

DEFAULT_MAX_USER_MESSAGE_LENGTH = 4000

SUGGESTION_DINNER = "Что приготовить на ужин из курицы?"
SUGGESTION_DESSERT = "Дай рецепт шоколадного брауни"
RESET_BUTTON_TEXT = "Сбросить диалог"

BOT_COMMANDS = [
    BotCommand("start", "Запустить бота и показать приветствие"),
    BotCommand("help", "Справка по возможностям бота"),
    BotCommand("reset", "Очистить контекст диалога"),
]

HELP_TEXT = (
    "ℹ️ <b>Как я работаю</b>\n\n"
    "Я — Шеф, кулинарный помощник. Напишите, что приготовить, какие продукты есть "
    "под рукой или какой рецепт нужен, — я отвечу с помощью облачной языковой "
    "модели YandexGPT.\n\n"
    "Я помню последние сообщения диалога, поэтому можно уточнять: "
    "«А если без сливок?», «Сколько это займёт времени?».\n\n"
    "Команды:\n"
    "/start — приветствие и клавиатура с готовыми вопросами\n"
    "/help — эта справка\n"
    "/reset — очистить контекст диалога и начать заново\n\n"
    "Кнопка «Сбросить диалог» на клавиатуре делает то же, что /reset."
)


def max_user_message_length():
    """Максимальная длина сообщения пользователя (MAX_USER_MESSAGE_LENGTH)."""
    try:
        return int(os.environ.get("MAX_USER_MESSAGE_LENGTH", str(DEFAULT_MAX_USER_MESSAGE_LENGTH)))
    except (TypeError, ValueError):
        return DEFAULT_MAX_USER_MESSAGE_LENGTH


def main_keyboard():
    """Клавиатура с готовыми вопросами и кнопкой сброса диалога."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(SUGGESTION_DINNER)],
            [KeyboardButton(SUGGESTION_DESSERT), KeyboardButton(RESET_BUTTON_TEXT)],
        ],
        resize_keyboard=True,
        input_field_placeholder="Спросите о рецепте…",
    )


def _utf16_len(text):
    """Длина строки в единицах UTF-16 (так длину сообщения считает Telegram)."""
    return len(text.encode("utf-16-le")) // 2


def split_message(text, limit=TELEGRAM_MAX_MESSAGE_LENGTH):
    """Разбить длинный ответ на части не длиннее limit (в единицах UTF-16).

    Старается резать по переносам строк, затем по пробелам, а если их нет —
    по границе символов. Возвращает список непустых частей.
    """
    text = (text or "").strip()
    if not text:
        return []
    if _utf16_len(text) <= limit:
        return [text]

    chunks = []
    remaining = text
    while remaining:
        if _utf16_len(remaining) <= limit:
            chunk = remaining.strip()
            if chunk:
                chunks.append(chunk)
            break

        # Двоичный поиск максимальной длины префикса в единицах UTF-16.
        low, high = 1, min(len(remaining), limit)
        while low < high:
            middle = (low + high + 1) // 2
            if _utf16_len(remaining[:middle]) <= limit:
                low = middle
            else:
                high = middle - 1
        cut = max(1, low)

        window = remaining[:cut]
        split_at = window.rfind("\n")
        if split_at < cut // 2:
            space_at = window.rfind(" ")
            if space_at > split_at:
                split_at = space_at

        if split_at > 0:
            chunk = remaining[:split_at]
            remaining = remaining[split_at:].lstrip()
        else:
            chunk = remaining[:cut]
            remaining = remaining[cut:].lstrip()

        chunk = chunk.strip()
        if chunk:
            chunks.append(chunk)
    return chunks


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработчик команды /start: приветствие и клавиатура с подсказками."""
    message = update.message
    if message is None:
        return
    user = update.effective_user
    name = html.escape((getattr(user, "first_name", "") or "друг").strip() or "друг")
    text = (
        f"Здравствуйте, <b>{name}</b>! 👋\n\n"
        "Я — Шеф, кулинарный помощник. Подскажу, что приготовить, дам рецепт "
        "и чем заменить продукты. Отвечаю с помощью облачной модели YandexGPT "
        "и помню контекст последних сообщений.\n\n"
        "Выберите готовый вопрос на клавиатуре или напишите свой. "
        "Команды: /help — справка, /reset — начать диалог заново."
    )
    logger.info("Команда /start от user_id=%s", getattr(user, "id", "?"))
    await message.reply_html(text, reply_markup=main_keyboard())


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработчик команды /help."""
    message = update.message
    if message is None:
        return
    logger.info("Команда /help от user_id=%s", getattr(update.effective_user, "id", "?"))
    await message.reply_html(HELP_TEXT)


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Очистить историю диалога (команда /reset или кнопка «Сбросить диалог»)."""
    message = update.message
    if message is None:
        return
    if context.chat_data is not None:
        context.chat_data["history"] = []
    logger.info("История диалога очищена (user_id=%s)", getattr(update.effective_user, "id", "?"))
    await message.reply_text(
        "🧹 Контекст диалога очищен. Можете задать новый вопрос — "
        "я отвечу так, будто мы только познакомились."
    )


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Ответ на неизвестную команду."""
    message = update.message
    if message is None:
        return
    await message.reply_text(
        "Не знаю такую команду. Доступны /start, /help и /reset — "
        "а ещё можно просто написать вопрос текстом."
    )


async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Основной обработчик: отправить текст в LLM и вернуть ответ.

    Запрос к модели выполняется в отдельном потоке (asyncio.to_thread),
    чтобы не блокировать цикл событий и другие чаты.
    """
    message = update.message
    if message is None:
        return

    text = (message.text or "").strip()
    if not text:
        await message.reply_text("Напишите вопрос текстом — например: «Что приготовить из курицы и риса?»")
        return

    limit = max_user_message_length()
    if len(text) > limit:
        await message.reply_text(
            "Сообщение слишком длинное (%d символов). Максимум — %d символов. "
            "Сократите вопрос и попробуйте снова." % (len(text), limit)
        )
        return

    user = update.effective_user
    user_id = getattr(user, "id", "?")
    name = (getattr(user, "first_name", "") or "").strip()
    # Передаём модели имя пользователя, как требует системный промпт.
    llm_message = "%s\n\n[Имя пользователя: %s]" % (text, name) if name else text

    history = []
    if context.chat_data is not None:
        history = context.chat_data.setdefault("history", [])

    logger.info("Сообщение от user_id=%s (%s): %s", user_id, name or "без имени", text[:200])

    try:
        await context.bot.send_chat_action(chat_id=message.chat_id, action=ChatAction.TYPING)
    except Exception as exc:  # статус «печатает» не критичен для ответа
        logger.debug("Не удалось отправить статус «печатает»: %s", exc)

    try:
        reply = await asyncio.to_thread(chat_with_llm, llm_message, history)
    except LLMServiceError as exc:
        logger.warning("Ошибка LLM для user_id=%s: %s", user_id, exc)
        await message.reply_text(
            "⚠️ Не удалось получить ответ от языковой модели.\n\n%s\n\n"
            "Попробуйте повторить вопрос чуть позже." % exc
        )
        return
    except Exception:
        logger.exception("Непредвиденная ошибка при обращении к LLM (user_id=%s)", user_id)
        await message.reply_text("⚠️ Произошла непредвиденная ошибка. Попробуйте ещё раз чуть позже.")
        return

    parts = split_message(reply)
    if not parts:
        await message.reply_text("Модель вернула пустой ответ. Попробуйте переформулировать вопрос.")
        return

    logger.info("Ответ для user_id=%s: %d символов, частей: %d", user_id, len(reply), len(parts))
    for index, part in enumerate(parts):
        if index == 0:
            await message.reply_text(part)
        else:
            await context.bot.send_message(chat_id=message.chat_id, text=part)


async def unsupported(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Ответ на нетекстовые сообщения (стикеры, фото, голосовые и т. п.)."""
    message = update.message
    if message is None:
        return
    await message.reply_text(
        "Я понимаю только текстовые сообщения 🙂 "
        "Напишите вопрос словами, например: «Что приготовить на ужин из курицы?»"
    )


async def error_handler(update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Логировать необработанные ошибки и сообщать о них пользователю."""
    logger.error("Необработанная ошибка: %s", context.error, exc_info=context.error)
    message = getattr(update, "effective_message", None) if update is not None else None
    if message is None:
        return
    try:
        await message.reply_text("⚠️ Произошла непредвиденная ошибка. Попробуйте ещё раз чуть позже.")
    except Exception:
        logger.exception("Не удалось сообщить пользователю об ошибке")


async def post_init(application: Application) -> None:
    """Вызывается после инициализации приложения перед началом polling."""
    try:
        await application.bot.set_my_commands(BOT_COMMANDS)
    except Exception as exc:
        logger.warning("Не удалось установить меню команд: %s", exc)
    if llm_service.is_available():
        logger.info("YandexGPT настроен: модель %s (%s)", llm_service.model, llm_service.base_url)
    else:
        logger.warning(
            "YandexGPT не настроен: %s Бот запустится, но на вопросы будет отвечать "
            "сообщением об ошибке, пока ключи не будут указаны в .env",
            llm_service.config_error,
        )


# Нетекстовые сообщения, на которые бот вежливо отвечает подсказкой.
UNSUPPORTED_FILTERS = (
    filters.PHOTO
    | filters.Sticker.ALL
    | filters.VOICE
    | filters.AUDIO
    | filters.VIDEO
    | filters.VIDEO_NOTE
    | filters.ANIMATION
    | filters.Document.ALL
    | filters.LOCATION
    | filters.CONTACT
)


def register_handlers(application: Application) -> None:
    """Зарегистрировать все обработчики команд и сообщений."""
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler(["reset", "clear"], reset))
    application.add_handler(MessageHandler(filters.COMMAND, unknown_command))
    application.add_handler(MessageHandler(filters.Regex("^%s$" % RESET_BUTTON_TEXT), reset))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))
    application.add_handler(MessageHandler(UNSUPPORTED_FILTERS, unsupported))
    application.add_error_handler(error_handler)
