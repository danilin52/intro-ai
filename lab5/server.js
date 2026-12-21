/**
 * Лабораторная работа № 5. Основы интеграции LLM.
 *
 * Простой backend на Node.js без внешних зависимостей.
 * Он решает три задачи:
 *   1. Раздаёт статические файлы фронтенда из папки public/.
 *   2. Проксирует запросы браузера к локальному API Ollama (http://localhost:11434).
 *   3. Отдаёт список доступных моделей и проверяет доступность Ollama.
 *
 * Схема запроса:
 *   браузер (public/script.js) -> POST /api/chat -> этот сервер -> POST {OLLAMA_URL}/api/chat
 *   Ответ Ollama (поток NDJSON) так же потоково возвращается в браузер.
 *
 * Запуск:
 *   node server.js
 * Переменные окружения (необязательно):
 *   PORT=3000
 *   OLLAMA_URL=http://localhost:11434
 *   OLLAMA_MODEL=gemma3:1b
 */

const http = require('http');
const https = require('https');
const fs = require('fs');
const path = require('path');

const PORT = Number(process.env.PORT) || 3000;
const OLLAMA_URL = (process.env.OLLAMA_URL || 'http://localhost:11434').replace(/\/+$/, '');
const DEFAULT_MODEL = process.env.OLLAMA_MODEL || 'gemma3:1b';
const PUBLIC_DIR = path.join(__dirname, 'public');
const MAX_BODY_BYTES = 1024 * 1024; // 1 МБ — защита от слишком больших запросов

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
};

/** Отправляет JSON-ответ с указанным статусом. */
function sendJson(res, statusCode, payload) {
  if (res.headersSent) {
    res.end();
    return;
  }
  const body = JSON.stringify(payload);
  res.writeHead(statusCode, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store',
  });
  res.end(body);
}

/** Читает и разбирает JSON-тело входящего запроса. */
function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;

    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        reject(Object.assign(new Error('Слишком большой запрос'), { statusCode: 413 }));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });

    req.on('end', () => {
      try {
        const raw = Buffer.concat(chunks).toString('utf8');
        resolve(raw ? JSON.parse(raw) : {});
      } catch (error) {
        reject(Object.assign(new Error('Некорректный JSON в теле запроса'), { statusCode: 400 }));
      }
    });

    req.on('error', reject);
  });
}

/**
 * Проверяет и нормализует запрос к Ollama.
 * Ollama принимает температуру и лимит токенов внутри объекта options:
 * temperature и num_predict (а не max_tokens, как в OpenAI API).
 */
function normalizeChatRequest(body) {
  if (!body || typeof body !== 'object') {
    throw Object.assign(new Error('Тело запроса должно быть JSON-объектом'), { statusCode: 400 });
  }

  const rawMessages = Array.isArray(body.messages) ? body.messages : [];
  const messages = rawMessages
    .filter((message) => message
      && ['system', 'user', 'assistant'].includes(message.role)
      && typeof message.content === 'string')
    .map((message) => ({
      role: message.role,
      content: message.content.slice(0, 8000),
    }));

  if (!messages.some((message) => message.role === 'user')) {
    throw Object.assign(new Error('В запросе нет сообщения пользователя'), { statusCode: 400 });
  }

  const temperature = Number(body.temperature);
  const maxTokens = Number(body.max_tokens);

  return {
    model: typeof body.model === 'string' && body.model.trim()
      ? body.model.trim().slice(0, 100)
      : DEFAULT_MODEL,
    messages,
    stream: true,
    options: {
      temperature: Number.isFinite(temperature)
        ? Math.min(2, Math.max(0, temperature))
        : 0.7,
      num_predict: Number.isFinite(maxTokens)
        ? Math.min(4096, Math.max(1, Math.round(maxTokens)))
        : 256,
    },
  };
}

/**
 * POST /api/chat
 * Принимает вопрос из браузера, отправляет его в Ollama и потоково возвращает ответ.
 */
async function proxyChat(req, res) {
  let body;
  try {
    body = await readJsonBody(req);
  } catch (error) {
    sendJson(res, error.statusCode || 400, { error: error.message });
    return;
  }

  let payload;
  try {
    payload = normalizeChatRequest(body);
  } catch (error) {
    sendJson(res, error.statusCode || 400, { error: error.message });
    return;
  }

  let target;
  try {
    target = new URL(`${OLLAMA_URL}/api/chat`);
  } catch (error) {
    sendJson(res, 500, { error: 'Некорректный адрес OLLAMA_URL', details: error.message });
    return;
  }

  const transport = target.protocol === 'https:' ? https : http;
  const requestBody = JSON.stringify(payload);

  // Запрос к API Ollama. Ответ приходит потоком NDJSON — передаём его браузеру как есть.
  const ollamaReq = transport.request(target, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Content-Length': Buffer.byteLength(requestBody),
    },
  }, (ollamaRes) => {
    if (ollamaRes.statusCode < 200 || ollamaRes.statusCode >= 300) {
      const chunks = [];
      ollamaRes.on('data', (chunk) => chunks.push(chunk));
      ollamaRes.on('end', () => {
        const details = Buffer.concat(chunks).toString('utf8').slice(0, 1000);
        sendJson(res, 502, {
          error: 'Ollama вернула ошибку. Проверьте, что модель загружена.',
          details,
        });
      });
      return;
    }

    res.writeHead(200, {
      'Content-Type': 'application/x-ndjson; charset=utf-8',
      'Cache-Control': 'no-cache, no-transform',
      'X-Accel-Buffering': 'no',
    });
    ollamaRes.pipe(res);
  });

  ollamaReq.on('error', (error) => {
    if (!res.headersSent) {
      sendJson(res, 502, {
        error: 'Не удалось подключиться к Ollama. Убедитесь, что Ollama запущена.',
        details: error.message,
      });
    } else {
      res.end();
    }
  });

  // Если пользователь закрыл вкладку или отменил запрос — прерываем обращение к Ollama.
  res.on('close', () => {
    if (!res.writableEnded) {
      ollamaReq.destroy();
    }
  });

  ollamaReq.write(requestBody);
  ollamaReq.end();
}

