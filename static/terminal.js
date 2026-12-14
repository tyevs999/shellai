/**
 * terminal.js — xterm.js initialisation and WebSocket relay to /ws/terminal
 */

(function () {
  // Stable session ID for this browser tab
  let sessionId = sessionStorage.getItem('shellai_session_id');
  if (!sessionId) {
    sessionId = crypto.randomUUID();
    sessionStorage.setItem('shellai_session_id', sessionId);
  }
  window.shellaiSessionId = sessionId;

  // ── Auth token (set as cookie by the server on GET /) ───────────────────
  function getToken() {
    const match = document.cookie.match(/(?:^|;\s*)shellai_token=([^;]+)/);
    return match ? match[1] : '';
  }

  function wsUrl(path) {
    const token = getToken();
    return `ws://${location.host}${path}${token ? '?token=' + encodeURIComponent(token) : ''}`;
  }

  // ── xterm init ──────────────────────────────────────────────────────────
  const term = new Terminal({
    cursorBlink: true,
    fontSize: 13,
    fontFamily: "'JetBrains Mono', 'Fira Code', 'Cascadia Code', monospace",
    theme: {
      background: '#000000',
      foreground: '#c0caf5',
      cursor:     '#c0caf5',
      black:      '#1a1b26',
      red:        '#f7768e',
      green:      '#9ece6a',
      yellow:     '#e0af68',
      blue:       '#7aa2f7',
      magenta:    '#bb9af7',
      cyan:       '#7dcfff',
      white:      '#a9b1d6',
      brightBlack:   '#565f89',
      brightRed:     '#f7768e',
      brightGreen:   '#9ece6a',
      brightYellow:  '#e0af68',
      brightBlue:    '#7aa2f7',
      brightMagenta: '#bb9af7',
      brightCyan:    '#7dcfff',
      brightWhite:   '#c0caf5',
    },
    scrollback: 5000,
    allowProposedApi: true,
  });

  const fitAddon = new FitAddon.FitAddon();
  term.loadAddon(fitAddon);

  const container = document.getElementById('terminal-container');
  term.open(container);
  fitAddon.fit();

  window.term = term; // expose for chat.js to run commands

  // ── WebSocket ────────────────────────────────────────────────────────────
  let ws = null;
  let reconnectTimer = null;
  const dot = document.getElementById('term-dot');
  const label = document.getElementById('status-label');

  function setStatus(state) {
    dot.className = 'status-dot' + (state === 'connected' ? ' connected' : '');
    label.textContent = state;
  }

  function connect() {
    setStatus('connecting…');
    ws = new WebSocket(wsUrl(`/ws/terminal/${sessionId}`));
    window.termWs = ws;

    ws.onopen = () => {
      setStatus('connected');
      sendResize();
    };

    ws.onmessage = (ev) => {
      term.write(ev.data);
    };

    ws.onclose = () => {
      setStatus('disconnected — reconnecting…');
      reconnectTimer = setTimeout(connect, 2000);
    };

    ws.onerror = () => {
      ws.close();
    };
  }

  // ── Keystroke relay ──────────────────────────────────────────────────────
  term.onData((data) => {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(data);
    }
  });

  // ── Resize handling ──────────────────────────────────────────────────────
  function sendResize() {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }));
    }
  }

  const resizeObserver = new ResizeObserver(() => {
    fitAddon.fit();
    sendResize();
  });
  resizeObserver.observe(container);

  window.addEventListener('resize', () => {
    fitAddon.fit();
    sendResize();
  });

  // ── Resizable divider ────────────────────────────────────────────────────
  const divider = document.getElementById('divider');
  const termPane = document.getElementById('terminal-pane');
  const chatPane = document.getElementById('chat-pane');
  let dragging = false;
  let startX = 0;
  let startTermW = 0;

  divider.addEventListener('mousedown', (e) => {
    dragging = true;
    startX = e.clientX;
    startTermW = termPane.getBoundingClientRect().width;
    divider.classList.add('dragging');
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
  });

  document.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const delta = e.clientX - startX;
    const newW = Math.max(200, startTermW + delta);
    termPane.style.flex = `0 0 ${newW}px`;
    fitAddon.fit();
    sendResize();
  });

  document.addEventListener('mouseup', () => {
    if (!dragging) return;
    dragging = false;
    divider.classList.remove('dragging');
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
    fitAddon.fit();
    sendResize();
  });

  // ── Kick off ─────────────────────────────────────────────────────────────
  connect();
})();
