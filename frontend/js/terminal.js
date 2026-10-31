// Viddor Terminal Output Streamer

let terminalWs = null;
let autoScroll = true;
const maxTerminalLines = 500;

function initTerminalWebSocket() {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${protocol}//${window.location.host}/ws/terminal`;

  terminalWs = new WebSocket(wsUrl);

  terminalWs.onopen = () => {
    appendTerminalLine("[Viddor Terminal] Live WebSocket connected. Ready.");
  };

  terminalWs.onmessage = (event) => {
    appendTerminalLine(event.data);
  };

  terminalWs.onclose = () => {
    appendTerminalLine("[Viddor Terminal] Disconnected. Reconnecting in 3s...");
    setTimeout(initTerminalWebSocket, 3000);
  };

  terminalWs.onerror = () => {
    terminalWs.close();
  };
}

function appendTerminalLine(text) {
  const body = document.getElementById("terminal-body");
  if (!body) return;

  const cursor = body.querySelector(".term-cursor");
  const lineEl = document.createElement("div");
  lineEl.className = "term-line";

  // Color code certain log patterns
  if (text.includes("ERROR") || text.includes("Exception") || text.includes("failed") || text.includes("429")) {
    lineEl.classList.add("text-rose-400");
  } else if (text.includes("successfully") || text.includes("Done") || text.includes("100%")) {
    lineEl.classList.add("text-emerald-300", "font-semibold");
  } else if (text.includes("[download]") || text.includes("[Merger]")) {
    lineEl.classList.add("text-cyan-300");
  } else if (text.includes("[Queue]") || text.includes("[System]")) {
    lineEl.classList.add("text-amber-300");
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

function toggleTerminalAutoScroll() {
  autoScroll = !autoScroll;
  const btn = document.getElementById("btn-autoscroll");
  if (btn) {
    btn.innerHTML = `<i data-lucide="arrow-down-circle" class="w-3.5 h-3.5"></i><span>Auto-Scroll: ${autoScroll ? "ON" : "OFF"}</span>`;
    if (window.lucide) lucide.createIcons();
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

function copyTerminalLogs() {
  const body = document.getElementById("terminal-body");
  if (!body) return;
  const text = Array.from(body.querySelectorAll(".term-line"))
    .map(el => el.textContent)
    .join("\n");
  navigator.clipboard.writeText(text).then(() => {
    if (typeof showToast === "function") showToast("Terminal logs copied to clipboard", "success");
    appendTerminalLine("[Viddor Terminal] Copied logs to clipboard.");
  });
}
