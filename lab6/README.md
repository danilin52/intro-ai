# Лабораторная работа № 6. Интеграция с веб-приложениями

Учебное веб-приложение **«Шеф-повар»** на Flask — чат с кулинарным ИИ-помощником. Шеф подсказывает рецепты, идеи блюд из имеющихся продуктов и замены ингредиентов. История чата сохраняется в базе данных SQLite с помощью SQLAlchemy (Flask-SQLAlchemy). Ответы генерирует облачная языковая модель **YandexGPT** (Yandex Cloud AI Studio) через OpenAI-совместимый API.

## Скриншоты работы

Скриншоты сделаны при реальном запуске приложения с облачной моделью YandexGPT (`yandexgpt-lite`) через API Yandex Cloud.

![Приветственный экран приложения «Шеф-повар»](screenshots/chef-welcome.png)

![Диалог с Шефом: вопрос о замене сливок и пармезана в карбонаре — ответ YandexGPT](screenshots/chef-chat.png)

![Ошибка YandexGPT при неверном API-ключе (401): понятное сообщение в чате, запись в историю не добавляется](screenshots/chef-error.png)

## Что реализовано

| Требование из задания | Реализация |
| :-- | :-- |
| Веб-приложение на Flask | `app.py`, шаблон `templates/index.html`, статика в `static/` |
| Общение с языковой моделью (LLM) | `models.py` → `LLMService.chat()` → `POST https://llm.api.cloud.yandex.net/v1/chat/completions` (YandexGPT, модель `yandexgpt-lite`) с системным промптом из `prompts/prompt_1.txt` и последними сообщениями диалога из БД |
| Сохранение истории чата | Модель SQLAlchemy `ChatHistory` (`chat_history`: `id`, `user_message`, `llm_reply`, `timestamp`), SQLite-база `instance/site.db` |
| История сохраняется между сессиями | Серверный рендеринг истории в Jinja2 + `GET /api/history`; проверено перезагрузкой страницы и перезапуском сервера |
| Обработка ошибок | Понятные сообщения при неверном API-ключе (401), нехватке прав (403), отсутствии модели (404), лимите запросов (429), недоступности сервиса и сети, пустом/слишком длинном сообщении; коды `400`, `413`, `502`, `500` |
| Дополнительно | Кнопка «Очистить историю», счётчик сообщений, индикатор набора текста, подсказки-вопросы, отправка по Enter, контекст последних сообщений для модели, очистка случайной Markdown-разметки в ответе, адаптивная вёрстка, автотесты |

## Архитектура (MVC)

```text
Браузер (templates/index.html + static/script.js)
        │  POST /chat  { message }
        ▼
Flask-приложение (app.py — контроллер)
        ├──► LLMService (models.py) ──► YandexGPT API https://llm.api.cloud.yandex.net/v1/chat/completions
        │                                   (system: prompts/prompt_1.txt + последние 8 сообщений из БД + вопрос)
        └──► ChatHistory (SQLAlchemy) ──► SQLite instance/site.db
                                            │
        ◄───────────────────────────────────┘
        │  JSON { reply, entry }  →  script.js добавляет ответ в чат
        ▼
При перезагрузке страницы Flask читает историю из БД и рендерит её в index.html
```

Распределение по MVC:

- **Model** — `models.py`: модель БД `ChatHistory` и сервис `LLMService` (обращение к YandexGPT, обработка ошибок).
- **View** — `templates/index.html` (шаблон Jinja2) и `static/` (`style.css`, `script.js`, `logo.png`).
- **Controller** — `app.py`: маршруты Flask, валидация запросов, вызов LLM, сохранение в БД, JSON API.

## Структура проекта

```text
lab6/
├── app.py                 # Flask-приложение: маршруты, контроллеры, JSON API
├── models.py              # SQLAlchemy: ChatHistory, LLMService (YandexGPT), chat_with_llm
├── requirements.txt       # зависимости (Flask, Flask-SQLAlchemy, SQLAlchemy, python-dotenv, greenlet)
├── .env.example           # образец настроек (скопировать в .env)
├── README.md
├── prompts/
│   └── prompt_1.txt       # системный промпт: Шеф-повар, рецепты и замены продуктов
├── templates/
│   └── index.html         # HTML-шаблон чата (Jinja2)
├── static/
│   ├── style.css          # оформление интерфейса
│   ├── script.js          # отправка сообщений, вывод ответа, очистка истории
│   └── logo.png           # логотип приложения
├── screenshots/
│   ├── chef-welcome.png   # приветственный экран
│   ├── chef-chat.png      # диалог с реальными ответами YandexGPT
│   └── chef-error.png     # обработка ошибки YandexGPT
├── tests/
│   └── test_app.py        # 19 автотестов (unittest, без реальной сети)
└── .gitignore             # venv, __pycache__, instance/, .env, *.db
```

