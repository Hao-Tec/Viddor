// Viddor Application Coordinator & Controls

let currentMode = 'single';
let pendingConfirmCallback = null;

// ================= THEME TOGGLE =================

function initTheme() {
  const savedTheme = localStorage.getItem('viddor-theme');
  if (savedTheme === 'light') {
    document.documentElement.classList.remove('dark');
  } else {
    document.documentElement.classList.add('dark');
  }
}

function toggleTheme() {
  document.documentElement.classList.add('switching-theme');
  const isDark = document.documentElement.classList.toggle('dark');
  localStorage.setItem('viddor-theme', isDark ? 'dark' : 'light');
  if (window.lucide) lucide.createIcons();
  void document.documentElement.offsetHeight;
  document.documentElement.classList.remove('switching-theme');
}

// ================= CUSTOM TOAST & DIALOG SYSTEM =================

let toastTimeout = null;

function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  if (!container) return;

  // Clear existing toast immediately so they never stack
  container.innerHTML = '';
  if (toastTimeout) clearTimeout(toastTimeout);

  const toast = document.createElement('div');
  toast.className = 'toast';

  if (type === 'error') {
    toast.className += ' bg-rose-600 text-white';
  } else if (type === 'success') {
    toast.className += ' bg-emerald-600 text-white';
  } else {
    toast.className += ' bg-slate-900 text-white border border-slate-700';
  }

  toast.innerHTML = `
    <div class="flex items-center space-x-1.5">
      <i data-lucide="${type === 'error' ? 'alert-circle' : type === 'success' ? 'check-circle' : 'info'}" class="w-3.5 h-3.5 flex-shrink-0"></i>
      <span class="truncate">${message}</span>
    </div>
  `;

  container.appendChild(toast);
  if (window.lucide) lucide.createIcons();

  toastTimeout = setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateY(-12px)';
    setTimeout(() => toast.remove(), 200);
  }, 2200);
}

function showConfirm(options) {
  const modal = document.getElementById('confirm-modal');
  const titleEl = document.getElementById('confirm-title');
  const messageEl = document.getElementById('confirm-message');
  const btnOk = document.getElementById('confirm-btn-ok');

  if (!modal) return;

  titleEl.textContent = options.title || 'Confirm Action';
  messageEl.textContent = options.message || 'Are you sure you want to proceed?';
  btnOk.textContent = options.okText || 'Confirm';

  if (options.okColor === 'emerald') {
    btnOk.className = 'px-3.5 py-1.5 rounded-lg text-xs font-medium text-white bg-emerald-600 hover:bg-emerald-500 transition';
  } else {
    btnOk.className = 'px-3.5 py-1.5 rounded-lg text-xs font-medium text-white bg-rose-600 hover:bg-rose-500 transition';
  }

  pendingConfirmCallback = options.onConfirm || null;
  modal.classList.remove('hidden');
}

function closeConfirmModal(confirmed) {
  const modal = document.getElementById('confirm-modal');
  if (modal) modal.classList.add('hidden');
  if (confirmed && typeof pendingConfirmCallback === 'function') {
    pendingConfirmCallback();
  }
  pendingConfirmCallback = null;
}

// ================= TAB ROUTER =================

function switchTab(tabName) {
  // Clear any residual browser focus rings
  if (document.activeElement && typeof document.activeElement.blur === 'function') {
    document.activeElement.blur();
  }

  document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.nav-tab').forEach(el => {
    el.classList.remove('active');
    el.classList.add('text-slate-600', 'dark:text-slate-400');
  });
  document.querySelectorAll('.mobile-nav-tab').forEach(el => {
    el.classList.remove('active', 'text-emerald-600', 'dark:text-emerald-400');
    el.classList.add('text-slate-500', 'dark:text-slate-400');
  });

  const targetTab = document.getElementById(`tab-${tabName}`);
  const targetNav = document.getElementById(`nav-${tabName}`);
  const targetMobileNav = document.getElementById(`mobile-nav-${tabName}`);

  if (targetTab) targetTab.classList.add('active');
  if (targetNav) {
    targetNav.classList.remove('text-slate-600', 'dark:text-slate-400');
    targetNav.classList.add('active');
  }
  if (targetMobileNav) {
    targetMobileNav.classList.remove('text-slate-500', 'dark:text-slate-400');
    targetMobileNav.classList.add('active', 'text-emerald-600', 'dark:text-emerald-400');
  }

  if (tabName === 'library') loadLibrary();
  else if (tabName === 'storage') loadStorage();
  else if (tabName === 'queue') loadQueue();
}

