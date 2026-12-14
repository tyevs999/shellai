/**
 * chat.js — AI chat panel logic and WebSocket to /ws/chat
 */

(function () {
  // Wait for terminal.js to set sessionId
  const sessionId = () => window.shellaiSessionId;

  const messagesEl  = document.getElementById('chat-messages');
  const inputEl     = document.getElementById('chat-input');
  const sendBtn     = document.getElementById('send-btn');
  const sessionSel  = document.getElementById('session-select');
  const newSessBtn  = document.getElementById('new-session-btn');
  const provLabel   = document.getElementById('provider-label');

  let chatWs = null;
  let currentBubble = null;  // the <div> being streamed into
  let busy = false;

  // ── Auth token ────────────────────────────────────────────────────────────
  function getToken() {
    const match = document.cookie.match(/(?:^|;\s*)shellai_token=([^;]+)/);
    return match ? match[1] : '';
  }

  function wsUrl(path) {
    const token = getToken();
    return `ws://${location.host}${path}${token ? '?token=' + encodeURIComponent(token) : ''}`;
  }

  // ── WebSocket ─────────────────────────────────────────────────────────────
  function connectChat() {
    const sid = sessionId();
    if (!sid) { setTimeout(connectChat, 100); return; }

    chatWs = new WebSocket(wsUrl(`/ws/chat/${sid}`));

    chatWs.onopen = () => {
      console.log('Chat WS connected');
    };

    chatWs.onmessage = (ev) => {
      let event;
      try { event = JSON.parse(ev.data); } catch { return; }

      if (event.type === 'text') {
        ensureAssistantBubble();
        appendChunk(currentBubble, event.chunk);

      } else if (event.type === 'run_command') {
        ensureAssistantBubble();
        appendRunBadge(currentBubble, event.command);
        // The server writes the command to the pty directly.
        // We must NOT also send it via the terminal WS — that would run it twice.

      } else if (event.type === 'done') {
        currentBubble = null;
        removeTypingIndicator();
        setBusy(false);

      } else if (event.type === 'error') {
        removeTypingIndicator();
        appendSystemMsg('⚠ ' + (event.message || 'Unknown error'), 'error');
        setBusy(false);
      }

      scrollToBottom();
    };

    chatWs.onclose = () => {
      console.log('Chat WS closed, reconnecting…');
      setTimeout(connectChat, 2000);
    };

    chatWs.onerror = () => chatWs.close();
  }

  // ── Send ──────────────────────────────────────────────────────────────────
  function sendMessage() {
    const text = inputEl.value.trim();
    if (!text || busy) return;
    if (!chatWs || chatWs.readyState !== WebSocket.OPEN) {
      appendSystemMsg('Not connected — try again shortly.', 'error');
      return;
    }

    appendUserBubble(text);
    inputEl.value = '';
    inputEl.style.height = 'auto';

    setBusy(true);
    addTypingIndicator();

    chatWs.send(JSON.stringify({ message: text }));
  }

  // ── UI helpers ────────────────────────────────────────────────────────────
  function appendUserBubble(text) {
    const wrap = document.createElement('div');
    wrap.className = 'msg user';
    wrap.innerHTML = `
      <div class="msg-label">you</div>
      <div class="msg-bubble">${escapeHtml(text)}</div>
    `;
    messagesEl.appendChild(wrap);
    scrollToBottom();
  }

  function ensureAssistantBubble() {
    if (currentBubble) return;
    removeTypingIndicator();
    const wrap = document.createElement('div');
    wrap.className = 'msg assistant';
    const label = document.createElement('div');
    label.className = 'msg-label';
    label.textContent = 'ai';
    const bubble = document.createElement('div');
    bubble.className = 'msg-bubble';
    wrap.appendChild(label);
    wrap.appendChild(bubble);
    messagesEl.appendChild(wrap);
    currentBubble = bubble;
  }

  function appendChunk(bubble, chunk) {
    // Append text, preserving whitespace
    bubble.textContent += chunk;
  }

  function appendRunBadge(bubble, command) {
    // Insert badge as a child of the message wrapper (sibling to bubble)
    const wrap = bubble.closest('.msg');
    const badge = document.createElement('div');
    badge.className = 'run-badge';
    badge.innerHTML = `
      <span class="run-icon">▶</span>
      running: <code>${escapeHtml(command)}</code>
    `;
    wrap.appendChild(badge);
  }

  function appendSystemMsg(text, type = 'info') {
    const el = document.createElement('div');
    el.style.cssText = `
      text-align: center;
      font-size: 11px;
      color: ${type === 'error' ? 'var(--red)' : 'var(--text-dim)'};
      padding: 4px;
    `;
    el.textContent = text;
    messagesEl.appendChild(el);
    scrollToBottom();
  }

  let typingEl = null;
  function addTypingIndicator() {
    if (typingEl) return;
    typingEl = document.createElement('div');
    typingEl.className = 'msg assistant';
    typingEl.innerHTML = `
      <div class="msg-label">ai</div>
      <div class="msg-bubble">
        <div class="typing-indicator">
          <span></span><span></span><span></span>
        </div>
      </div>
    `;
    messagesEl.appendChild(typingEl);
    scrollToBottom();
  }

  function removeTypingIndicator() {
    if (typingEl) {
      typingEl.remove();
      typingEl = null;
    }
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function setBusy(state) {
    busy = state;
    sendBtn.disabled = state;
    inputEl.disabled = state;
  }

  function escapeHtml(str) {
    return str
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  // ── Auto-resize textarea ──────────────────────────────────────────────────
  inputEl.addEventListener('input', () => {
    inputEl.style.height = 'auto';
    inputEl.style.height = Math.min(inputEl.scrollHeight, 120) + 'px';
  });

  // ── Keyboard shortcut ─────────────────────────────────────────────────────
  inputEl.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && e.ctrlKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  sendBtn.addEventListener('click', sendMessage);

  // ── Sessions dropdown ─────────────────────────────────────────────────────
  async function loadSessionList() {
    try {
      const res = await fetch('/sessions');
      const data = await res.json();
      // Keep the "— new —" option, then add named sessions
      sessionSel.innerHTML = '<option value="">— new —</option>';
      for (const name of data.sessions) {
        const opt = document.createElement('option');
        opt.value = name;
        opt.textContent = name;
        sessionSel.appendChild(opt);
      }
    } catch (e) {
      console.warn('Could not load sessions:', e);
    }
  }

  sessionSel.addEventListener('change', async () => {
    const name = sessionSel.value;
    if (!name) return;
    try {
      const res = await fetch(`/sessions/${encodeURIComponent(name)}/load`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId() }),
      });
      if (res.ok) {
        const data = await res.json();
        appendSystemMsg(`Loaded session "${name}" (${data.messages} messages)`);
      } else {
        appendSystemMsg(`Could not load session "${name}"`, 'error');
      }
    } catch (e) {
      appendSystemMsg('Session load failed', 'error');
    }
  });

  newSessBtn.addEventListener('click', () => {
    const name = prompt('Session name (letters, digits, hyphens):');
    if (!name) return;
    // Switch to new session by updating the select
    const opt = document.createElement('option');
    opt.value = name;
    opt.textContent = name;
    sessionSel.appendChild(opt);
    sessionSel.value = name;
    sessionSel.dispatchEvent(new Event('change'));
  });

  // ── Init ──────────────────────────────────────────────────────────────────
  loadSessionList();
  connectChat();
})();