## Запуск

### 1. Получить API-ключ и каталог Yandex Cloud

1. Войдите в [консоль Yandex Cloud](https://console.yandex.cloud/) под своей учётной записью Яндекс. Если облака и каталога ещё нет — создайте их. Для запросов к YandexGPT должен быть активен платёжный аккаунт (подойдёт пробный грант, если он доступен).
2. Скопируйте **идентификатор каталога** (Folder ID, вид `b1g...`) — он нужен для переменной `YA_FOLDER_ID`.
3. Создайте **сервисный аккаунт** в каталоге и назначьте ему роль `ai.languageModels.user` (доступ к языковым моделям YandexGPT).
4. Для этого сервисного аккаунта создайте **API-ключ** с областью действия `yc.ai.languageModels.execute`. Секрет ключа показывается один раз — скопируйте его в `YA_API_KEY`.

Подробнее: [Создание API-ключа](https://yandex.cloud/ru/docs/iam/operations/api-key/create).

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

### 3. Настроить `.env`

Windows (PowerShell):

```powershell
Copy-Item .env.example .env
```

Linux / macOS: `cp .env.example .env`. Откройте `.env` и укажите полученные значения:

```env
YA_API_KEY=ваш_API_ключ_Yandex_Cloud
YA_FOLDER_ID=b1gxxxxxxxxxxxxxxxxxxxx
```

Файл `.env` исключён из git через `.gitignore`; в репозитории хранится только `.env.example` с placeholder.

### 4. Запустить приложение

```bash
python app.py
```

Откройте в браузере: <http://127.0.0.1:5000/>.

При первом запуске автоматически создаётся база данных `instance/site.db` с таблицей `chat_history` (папка `instance/` не попадает в git). В шапке приложения отображается статус «YandexGPT готов», если ключ и каталог заданы.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
| :-- | :-- | :-- |
| `YA_API_KEY` | — (обязательна) | API-ключ сервисного аккаунта Yandex Cloud |
| `YA_FOLDER_ID` | — (обязательна) | Идентификатор каталога Yandex Cloud (`b1g...`) |
| `YA_MODEL` | `yandexgpt-lite` | Модель: `yandexgpt-lite` (Lite), `yandexgpt` (Pro) или полный URI `gpt://<folder>/<model>/latest` |
| `YANDEX_API_BASE` | `https://llm.api.cloud.yandex.net/v1` | Базовый URL OpenAI-совместимого API Yandex Cloud |
| `LLM_TIMEOUT` | `120` | Таймаут ожидания ответа модели, секунд |
| `LLM_TEMPERATURE` | `0.3` | Температура генерации |
| `LLM_MAX_TOKENS` | `800` | Максимальная длина ответа в токенах |
| `LLM_HISTORY_MESSAGES` | `8` | Сколько последних сообщений диалога из БД передавать модели (4 пары «вопрос — ответ») |
| `MAX_MESSAGE_LENGTH` | `4000` | Максимальная длина сообщения пользователя, символов |
| `DATABASE_URL` | `sqlite:///site.db` | Строка подключения SQLAlchemy; относительный путь SQLite — в папке `instance/` |
| `HOST` | `127.0.0.1` | Адрес, на котором слушает Flask |
| `PORT` | `5000` | Порт приложения |
| `FLASK_DEBUG` | `1` | Режим отладки и автоперезагрузки; `0` — выключить |

Пример для PowerShell:

```powershell
$env:YA_MODEL = "yandexgpt-lite"
$env:PORT = "5000"
$env:FLASK_DEBUG = "0"
python app.py
```

## API сервера

| Метод | Путь | Описание |
| :-- | :-- | :-- |
| `GET` | `/` | Страница чата с историей из базы данных |
| `POST` | `/chat` | Принять `{"message": "..."}`, получить ответ YandexGPT, сохранить пару в БД |
| `GET` | `/api/history` | Вся история чата в JSON |
| `DELETE` | `/api/history` | Очистить историю чата |
| `GET` | `/api/health` | Состояние сервера и наличие настроек YandexGPT (`ok`, `model`, `api_base`, `error`) |

Пример запроса:

```bash
curl -s -X POST http://127.0.0.1:5000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Чем заменить сливки и пармезан в карбонаре?"}'
```

Пример реального ответа:

```json
{
  "reply": "Сливки в соусах и карбонаре можно заменить молоком с растопленным сливочным маслом или сметаной. Пармезан можно заменить любым твёрдым сыром.",
  "entry": {
    "id": 1,
    "user_message": "Чем заменить сливки и пармезан в карбонаре?",
    "llm_reply": "Сливки в соусах и карбонаре можно заменить молоком с растопленным сливочным маслом или сметаной. Пармезан можно заменить любым твёрдым сыром.",
    "timestamp": "2026-12-26 19:36:58",
    "time": "19:36"
  }
}
```

Коды ошибок `POST /chat`:

- `400` — тело запроса не JSON, нет поля `message`, пустое сообщение или `message` не строка;
- `413` — сообщение длиннее `MAX_MESSAGE_LENGTH` или запрос больше 64 КБ;
- `502` — YandexGPT вернул ошибку (401, 403, 404, 429, 5xx), сервис недоступен по сети или вернул пустой/некорректный ответ (запись в историю не сохраняется);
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

Реальное содержимое базы после демонстрационного диалога:

| id | user_message | llm_reply | timestamp |
| :-- | :-- | :-- | :-- |
| 1 | Чем заменить сливки и пармезан в карбонаре? | Сливки в соусах и карбонаре можно заменить молоком с растопленным сливочным маслом или сметаной. Пармезан можно заменить любым твёрдым сыром. | 2026-12-26 19:36:58 |

После перезагрузки страницы и перезапуска Flask-сервера запись осталась в базе и отобразилась на странице.

## Проверка

### Автотесты

```bash
python -m unittest discover -s tests -v
```

19 тестов (`tests/test_app.py`) проверяют без обращения к реальной сети:

- отображение главной страницы и пустого состояния;
- сохранение сообщения и ответа в БД и отображение истории;
- передачу последних сообщений диалога из БД в модель;
- очистку случайной Markdown-разметки (`**`, `#`, `` ` ``, `*`-списки) в ответе модели;
- валидацию запросов (`400`, `413`);
- ошибку LLM (`502`) без сохранения в историю;
- экранирование HTML в сообщениях пользователя и ответах модели;
- очистку истории;
- JSON-ответ `404` для неизвестного API-маршрута;
- `/api/health` в онлайн- и офлайн-режиме;
- загрузку системного промпта, сборку сообщений и обрезку истории;
- payload запроса к YandexGPT (URL, заголовок `Authorization`, модель, температура, лимит токенов, сообщения);
- ошибки конфигурации (`YA_API_KEY`, `YA_FOLDER_ID`), HTTP 400/401/403/404/429/500, недоступность сети и таймаут, пустой и некорректный ответ.

### Ручная проверка с реальной моделью

1. Заполнен `lab6/.env` настоящими `YA_API_KEY` и `YA_FOLDER_ID`, запущен `python app.py` (`FLASK_DEBUG=0`, порт 5000).
2. На странице задан вопрос «Чем заменить сливки и пармезан в карбонаре?» — получен ответ YandexGPT, в счётчике «сообщений: 2», в `chat_history` одна запись (см. скриншот `chef-chat.png` и таблицу выше).
3. Перезагрузка страницы — сообщение и ответ на месте.
4. Перезапуск Flask-сервера — история по-прежнему в базе и на странице.
5. Запуск с неверным `YA_API_KEY` (отдельная временная БД `error_demo.db`, чтобы не менять историю) — индикатор «Ошибка YandexGPT», в чате понятное сообщение 401, в `chat_history` осталось 0 записей (`chef-error.png`).
6. Очистка истории (`DELETE /api/history`, в интерфейсе — кнопка «Очистить историю») — записи удаляются из БД, возвращается приветственный экран; покрыто автотестами.

## Безопасность

- API-ключ Yandex Cloud и идентификатор каталога хранятся только в `.env`, который исключён из git через `.gitignore`; в репозитории есть только `.env.example` с placeholder.
- `GET /api/health` не возвращает API-ключ и не показывает его в интерфейсе.
- Текст сообщений пользователя и ответов модели выводится через `textContent` и экранируется Jinja2 — HTML-инъекции невозможны.
- Запросы к YandexGPT идут по HTTPS на `llm.api.cloud.yandex.net`; при необходимости можно задать собственный `YANDEX_API_BASE`.