function setDownloadMode(mode) {
  currentMode = mode;
  const singleContainer = document.getElementById('container-single-input');
  const batchContainer = document.getElementById('container-batch-input');
  const btnSingle = document.getElementById('mode-single');
  const btnBatch = document.getElementById('mode-batch');
  const submitText = document.getElementById('btn-submit-text');

  if (mode === 'batch') {
    singleContainer.classList.add('hidden');
    batchContainer.classList.remove('hidden');
    btnSingle.classList.remove('bg-white', 'dark:bg-slate-900', 'text-slate-900', 'dark:text-white', 'shadow-sm');
    btnSingle.classList.add('text-slate-600', 'dark:text-slate-400');
    btnBatch.classList.add('bg-white', 'dark:bg-slate-900', 'text-slate-900', 'dark:text-white', 'shadow-sm');
    btnBatch.classList.remove('text-slate-600', 'dark:text-slate-400');
    if (submitText) submitText.textContent = 'Enqueue Batch Downloads';
  } else {
    singleContainer.classList.remove('hidden');
    batchContainer.classList.add('hidden');
    btnSingle.classList.add('bg-white', 'dark:bg-slate-900', 'text-slate-900', 'dark:text-white', 'shadow-sm');
    btnSingle.classList.remove('text-slate-600', 'dark:text-slate-400');
    btnBatch.classList.remove('bg-white', 'dark:bg-slate-900', 'text-slate-900', 'dark:text-white', 'shadow-sm');
    btnBatch.classList.add('text-slate-600', 'dark:text-slate-400');
    if (submitText) submitText.textContent = 'Start Download';
  }
}

function updateBatchLineCount() {
  const text = document.getElementById('input-batch-urls')?.value || '';
  const lines = text.split('\n').filter(l => l.trim().length > 0 && !l.trim().startsWith('#'));
  const countEl = document.getElementById('batch-line-count');
  if (countEl) countEl.textContent = `${lines.length} ${lines.length === 1 ? 'URL' : 'URLs'}`;
}

// ================= DYNAMIC CONTAINER FORMAT ADAPTER =================

function onQualityChanged() {
  const quality = document.getElementById('select-quality')?.value || 'best';
  const formatSelect = document.getElementById('select-format');
  if (!formatSelect) return;

  const isAudio = quality.startsWith('audio-');

  if (isAudio) {
    formatSelect.innerHTML = `
      <option value="mp3" ${quality === 'audio-mp3' ? 'selected' : ''}>MP3 (Standard Audio)</option>
      <option value="m4a" ${quality === 'audio-m4a' ? 'selected' : ''}>M4A (AAC Audio)</option>
      <option value="flac">FLAC (Lossless)</option>
      <option value="wav">WAV (Lossless PCM)</option>
      <option value="opus">OPUS (High-Efficiency)</option>
    `;
  } else {
    formatSelect.innerHTML = `
      <option value="mp4" selected>MP4 (Most Compatible)</option>
      <option value="mkv">MKV (Universal Container)</option>
      <option value="webm">WebM (Open Web Video)</option>
    `;
  }
}

async function pasteFromClipboard() {
  try {
    const text = await navigator.clipboard.readText();
    const input = document.getElementById('input-url');
    if (input && text) {
      input.value = text.trim();
    }
  } catch (err) {
    showToast("Please allow clipboard access or use Ctrl+V", "error");
  }
}

// ================= DOWNLOAD SUBMISSION =================

