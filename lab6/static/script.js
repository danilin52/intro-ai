(function () {
    'use strict';

    var form = document.getElementById('chat-form');
    var input = document.getElementById('user-input');
    var sendBtn = document.getElementById('send-btn');
    var messagesEl = document.getElementById('chat-messages');
    var emptyState = document.getElementById('empty-state');
    var clearBtn = document.getElementById('clear-btn');
    var historyCount = document.getElementById('history-count');
    var statusEl = document.getElementById('llm-status');
    var statusText = document.getElementById('status-text');
    var LOGO_URL = form.dataset.logo || '/static/logo.png';

    var sending = false;

    function formatTime(date) {
        return date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
    }

    function scrollToBottom() {
        messagesEl.scrollTop = messagesEl.scrollHeight;
    }

    function updateToolbar() {
        var pairs = messagesEl.querySelectorAll('.message-row.user').length;
        if (pairs === 0) {
            historyCount.textContent = 'нет сообщений';
            clearBtn.disabled = true;
            emptyState.hidden = false;
        } else {
            historyCount.textContent = 'сообщений: ' + pairs * 2;
            clearBtn.disabled = false;
            emptyState.hidden = true;
        }
    }

    function createMessageRow(role, text, time) {
        var row = document.createElement('div');
        row.className = 'message-row ' + role;

        if (role === 'assistant') {
            var avatar = document.createElement('div');
            avatar.className = 'avatar';
            avatar.setAttribute('aria-hidden', 'true');
            var img = document.createElement('img');
            img.src = LOGO_URL;
            img.alt = '';
            avatar.appendChild(img);
            row.appendChild(avatar);
        }

        var message = document.createElement('div');
        message.className = 'message ' + role + '-message';

        var meta = document.createElement('div');
        meta.className = 'message-meta';
        var author = document.createElement('span');
        author.className = 'author';
        author.textContent = role === 'user' ? 'Вы' : 'Шеф';
        var timeEl = document.createElement('span');
        timeEl.className = 'time';
        timeEl.textContent = time;
        meta.appendChild(author);
        meta.appendChild(timeEl);

        var bubble = document.createElement('div');
        bubble.className = 'message-bubble';
        // textContent, а не innerHTML: текст пользователя и модели экранируется автоматически
        bubble.textContent = text;

        message.appendChild(meta);
        message.appendChild(bubble);
        row.appendChild(message);
        return row;
    }

    function createTypingRow() {
        var row = createMessageRow('assistant', '', formatTime(new Date()));
        row.classList.add('typing-row');
        row.querySelector('.author').textContent = 'Шеф печатает…';
        var bubble = row.querySelector('.message-bubble');
        bubble.classList.add('typing-bubble');
        for (var i = 0; i < 3; i += 1) {
            bubble.appendChild(document.createElement('span'));
        }
        return row;
    }

    function createErrorRow(text) {
        var row = createMessageRow('assistant', text, formatTime(new Date()));
        row.classList.add('error');
        return row;
    }

    function autoResize() {
        input.style.height = 'auto';
        var fullHeight = input.scrollHeight;
        input.style.height = Math.min(fullHeight, 160) + 'px';
        input.style.overflowY = fullHeight > 160 ? 'auto' : 'hidden';
    }

    function markOnline() {
        statusEl.classList.remove('offline');
        statusEl.classList.add('online');
        statusText.textContent = 'YandexGPT готов';
    }

    function markOffline() {
        statusEl.classList.remove('online');
        statusEl.classList.add('offline');
        statusText.textContent = 'YandexGPT не настроен';
    }

    function markError() {
        statusEl.classList.remove('online');
        statusEl.classList.add('offline');
        statusText.textContent = 'Ошибка YandexGPT';
    }

    function refreshHealth() {
        fetch('/api/health')
            .then(function (response) { return response.json(); })
            .then(function (data) {
                if (data && data.ok) {
                    markOnline();
                } else {
                    markOffline();
                }
            })
            .catch(markOffline);
    }

    function sendMessage(text) {
        if (sending) {
            return;
        }
        var message = (text || '').trim();
        if (!message) {
            input.focus();
            return;
        }

        sending = true;
        sendBtn.disabled = true;
        input.value = '';
        autoResize();
        emptyState.hidden = true;

        messagesEl.appendChild(createMessageRow('user', message, formatTime(new Date())));
        scrollToBottom();
        updateToolbar();

        var typingRow = createTypingRow();
        messagesEl.appendChild(typingRow);
        scrollToBottom();

        fetch('/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ message: message }),
        })
            .then(function (response) {
                return response
                    .json()
                    .catch(function () { return null; })
                    .then(function (data) { return { response: response, data: data }; });
            })
            .then(function (result) {
                var response = result.response;
                var data = result.data;
                if (typingRow.parentNode) {
                    typingRow.parentNode.removeChild(typingRow);
                }
                if (!response.ok) {
                    var errorText = data && data.error
                        ? data.error
                        : 'Сервер вернул ошибку ' + response.status + '.';
                    messagesEl.appendChild(createErrorRow(errorText));
                    if (response.status === 502) {
                        markError();
                    }
                } else if (data && typeof data.reply === 'string') {
                    var time = data.entry && data.entry.time
                        ? data.entry.time
                        : formatTime(new Date());
                    messagesEl.appendChild(createMessageRow('assistant', data.reply, time));
                    markOnline();
                } else {
                    messagesEl.appendChild(createErrorRow('Сервер вернул неожиданный ответ. Попробуйте ещё раз.'));
                }
            })
            .catch(function () {
                if (typingRow.parentNode) {
                    typingRow.parentNode.removeChild(typingRow);
                }
                messagesEl.appendChild(createErrorRow(
                    'Не удалось связаться с сервером. Проверьте, что приложение запущено, и повторите попытку.'
                ));
            })
            .then(function () {
                sending = false;
                sendBtn.disabled = false;
                updateToolbar();
                scrollToBottom();
                input.focus();
            });
    }

    form.addEventListener('submit', function (event) {
        event.preventDefault();
        sendMessage(input.value);
    });

    input.addEventListener('input', autoResize);

    input.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            if (!sending) {
                form.requestSubmit();
            }
        }
    });

    var suggestions = document.querySelectorAll('.suggestion');
    Array.prototype.forEach.call(suggestions, function (button) {
        button.addEventListener('click', function () {
            if (sending) {
                return;
            }
            input.value = (button.dataset.prompt || button.textContent || '').trim();
            autoResize();
            form.requestSubmit();
        });
    });

    clearBtn.addEventListener('click', function () {
        if (sending) {
            return;
        }
        if (!window.confirm('Удалить всю историю чата из базы данных?')) {
            return;
        }
        clearBtn.disabled = true;
        fetch('/api/history', { method: 'DELETE' })
            .then(function (response) {
                if (!response.ok) {
                    throw new Error('HTTP ' + response.status);
                }
                var rows = messagesEl.querySelectorAll('.message-row');
                Array.prototype.forEach.call(rows, function (row) {
                    row.parentNode.removeChild(row);
                });
                updateToolbar();
                input.focus();
            })
            .catch(function () {
                clearBtn.disabled = false;
                window.alert('Не удалось очистить историю. Попробуйте ещё раз.');
            });
    });

    autoResize();
    scrollToBottom();
    updateToolbar();

    window.addEventListener('online', refreshHealth);
    window.addEventListener('offline', markOffline);
})();
