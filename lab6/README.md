# Лабораторная работа № 6. Интеграция с веб-приложениями

Веб-приложение **Flask LLM Chat** на Flask для общения с языковой моделью. История чата сохраняется в базе данных SQLite с помощью SQLAlchemy (Flask-SQLAlchemy). В качестве LLM используется локальная модель `gemma3:1b` через Ollama — API-ключи не требуются.

## Скриншоты работы

Скриншоты сделаны при реальном запуске приложения с локальной моделью `gemma3:1b` через Ollama.

![Приветственный экран приложения](screenshots/welcome.png)

![Диалог с ассистентом: вопросы о тарифах и ответы модели](screenshots/chat.png)

![Обработка ошибки: Ollama недоступна, сообщение не сохраняется в историю](screenshots/error.png)

## Что реализовано

| Требование из задания | Реализация |
| :-- | :-- |
| Веб-приложение на Flask | `app.py`, шаблон `templates/index.html`, статика в `static/` |
| Общение с языковой моделью (LLM) | `models.py` → `LLMService.chat()` → `POST http://localhost:11434/api/chat` (Ollama, модель `gemma3:1b`) с системным промптом из `prompts/prompt_1.txt` |
| Сохранение истории чата | Модель SQLAlchemy `ChatHistory` (`chat_history`: `id`, `user_message`, `llm_reply`, `timestamp`), SQLite-база `instance/site.db` |
| История сохраняется между сессиями | Серверный рендеринг истории в Jinja2 + `GET /api/history`; проверено перезагрузкой страницы и перезапуском сервера |
| Обработка ошибок | Понятные сообщения при недоступной Ollama, отсутствующей модели, пустом/слишком длинном сообщении; коды `400`, `413`, `502`, `500` |
| Дополнительно | Кнопка «Очистить историю», счётчик сообщений, индикатор набора текста, подсказки-вопросы, отправка по Enter, адаптивная вёрстка, автотесты |

## Архитектура (MVC)

```text
Браузер (templates/index.html + static/script.js)
        │  POST /chat  { message }
        ▼
Flask-приложение (app.py — контроллер)
        ├──► LLMService (models.py) ──► Ollama http://localhost:11434/api/chat ──► gemma3:1b
        │                                   (системный промпт prompts/prompt_1.txt)
        └──► ChatHistory (SQLAlchemy) ──► SQLite instance/site.db
                                            │
        ◄───────────────────────────────────┘
        │  JSON { reply, entry }  →  script.js добавляет ответ в чат
        ▼
При перезагрузке страницы Flask читает историю из БД и рендерит её в index.html
```

Распределение по MVC:

- **Model** — `models.py`: модель БД `ChatHistory` и сервис `LLMService` (обращение к Ollama, обработка ошибок).
- **View** — `templates/index.html` (шаблон Jinja2) и `static/` (`style.css`, `script.js`, `logo.png`).
- **Controller** — `app.py`: маршруты Flask, валидация запросов, вызов LLM, сохранение в БД, JSON API.

## Структура проекта

```text
lab6/
├── app.py                 # Flask-приложение: маршруты, контроллеры, JSON API
├── models.py              # SQLAlchemy: ChatHistory, LLMService, chat_with_llm
├── requirements.txt       # зависимости (Flask, Flask-SQLAlchemy, SQLAlchemy, greenlet)
├── README.md
├── prompts/
│   └── prompt_1.txt       # системный промпт: оператор техподдержки и тарифы
├── templates/
│   └── index.html         # HTML-шаблон чата (Jinja2)
├── static/
│   ├── style.css          # оформление интерфейса
│   ├── script.js          # отправка сообщений, вывод ответа, очистка истории
│   └── logo.png           # логотип приложения
├── screenshots/
│   ├── welcome.png        # приветственный экран
│   ├── chat.png           # диалог с реальными ответами модели
│   └── error.png          # обработка недоступности Ollama
├── tests/
│   └── test_app.py        # автотесты (unittest, без реальной Ollama)
└── .gitignore             # venv, __pycache__, instance/, *.db
```

## Запуск

### 1. Подготовить Ollama и модель

1. Установите и запустите Ollama: <https://ollama.com/download>. После установки она работает в трее и слушает `http://localhost:11434`.
2. Загрузите модель (один раз):

```bash
ollama pull gemma3:1b
```

3. Проверьте, что модель доступна:

```bash
ollama list
```

### 2. Создать виртуальное окружение и установить зависимости

Windows (PowerShell / cmd):

```powershell
cd lab6
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

Linux / macOS:

```bash
cd lab6
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Запустить приложение

```bash
python app.py
```

Откройте в браузере: <http://127.0.0.1:5000/>.

При первом запуске автоматически создаётся база данных `instance/site.db` с таблицей `chat_history` (папка `instance/` не попадает в git).

## Переменные окружения