async function handleDownloadSubmit(event) {
  event.preventDefault();

  let urls = [];
  if (currentMode === 'batch') {
    const raw = document.getElementById('input-batch-urls')?.value || '';
    urls = raw.split('\n').map(u => u.trim()).filter(u => u.length > 0 && !u.startsWith('#'));
  } else {
    const single = document.getElementById('input-url')?.value.trim() || '';
    if (single) urls = [single];
  }

  if (urls.length === 0) {
    showToast("Please enter at least one valid video URL", "error");
    return;
  }

  const quality = document.getElementById('select-quality')?.value || 'best';
  const format_container = document.getElementById('select-format')?.value || 'mp4';
  const player_client = document.getElementById('select-player-client')?.value || 'android,web';
  const download_playlist = document.getElementById('check-playlist')?.checked ?? false;
  const embed_thumbnail = document.getElementById('check-thumbnail')?.checked ?? true;
  const embed_subtitles = document.getElementById('check-subtitles')?.checked ?? true;
  const custom_referer = document.getElementById('input-referer')?.value.trim() || null;

  const payload = {
    urls: urls,
    quality: quality,
    format_container: format_container,
    download_playlist: download_playlist,
    player_client: player_client,
    embed_thumbnail: embed_thumbnail,
    embed_subtitles: embed_subtitles,
    custom_referer: custom_referer,
    cookies_enabled: true
  };

  const btnSubmit = document.getElementById('btn-submit');
  const originalText = btnSubmit.innerHTML;
  btnSubmit.disabled = true;
  btnSubmit.innerHTML = `<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i><span>Adding to Queue...</span>`;
  if (window.lucide) lucide.createIcons();

  try {
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    const data = await res.json();
    if (res.ok && data.success) {
      if (currentMode === 'single') {
        const inp = document.getElementById('input-url');
        if (inp) inp.value = '';
      } else {
        const area = document.getElementById('input-batch-urls');
        if (area) area.value = '';
        updateBatchLineCount();
      }
      const itemWord = data.count === 1 ? 'item' : 'items';
      showToast(`Enqueued ${data.count} ${itemWord} successfully`, "success");
      appendTerminalLine(`[UI] Queued ${data.count} ${itemWord} successfully.`);
    } else {
      showToast("Error adding downloads: " + (data.detail || "Server error"), "error");
    }
  } catch (err) {
    showToast("Failed to submit download: " + err.message, "error");
  } finally {
    btnSubmit.disabled = false;
    btnSubmit.innerHTML = originalText;
    if (window.lucide) lucide.createIcons();
  }
}

// ================= COOKIES MANAGEMENT =================

async function loadCookiesStatus() {
  try {
    const res = await fetch('/api/cookies');
    const data = await res.json();

    const dot = document.getElementById('cookie-status-dot');
    const text = document.getElementById('cookie-status-text');
    const modalBadge = document.getElementById('cookies-modal-badge');
    const servicesContainer = document.getElementById('cookies-detected-container');
    const servicesList = document.getElementById('cookies-detected-services');

    if (data.present) {
      if (dot) {
        dot.classList.remove('bg-rose-500');
        dot.classList.add('bg-emerald-500');
      }

      const services = data.detected_services || [];
      const domainCount = data.domains_count || 0;
      const domainWord = domainCount === 1 ? 'domain' : 'domains';
      const serviceSummary = services.length > 0
        ? services.join(', ')
        : (domainCount > 0 ? `${domainCount} ${domainWord}` : 'Active');

      const shortText = document.getElementById('cookie-status-short');
      if (text) {
        if (services.length > 0) {
          text.textContent = `Cookies: ${services.slice(0, 2).join(', ')}${services.length > 2 ? ` +${services.length - 2} more` : ''}`;
        } else {
          text.textContent = `Cookies: ${serviceSummary}`;
        }
      }
      if (shortText) {
        shortText.textContent = services.length > 0 ? services[0] : (data.present ? 'Active' : 'Cookies');
      }

      if (modalBadge) {
        modalBadge.className = "font-mono text-emerald-600 dark:text-emerald-400 font-semibold";
        modalBadge.textContent = `Active (${(data.size_bytes / 1024).toFixed(1)} KB, ${domainCount} ${domainWord})`;
      }

      const servicesLabel = document.getElementById('cookies-detected-label');
      if (servicesLabel) {
        servicesLabel.textContent = services.length === 1 ? 'Detected Platform:' : 'Detected Platforms:';
      }

      if (servicesContainer && servicesList) {
        if (services.length > 0) {
          servicesContainer.classList.remove('hidden');
          servicesList.innerHTML = services.map(s => 
            `<span class="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-800">${s}</span>`
          ).join('');
        } else {
          servicesContainer.classList.add('hidden');
        }
      }
    } else {
      if (dot) {
        dot.classList.remove('bg-emerald-500');
        dot.classList.add('bg-rose-500');
      }
      if (text) text.textContent = 'No Cookies (Public Only)';
      const shortText = document.getElementById('cookie-status-short');
      if (shortText) shortText.textContent = 'Cookies';
      if (modalBadge) {
        modalBadge.className = "font-mono text-rose-500 font-semibold";
        modalBadge.textContent = "No cookies loaded";
      }
      if (servicesContainer) {
        servicesContainer.classList.add('hidden');
      }
    }
  } catch (e) {
    console.error("Cookies status check failed:", e);
  }
}

