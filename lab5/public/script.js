/**
 * Лабораторная работа № 5. Основы интеграции LLM.
 *
 * Фронтенд простого веб-приложения «Интеллектуальный помощник».
 * Браузер не обращается к Ollama напрямую: запросы идут на наш Node.js-сервер
 * (/api/chat, /api/models), который проксирует их к локальному API Ollama.
 * Это избавляет от проблем с CORS и позволяет в будущем добавить авторизацию
 * или заменить Ollama на другой LLM-провайдер без изменения фронтенда.
 */
(function () {
  'use strict';

  const DEFAULT_MODEL = 'gemma3:1b';
  const DEFAULT_SYSTEM_PROMPT =
    'Ты — дружелюбный и компетентный ИИ-помощник. Отвечай на русском языке, ' +
    'понятно и по делу. Если не знаешь ответа, честно скажи об этом.';
  const STORAGE_KEYS = {
    messages: 'lab5.messages',
    settings: 'lab5.settings',
  };
  const MAX_STORED_MESSAGES = 50;

  const elements = {
    status: document.getElementById('status'),
    statusText: document.getElementById('status-text'),
    modelSelect: document.getElementById('model-select'),
    refreshModels: document.getElementById('refresh-models'),
    temperature: document.getElementById('temperature'),
    temperatureValue: document.getElementById('temperature-value'),
    maxTokens: document.getElementById('max-tokens'),
    maxTokensValue: document.getElementById('max-tokens-value'),
    systemPrompt: document.getElementById('system-prompt'),
    clearChat: document.getElementById('clear-chat'),
    chat: document.getElementById('chat'),
    form: document.getElementById('chat-form'),
    input: document.getElementById('message-input'),
    sendBtn: document.getElementById('send-btn'),
    stopBtn: document.getElementById('stop-btn'),
  };

  let messages = [];
  let settings = {
    model: DEFAULT_MODEL,
    temperature: 0.7,
    maxTokens: 512,
    systemPrompt: DEFAULT_SYSTEM_PROMPT,
  };
  let isGenerating = false;
  let abortController = null;
  let activeGenerationId = 0;

  /** Безопасно читает JSON из localStorage. */
  function readStorage(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (error) {
      console.warn('Не удалось прочитать localStorage:', error);
      return fallback;
    }
  }

  /** Сохраняет данные в localStorage, игнорируя ошибки приватного режима/переполнения. */
  function writeStorage(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch (error) {
      console.warn('Не удалось сохранить данные в localStorage:', error);
    }
  }

  function saveMessages() {
    const trimmed = messages.slice(-MAX_STORED_MESSAGES);
    writeStorage(STORAGE_KEYS.messages, trimmed);
  }

  function saveSettings() {
    writeStorage(STORAGE_KEYS.settings, settings);
  }

  /** Загружает сохранённые настройки и историю чата (продвинутый уровень задания). */
  function loadState() {
    const savedSettings = readStorage(STORAGE_KEYS.settings, null);
    if (savedSettings && typeof savedSettings === 'object') {
      settings = {
        model:
          typeof savedSettings.model === 'string' && savedSettings.model.trim()
            ? savedSettings.model.trim()
            : DEFAULT_MODEL,
        temperature: clampNumber(savedSettings.temperature, 0, 1, 0.7),
        maxTokens: Math.round(clampNumber(savedSettings.maxTokens, 32, 2048, 512)),
        systemPrompt:
          typeof savedSettings.systemPrompt === 'string'
            ? savedSettings.systemPrompt
            : DEFAULT_SYSTEM_PROMPT,
      };
    }

    const savedMessages = readStorage(STORAGE_KEYS.messages, []);
    if (Array.isArray(savedMessages)) {
      messages = savedMessages
        .filter(
          (message) =>
            message &&
            (message.role === 'user' || message.role === 'assistant') &&
            typeof message.content === 'string' &&
            message.content.trim()
        )
        .slice(-MAX_STORED_MESSAGES)
        .map((message) => ({ role: message.role, content: message.content }));
    }
  }

  function clampNumber(value, min, max, fallback) {
    const number = Number(value);
    if (!Number.isFinite(number)) return fallback;
    return Math.min(max, Math.max(min, number));
  }

  /** Применяет загруженные настройки к элементам интерфейса. */
  function applySettingsToUI() {
    elements.temperature.value = String(settings.temperature);
    elements.temperatureValue.textContent = settings.temperature.toFixed(1);
    elements.maxTokens.value = String(settings.maxTokens);
    elements.maxTokensValue.textContent = String(settings.maxTokens);
    elements.systemPrompt.value = settings.systemPrompt;
  }

  /** Меняет индикатор состояния соединения с Ollama. */
  function setStatus(kind, text) {
    elements.status.classList.remove('online', 'offline', 'checking');
    elements.status.classList.add(kind);
    elements.statusText.textContent = text;
  }

  /** Заполняет выпадающий список моделями, полученными от Ollama через backend. */
  function fillModelSelect(models, defaultModel) {
    const available = Array.from(
      new Set(
        [settings.model, defaultModel || DEFAULT_MODEL, ...(models || [])]
          .filter((name) => typeof name === 'string' && name.trim())
          .map((name) => name.trim())
      )
    );

    if (available.length === 0) {
      available.push(DEFAULT_MODEL);
    }

    elements.modelSelect.innerHTML = '';
    available.forEach((modelName) => {
      const option = document.createElement('option');
      option.value = modelName;
      option.textContent = modelName;
      elements.modelSelect.appendChild(option);
    });

    if (!available.includes(settings.model)) {
      settings.model = available[0];
      saveSettings();
    }
    elements.modelSelect.value = settings.model;
  }

  /**
   * Запрашивает у backend список локально загруженных моделей Ollama.
   * Если Ollama недоступна, показываем это в статусе и оставляем модель по умолчанию.
   */
  async function loadModels() {
    setStatus('checking', 'Проверка соединения…');
    elements.refreshModels.disabled = true;

    try {
      const response = await fetch('/api/models', { cache: 'no-store' });
      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        throw new Error(data.error || `Сервер вернул ошибку ${response.status}`);
      }

      const models = Array.isArray(data.models) ? data.models : [];
      fillModelSelect(models, data.defaultModel);
      setStatus(
        'online',
        models.length > 0
          ? `Ollama на связи · моделей: ${models.length}`
          : 'Ollama на связи · загрузите модель'
      );
    } catch (error) {
      fillModelSelect([], settings.model || DEFAULT_MODEL);
      setStatus('offline', 'Ollama недоступна');
      elements.status.title = `Не удалось подключиться к Ollama: ${error.message}`;
    } finally {
      elements.refreshModels.disabled = false;
    }
  }

  function scrollToBottom() {
    elements.chat.scrollTop = elements.chat.scrollHeight;
  }

  function createMessageElement(role, content) {
    const wrapper = document.createElement('article');
    wrapper.className = `message ${role}`;

    const meta = document.createElement('div');
    meta.className = 'message-meta';
    meta.textContent = role === 'user' ? 'Вы' : 'Ассистент';

    const bubble = document.createElement('div');
    bubble.className = 'message-bubble';
    // textContent, а не innerHTML: текст модели и пользователя не должен
    // интерпретироваться как HTML (защита от XSS).
    bubble.textContent = content;

    wrapper.append(meta, bubble);
    elements.chat.appendChild(wrapper);
    return bubble;
  }

  function renderMessages() {
    elements.chat.innerHTML = '';

    if (messages.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      const title = document.createElement('strong');
      title.textContent = 'Чем помочь?';
      const hint = document.createElement('p');
      hint.textContent =
        'Задайте любой вопрос — локальная модель через Ollama ответит прямо в браузере. ' +
        'Например: «Объясни простыми словами, как работает REST API» или ' +
        '«Придумай план изучения Python на неделю».';
      empty.append(title, hint);
      elements.chat.appendChild(empty);
      return;
    }

    messages.forEach((message) => createMessageElement(message.role, message.content));
    scrollToBottom();
  }

  function updateComposerState() {
    elements.sendBtn.disabled = isGenerating;
    elements.sendBtn.textContent = isGenerating ? 'Отправка…' : 'Отправить';
    elements.stopBtn.hidden = !isGenerating;
  }

  /**
   * Разбирает одну строку NDJSON-потока Ollama.
   * Ollama в режиме stream: true присылает по одному JSON-объекту на строку.
   */
  function parseStreamLine(line) {
    const trimmed = line.trim();
    if (!trimmed) return null;
    try {
      return JSON.parse(trimmed);
    } catch (error) {
      console.warn('Пропущена некорректная строка потока:', trimmed.slice(0, 200));
      return null;
    }
  }

  /** Останавливает текущую генерацию (AbortController прерывает fetch и чтение потока). */
  function stopGeneration() {
    if (abortController) {
      abortController.abort();
    }
  }

  async function sendMessage() {
    if (isGenerating) return;

    const text = elements.input.value.trim();
    if (!text) {
      elements.input.focus();
      return;
    }

    // 1. Добавляем сообщение пользователя в историю и сразу отображаем его.
    messages.push({ role: 'user', content: text });
    saveMessages();
    elements.input.value = '';
    renderMessages();

    // 2. Готовим сообщения для API: системный промпт + вся история диалога.
    const requestMessages = [
      {
        role: 'system',
        content: settings.systemPrompt.trim() || DEFAULT_SYSTEM_PROMPT,
      },
      ...messages.map((message) => ({
        role: message.role,
        content: message.content,
      })),
    ];

    isGenerating = true;
    abortController = new AbortController();
    activeGenerationId += 1;
    const generationId = activeGenerationId;
    updateComposerState();

    // 3. Создаём пустой пузырь ассистента, в который будем дописывать поток ответа.
    const bubble = createMessageElement('assistant', 'Ассистент печатает…');
    bubble.classList.add('typing');
    scrollToBottom();

    let answer = '';

    try {
      // 4. Отправляем запрос на наш backend (/api/chat), а он — в Ollama.
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: abortController.signal,
        body: JSON.stringify({
          model: settings.model,
          messages: requestMessages,
          temperature: settings.temperature,
          max_tokens: settings.maxTokens,
        }),
      });

      if (!response.ok) {
        let details = '';
        try {
          const errorData = await response.json();
          details = [errorData.error, errorData.details].filter(Boolean).join(' — ');
        } catch (parseError) {
          details = '';
        }
        throw new Error(details || `Сервер вернул ошибку ${response.status}`);
      }

      if (!response.body) {
        throw new Error('Браузер не поддерживает потоковое чтение ответа');
      }

      // 5. Читаем ответ как поток (NDJSON) и обновляем текст по мере генерации.
      const reader = response.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buffer = '';
      let firstContentChunk = true;

      const handleChunk = (chunk) => {
        if (!chunk) return false;
        if (chunk.error) {
          throw new Error(chunk.error);
        }
        const piece =
          chunk.message && typeof chunk.message.content === 'string'
            ? chunk.message.content
            : '';
        if (piece) {
          if (firstContentChunk) {
            bubble.textContent = '';
            bubble.classList.remove('typing');
            firstContentChunk = false;
          }
          answer += piece;
          bubble.textContent = answer;
          scrollToBottom();
        }
        return Boolean(chunk.done);
      };

      let streamDone = false;
      while (!streamDone) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (handleChunk(parseStreamLine(line))) {
            streamDone = true;
            break;
          }
        }
      }

      // Обрабатываем остаток буфера, если последняя строка пришла без \n.
      if (!streamDone) {
        buffer += decoder.decode();
        if (buffer.trim()) {
          handleChunk(parseStreamLine(buffer));
        }
      }

      if (!answer.trim()) {
        throw new Error('Модель не вернула текст ответа');
      }

      // 6. Сохраняем ответ ассистента в историю (она же сохраняется в localStorage).
      bubble.classList.remove('typing');
      if (generationId === activeGenerationId) {
        messages.push({ role: 'assistant', content: answer });
        saveMessages();
      }
      setStatus('online', 'Ollama на связи');
    } catch (error) {
      bubble.classList.remove('typing');
      // Если историю очистили во время генерации, не записываем устаревший ответ.
      const isCurrentGeneration = generationId === activeGenerationId;

      if (error.name === 'AbortError') {
        // Пользователь сам остановил генерацию: сохраняем то, что успело прийти.
        if (answer.trim()) {
          bubble.textContent = `${answer}\n\n[Генерация остановлена]`;
          if (isCurrentGeneration) {
            messages.push({ role: 'assistant', content: answer });
            saveMessages();
          }
        } else {
          bubble.textContent = 'Генерация остановлена.';
        }
      } else {
        // Базовая обработка ошибок: сеть, недоступная Ollama, неверный запрос.
        bubble.classList.add('error');
        bubble.textContent = `Не удалось получить ответ: ${error.message}`;
        setStatus('offline', 'Ollama недоступна');
        elements.status.title = error.message;
      }
    } finally {
      // Сбрасываем состояние только если это всё ещё актуальная генерация
      // (пользователь мог очистить историю и запустить новый запрос).
      if (generationId === activeGenerationId) {
        isGenerating = false;
        abortController = null;
        updateComposerState();
      }
      scrollToBottom();
      elements.input.focus();
    }
  }

  function bindEvents() {
    elements.form.addEventListener('submit', (event) => {
      event.preventDefault();
      sendMessage();
    });

    elements.input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        if (!isGenerating) {
          elements.form.requestSubmit();
        }
      }
    });

    elements.stopBtn.addEventListener('click', stopGeneration);

    elements.modelSelect.addEventListener('change', () => {
      settings.model = elements.modelSelect.value;
      saveSettings();
    });

    elements.temperature.addEventListener('input', () => {
      settings.temperature = clampNumber(elements.temperature.value, 0, 1, 0.7);
      elements.temperatureValue.textContent = settings.temperature.toFixed(1);
      saveSettings();
    });

    elements.maxTokens.addEventListener('input', () => {
      settings.maxTokens = Math.round(
        clampNumber(elements.maxTokens.value, 32, 2048, 512)
      );
      elements.maxTokensValue.textContent = String(settings.maxTokens);
      saveSettings();
    });

    elements.systemPrompt.addEventListener('input', () => {
      settings.systemPrompt = elements.systemPrompt.value;
      saveSettings();
    });

    elements.clearChat.addEventListener('click', () => {
      if (isGenerating) {
        activeGenerationId += 1;
        stopGeneration();
        isGenerating = false;
        abortController = null;
        updateComposerState();
      }
      messages = [];
      saveMessages();
      renderMessages();
      elements.input.focus();
    });

    elements.refreshModels.addEventListener('click', loadModels);
  }

  function init() {
    loadState();
    applySettingsToUI();
    fillModelSelect([], settings.model);
    renderMessages();
    updateComposerState();
    bindEvents();
    loadModels();
  }

  init();
})();