| Переменная | По умолчанию | Назначение |
| :-- | :-- | :-- |
| `DATABASE_URL` | `sqlite:///site.db` | Строка подключения SQLAlchemy; относительный путь SQLite — в папке `instance/` |
| `OLLAMA_URL` | `http://localhost:11434` | Адрес API Ollama |
| `OLLAMA_MODEL` | `gemma3:1b` | Имя модели Ollama |
| `LLM_TIMEOUT` | `180` | Таймаут ожидания ответа модели, секунд |
| `LLM_TEMPERATURE` | `0.5` | Температура генерации |
| `LLM_MAX_TOKENS` | `512` | Максимальная длина ответа (`num_predict`) |
| `MAX_MESSAGE_LENGTH` | `4000` | Максимальная длина сообщения пользователя, символов |
| `HOST` | `127.0.0.1` | Адрес, на котором слушает Flask |
| `PORT` | `5000` | Порт приложения |
| `FLASK_DEBUG` | `1` | Режим отладки и автоперезагрузки; `0` — выключить |

Пример для PowerShell:

```powershell
$env:OLLAMA_MODEL = "gemma3:1b"
$env:PORT = "5000"
$env:FLASK_DEBUG = "0"
python app.py
```

## API сервера

| Метод | Путь | Описание |
| :-- | :-- | :-- |
| `GET` | `/` | Страница чата с историей из базы данных |
| `POST` | `/chat` | Принять `{"message": "..."}`, получить ответ LLM, сохранить пару в БД |
| `GET` | `/api/history` | Вся история чата в JSON |
| `DELETE` | `/api/history` | Очистить историю чата |
| `GET` | `/api/health` | Состояние сервера и доступность Ollama |

Пример запроса:

```bash
curl -s -X POST http://127.0.0.1:5000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Какие тарифы домашнего интернета есть?"}'
```

Пример ответа:

```json
{
  "reply": "Здравствуйте! ...",
  "entry": {
    "id": 1,
    "user_message": "Какие тарифы домашнего интернета есть?",
    "llm_reply": "Здравствуйте! ...",
    "timestamp": "2026-12-21 23:08:17",
    "time": "23:08"
  }
}
```

Коды ошибок `POST /chat`:

- `400` — тело запроса не JSON, нет поля `message`, пустое сообщение или `message` не строка;
- `413` — сообщение длиннее `MAX_MESSAGE_LENGTH` или запрос больше 64 КБ;
- `502` — Ollama недоступна, модель не найдена или вернула пустой ответ (запись в историю не сохраняется);
- `500` — не удалось записать сообщение в базу данных.

## База данных

Таблица `chat_history` в SQLite (`instance/site.db`):

```sql
CREATE TABLE chat_history (
    id INTEGER NOT NULL,
    user_message TEXT NOT NULL,
    llm_reply TEXT NOT NULL,
    timestamp DATETIME NOT NULL,
    PRIMARY KEY (id)
);
```

Пример реального содержимого базы после демонстрационного диалога:

| id | user_message | llm_reply | timestamp |
| :-- | :-- | :-- | :-- |
| 1 | Какие тарифы домашнего интернета есть? | Подробный ответ со списком всех пяти тарифов (1657 символов) | 2026-12-21 23:08:17 |
| 2 | Чем отличается игровой тариф от гигабитного? Ответь кратко. | «Игровой тариф обеспечивает максимальную скорость и приоритет для игр, а гигабитный – максимальную скорость для всех задач.» | 2026-12-21 23:10:01 |

После перезапуска сервера обе записи остались в базе и отобразились на странице.

## Проверка

### Автотесты

```bash
python -m unittest discover -s tests -v
```

10 тестов (`tests/test_app.py`) проверяют без обращения к реальной Ollama:

- отображение главной страницы и пустого состояния;
- сохранение сообщения и ответа в БД и отображение истории;
- валидацию запросов (`400`, `413`);
- ошибку LLM (`502`) без сохранения в историю;
- экранирование HTML в сообщениях пользователя и ответах модели;
- очистку истории;
- JSON-ответ `404` для неизвестного API-маршрута;
- `/api/health` в онлайн- и офлайн-режиме;
- понятную ошибку `LLMServiceError` при недоступной Ollama.

### Ручная проверка с реальной моделью

1. Запущены Ollama и `python app.py`.
2. На странице заданы два вопроса — получены ответы `gemma3:1b`, в счётчике «сообщений: 4», в `chat_history` две записи.
3. Перезагрузка страницы — история на месте.
4. Перезапуск Flask-сервера — история по-прежнему в базе и на странице.
5. Запуск с недоступной Ollama (`OLLAMA_URL=http://127.0.0.1:9`) — индикатор «Ollama недоступна», в чате понятное сообщение об ошибке, история не пополняется.
6. Кнопка «Очистить историю» — записи удаляются из БД, возвращается приветственный экран.