function openCookiesModal() {
  const modal = document.getElementById('cookies-modal');
  if (modal) {
    modal.classList.remove('hidden');
    loadCookiesStatus();
  }
}

function closeCookiesModal() {
  const modal = document.getElementById('cookies-modal');
  if (modal) modal.classList.add('hidden');
}

async function handleSaveCookiesText() {
  const textarea = document.getElementById('cookies-textarea');
  const text = textarea?.value.trim() || '';
  if (!text) {
    showToast("Please paste your cookies.txt text content", "error");
    return;
  }

  const merge = document.getElementById('cookies-merge-checkbox')?.checked ?? true;

  try {
    const res = await fetch('/api/cookies/text', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: text, merge: merge })
    });
    if (res.ok) {
      if (textarea) textarea.value = '';
      await loadCookiesStatus();
      closeCookiesModal();
      const successMsg = merge ? "Cookies merged with existing platforms" : "Cookies updated successfully";
      showToast(successMsg, "success");
    } else {
      showToast("Failed to save cookies", "error");
    }
  } catch (e) {
    showToast("Error saving cookies: " + e.message, "error");
  }
}

async function handleCookieFileUpload(event) {
  const file = event.target.files?.[0];
  if (!file) return;

  const merge = document.getElementById('cookies-merge-checkbox')?.checked ?? true;
  const formData = new FormData();
  formData.append('file', file);
  formData.append('merge', merge.toString());

  try {
    const res = await fetch('/api/cookies/upload', {
      method: 'POST',
      body: formData
    });
    if (res.ok) {
      await loadCookiesStatus();
      closeCookiesModal();
      const successMsg = merge ? "Cookies file merged successfully" : "Cookies file uploaded successfully";
      showToast(successMsg, "success");
    } else {
      showToast("Failed to upload cookie file", "error");
    }
  } catch (e) {
    showToast("Error uploading cookies: " + e.message, "error");
  }
}

function promptDeleteCookies() {
  showConfirm({
    title: 'Delete Stored Cookies',
    message: 'Are you sure you want to delete your stored authentication cookies?',
    okText: 'Delete Cookies',
    okColor: 'rose',
    onConfirm: async () => {
      try {
        const res = await fetch('/api/cookies', { method: 'DELETE' });
        if (res.ok) {
          await loadCookiesStatus();
          closeCookiesModal();
          showToast("Cookies deleted successfully", "success");
        }
      } catch (e) {
        showToast("Delete cookies failed: " + e.message, "error");
      }
    }
  });
}

// ================= SYSTEM / CORE UPDATER =================

function promptUpdateCore() {
  showConfirm({
    title: 'Update yt-dlp Engine',
    message: 'Update yt-dlp core engine to the latest release to counter recent platform anti-bot changes?',
    okText: 'Update Engine',
    okColor: 'emerald',
    onConfirm: async () => {
      appendTerminalLine("[System] Starting yt-dlp engine upgrade...");
      showToast("Starting yt-dlp core upgrade...", "info");
      try {
        const res = await fetch('/api/system/update-ytdlp', { method: 'POST' });
        const data = await res.json();
        if (data.success) {
          appendTerminalLine("[System] yt-dlp successfully updated to latest version.");
          showToast("yt-dlp successfully updated to latest version", "success");
        } else {
          appendTerminalLine("[System Error] Upgrade finished with warnings or error.");
          showToast("Upgrade finished with warnings", "error");
        }
      } catch (e) {
        appendTerminalLine("[System Error] Could not initiate upgrade: " + e.message);
        showToast("Upgrade failed: " + e.message, "error");
      }
    }
  });
}

// ================= INITIALIZATION =================

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  onQualityChanged();
  initTerminalWebSocket();
  initStatusWebSocket();
  loadCookiesStatus();
  loadLibrary();
  loadStorage();

  setInterval(loadStorage, 30000);
});