/** Запрашивает у Ollama список локально загруженных моделей. */
function fetchOllamaModels() {
  return new Promise((resolve, reject) => {
    let target;
    try {
      target = new URL(`${OLLAMA_URL}/api/tags`);
    } catch (error) {
      reject(error);
      return;
    }

    const transport = target.protocol === 'https:' ? https : http;
    const ollamaReq = transport.get(target, (ollamaRes) => {
      const chunks = [];
      ollamaRes.on('data', (chunk) => chunks.push(chunk));
      ollamaRes.on('end', () => {
        if (ollamaRes.statusCode < 200 || ollamaRes.statusCode >= 300) {
          reject(new Error(`Ollama ответила статусом ${ollamaRes.statusCode}`));
          return;
        }
        try {
          const data = JSON.parse(Buffer.concat(chunks).toString('utf8'));
          const models = Array.isArray(data.models)
            ? data.models.map((model) => model.name).filter(Boolean)
            : [];
          resolve(models);
        } catch (error) {
          reject(new Error('Некорректный JSON в ответе Ollama'));
        }
      });
    });

    ollamaReq.on('error', reject);
    ollamaReq.setTimeout(5000, () => {
      ollamaReq.destroy(new Error('Ollama не ответила за 5 секунд'));
    });
  });
}

/** GET /api/models — список моделей Ollama для выпадающего списка в интерфейсе. */
async function handleModels(req, res) {
  try {
    const models = await fetchOllamaModels();
    sendJson(res, 200, { models, defaultModel: DEFAULT_MODEL });
  } catch (error) {
    sendJson(res, 502, {
      error: 'Не удалось получить список моделей из Ollama. Убедитесь, что Ollama запущена.',
      details: error.message,
    });
  }
}

/** GET /api/health — проверка доступности Ollama. */
async function handleHealth(req, res) {
  try {
    const models = await fetchOllamaModels();
    sendJson(res, 200, {
      ok: true,
      ollamaUrl: OLLAMA_URL,
      defaultModel: DEFAULT_MODEL,
      models,
    });
  } catch (error) {
    sendJson(res, 502, {
      ok: false,
      error: 'Ollama недоступна',
      details: error.message,
    });
  }
}

/** Раздаёт статические файлы из public/. */
function serveStatic(req, res, pathname) {
  let relativePath;
  try {
    relativePath = decodeURIComponent(pathname);
  } catch (error) {
    sendJson(res, 400, { error: 'Некорректный путь' });
    return;
  }

  if (relativePath === '/') {
    relativePath = '/index.html';
  }

  // Убираем ведущие слеши и переходы вверх, чтобы нельзя было выйти за пределы public/.
  const safeRelative = path
    .normalize(relativePath)
    .replace(/^(\.\.[/\\])+/, '')
    .replace(/^[/\\]+/, '');
  const filePath = path.join(PUBLIC_DIR, safeRelative);

  if (!filePath.startsWith(PUBLIC_DIR + path.sep)) {
    sendJson(res, 403, { error: 'Доступ запрещён' });
    return;
  }

  fs.stat(filePath, (error, stats) => {
    if (error || !stats.isFile()) {
      sendJson(res, 404, { error: 'Файл не найден' });
      return;
    }

    const contentType = MIME_TYPES[path.extname(filePath).toLowerCase()] || 'application/octet-stream';
    res.writeHead(200, {
      'Content-Type': contentType,
      'Content-Length': stats.size,
      'Cache-Control': 'no-cache',
    });

    if (req.method === 'HEAD') {
      res.end();
      return;
    }

    fs.createReadStream(filePath).pipe(res);
  });
}

const server = http.createServer((req, res) => {
  let url;
  try {
    url = new URL(req.url, `http://${req.headers.host || 'localhost'}`);
  } catch (error) {
    sendJson(res, 400, { error: 'Некорректный URL' });
    return;
  }

  if (req.method === 'POST' && url.pathname === '/api/chat') {
    proxyChat(req, res);
    return;
  }

  if (req.method === 'GET' && url.pathname === '/api/models') {
    handleModels(req, res);
    return;
  }

  if (req.method === 'GET' && url.pathname === '/api/health') {
    handleHealth(req, res);
    return;
  }

  if (req.method === 'GET' || req.method === 'HEAD') {
    serveStatic(req, res, url.pathname);
    return;
  }

  sendJson(res, 405, { error: 'Метод не поддерживается' });
});

server.listen(PORT, () => {
  console.log(`Сервер запущен: http://localhost:${PORT}`);
  console.log(`Ollama: ${OLLAMA_URL}`);
  console.log(`Модель по умолчанию: ${DEFAULT_MODEL}`);
});
