// Viddor Terminal Output Streamer

let terminalWs = null;
let autoScroll = true;
let terminalFilter = 'all';
const maxTerminalLines = 500;

function updateTerminalWsIndicator(state) {
  const dot = document.getElementById("terminal-ws-dot");
  const status = document.getElementById("terminal-ws-status");
  if (dot) {
    if (state === 'connected') {
      dot.className = "w-2.5 h-2.5 rounded-full bg-emerald-500 inline-block";
    } else if (state === 'reconnecting') {
      dot.className = "w-2.5 h-2.5 rounded-full bg-rose-500 inline-block";
    } else {
      dot.className = "w-2.5 h-2.5 rounded-full bg-amber-400 animate-pulse inline-block";
    }
  }
  if (status) {
    status.textContent = state === 'connected' ? 'Live' : state === 'reconnecting' ? 'Reconnecting' : 'Connecting';
  }
}

function initTerminalWebSocket() {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${protocol}//${window.location.host}/ws/terminal`;

  updateTerminalWsIndicator('connecting');
  terminalWs = new WebSocket(wsUrl);

  terminalWs.onopen = () => {
    updateTerminalWsIndicator('connected');
    appendTerminalLine("[Viddor Terminal] Live WebSocket connected. Ready.");
  };

  terminalWs.onmessage = (event) => {
    appendTerminalLine(event.data);
  };

  terminalWs.onclose = () => {
    updateTerminalWsIndicator('reconnecting');
    appendTerminalLine("[Viddor Terminal] Disconnected. Reconnecting in 3s...");
    setTimeout(initTerminalWebSocket, 3000);
  };

  terminalWs.onerror = () => {
    terminalWs.close();
  };
}

function classifyTerminalLine(text) {
  const low = text.toLowerCase();
  if (text.includes("ERROR") || text.includes("Exception") || low.includes("failed") || text.includes("429") || text.includes("WARNING:")) {
    return 'error';
  }
  if (text.includes("[download]") || text.includes("[Merger]") || text.includes("[aria2]") || text.includes("%")) {
    return 'progress';
  }
  return 'info';
}

function shouldShowTerminalLine(level) {
  if (terminalFilter === 'all') return true;
  return level === terminalFilter;
}

function appendTerminalLine(text) {
  const body = document.getElementById("terminal-body");
  if (!body) return;

  const cursor = body.querySelector(".term-cursor");
  const lineEl = document.createElement("div");
  const level = classifyTerminalLine(text);
  lineEl.className = "term-line";
  lineEl.dataset.level = level;

  // Color code log patterns
  if (text.includes("ERROR") || text.includes("Exception") || text.includes("failed") || text.includes("429")) {
    lineEl.classList.add("text-rose-400");
  } else if (text.includes("WARNING:")) {
    lineEl.classList.add("text-amber-300");
  } else if (text.includes("successfully") || text.includes("Done") || text.includes("100%")) {
    lineEl.classList.add("text-emerald-300", "font-semibold");
  } else if (text.includes("[download]") || text.includes("[Merger]")) {
    lineEl.classList.add("text-cyan-300");
  } else if (text.includes("[Queue]") || text.includes("[System]")) {
    lineEl.classList.add("text-amber-300");
  }

  if (!shouldShowTerminalLine(level)) {
    lineEl.classList.add("hidden");
  }

  lineEl.textContent = text;

  if (cursor) {
    body.insertBefore(lineEl, cursor);
  } else {
    body.appendChild(lineEl);
  }

  // Prune excessive lines to keep browser fast
  const lines = body.querySelectorAll(".term-line");
  if (lines.length > maxTerminalLines) {
    lines[0].remove();
  }

  if (autoScroll) {
    body.scrollTop = body.scrollHeight;
  }
}

function setTerminalFilter(filter) {
  terminalFilter = filter || 'all';
  document.querySelectorAll('.term-filter-btn').forEach(btn => {
    btn.classList.remove('bg-emerald-600/20', 'text-emerald-400', 'font-semibold');
    btn.classList.add('text-slate-400');
  });
  const activeBtn = document.getElementById(`term-filter-${terminalFilter}`);
  if (activeBtn) {
    activeBtn.classList.add('bg-emerald-600/20', 'text-emerald-400', 'font-semibold');
    activeBtn.classList.remove('text-slate-400');
  }

  const body = document.getElementById("terminal-body");
  if (!body) return;
  body.querySelectorAll(".term-line").forEach(el => {
    if (shouldShowTerminalLine(el.dataset.level || 'info')) {
      el.classList.remove('hidden');
    } else {
      el.classList.add('hidden');
    }
  });
  if (autoScroll) {
    body.scrollTop = body.scrollHeight;
  }
}

function toggleTerminalHeight() {
  const body = document.getElementById("terminal-body");
  const btn = document.getElementById("btn-terminal-height");
  if (!body) return;
  const expanded = body.classList.toggle("terminal-expanded");
  if (btn) {
    btn.innerHTML = `<i data-lucide="${expanded ? 'minimize-2' : 'maximize-2'}" aria-hidden="true" class="w-3.5 h-3.5"></i>`;
    if (window.lucide) lucide.createIcons({ root: btn });
  }
}

function toggleTerminalAutoScroll() {
  autoScroll = !autoScroll;
  const btn = document.getElementById("btn-autoscroll");
  if (btn) {
    btn.classList.toggle("text-emerald-400", autoScroll);
    btn.classList.toggle("hover:text-emerald-300", autoScroll);
    btn.classList.toggle("text-slate-400", !autoScroll);
    btn.classList.toggle("hover:text-slate-200", !autoScroll);
    btn.innerHTML = `<i data-lucide="arrow-down-circle" aria-hidden="true" class="w-3.5 h-3.5"></i><span>Auto-Scroll: ${autoScroll ? "ON" : "OFF"}</span>`;
    if (window.lucide) lucide.createIcons({ root: btn });
  }
}

async function clearTerminalLogs() {
  const body = document.getElementById("terminal-body");
  if (!body) return;
  const cursor = body.querySelector(".term-cursor");
  body.innerHTML = '';
  if (cursor) body.appendChild(cursor);
  try {
    await fetch('/api/terminal/clear', { method: 'POST' });
  } catch (e) {}
  appendTerminalLine("[Viddor Terminal] Terminal cleared.");
}

async function copyTerminalLogs() {
  const body = document.getElementById("terminal-body");
  if (!body) return;
  const text = Array.from(body.querySelectorAll(".term-line"))
    .filter(el => !el.classList.contains("hidden"))
    .map(el => el.textContent)
    .join("\n");
  if (!text) {
    if (typeof showToast === "function") showToast("No terminal logs to copy", "info");
    return;
  }
  if (typeof copyToClipboard === "function") {
    const ok = await copyToClipboard(text, "Terminal logs copied to clipboard");
    if (ok) appendTerminalLine("[Viddor Terminal] Copied logs to clipboard.");
  }
}
