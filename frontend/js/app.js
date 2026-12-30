// Viddor Application Coordinator & Controls

let currentMode = 'single';
let activeTabName = 'downloader';
let activeDownloadBadgeCount = 0;
let pendingConfirmCallback = null;
let pendingConfirmResolve = null;

const TAB_TITLES = {
  downloader: 'Downloader',
  library: 'Downloads',
  queue: 'Queue',
  storage: 'Storage'
};

function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
window.escapeHtml = escapeHtml;

function safeDecode(val) {
  if (val === null || val === undefined) return '';
  try {
    return decodeURIComponent(val);
  } catch (_) {
    return String(val);
  }
}
window.safeDecode = safeDecode;

async function safeJson(res, fallback = {}) {
  try {
    return await res.json();
  } catch (_) {
    return fallback;
  }
}
window.safeJson = safeJson;

function extractApiError(data, fallback = 'Request failed') {
  if (!data || typeof data !== 'object') return fallback;
  const d = data.detail;
  if (typeof d === 'string' && d.trim()) return d.trim();
  if (Array.isArray(d) && d.length > 0) {
    const msgs = d.map(e => (e && typeof e === 'object' ? (e.msg || JSON.stringify(e)) : String(e))).filter(Boolean);
    if (msgs.length > 0) return msgs.join('; ');
  }
  if (d && typeof d === 'object') {
    if (typeof d.message === 'string' && d.message.trim()) return d.message.trim();
    if (typeof d.raw_error === 'string' && d.raw_error.trim()) return d.raw_error.trim();
  }
  if (typeof data.message === 'string' && data.message.trim()) return data.message.trim();
  if (typeof data.error === 'string' && data.error.trim()) return data.error.trim();
  return fallback;
}
window.extractApiError = extractApiError;

function updateGlobalTitleBadge(count) {
  if (typeof count === 'number') {
    activeDownloadBadgeCount = count;
  }
  const baseTitle = `${TAB_TITLES[activeTabName] || 'Dashboard'} | Viddor`;
  document.title = activeDownloadBadgeCount > 0 ? `(${activeDownloadBadgeCount}) ${baseTitle}` : baseTitle;
}
window.updateGlobalTitleBadge = updateGlobalTitleBadge;

// ================= NATIVE <DIALOG> HELPERS =================

function openDialog(id) {
  const dlg = document.getElementById(id);
  if (!dlg) return;
  if (typeof dlg.showModal === 'function') {
    if (!dlg.open) dlg.showModal();
  } else {
    dlg.setAttribute('open', '');
  }
  if (window.lucide) lucide.createIcons({ root: dlg });
}
window.openDialog = openDialog;

function closeDialog(id) {
  const dlg = document.getElementById(id);
  if (!dlg) return;
  if (typeof dlg.close === 'function') {
    if (dlg.open) dlg.close();
  } else {
    dlg.removeAttribute('open');
  }
}
window.closeDialog = closeDialog;

function initDialogLightDismissFallback() {
  if ('closedBy' in HTMLDialogElement.prototype) return;
  const isOutside = (e, dialog) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  document.querySelectorAll('dialog[closedby="any"]').forEach((dialog) => {
    let pressedOutside = false;
    dialog.addEventListener('pointerdown', (e) => {
      pressedOutside = dialog.open && isOutside(e, dialog);
    });
    dialog.addEventListener('pointerup', (e) => {
      if (pressedOutside && dialog.open && isOutside(e, dialog)) {
        dialog.close();
      }
      pressedOutside = false;
    });
  });
}

// ================= THEME TOGGLE =================

function initTheme() {
  let savedTheme = null;
  try {
    savedTheme = localStorage.getItem('viddor-theme');
  } catch (_) {}
  if (savedTheme === 'light') {
    document.documentElement.classList.remove('dark');
  } else {
    document.documentElement.classList.add('dark');
  }
}

function toggleTheme() {
  document.documentElement.classList.add('switching-theme');
  const isDark = document.documentElement.classList.toggle('dark');
  try {
    localStorage.setItem('viddor-theme', isDark ? 'dark' : 'light');
  } catch (_) {}
  void document.documentElement.offsetHeight;
  document.documentElement.classList.remove('switching-theme');
}

// ================= CUSTOM TOAST & DIALOG SYSTEM =================

let toastTimeout = null;
const hasNativePopover = typeof HTMLElement !== 'undefined' && Object.hasOwn(HTMLElement.prototype, 'popover');

function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  if (!container) return;

  container.innerHTML = '';
  if (toastTimeout) clearTimeout(toastTimeout);

  if (type === 'error') {
    container.setAttribute('role', 'alert');
    container.setAttribute('aria-live', 'assertive');
  } else {
    container.setAttribute('role', 'status');
    container.setAttribute('aria-live', 'polite');
  }

  const toast = document.createElement('div');
  toast.className = 'toast';
  toast.style.cssText = "display: inline-flex; align-items: center; justify-content: center; width: fit-content; max-width: min(88vw, 400px); box-sizing: border-box; white-space: nowrap;";

  if (type === 'error') {
    toast.className += ' bg-rose-600 text-white shadow-rose-950/40';
  } else if (type === 'success') {
    toast.className += ' bg-emerald-600 text-white shadow-emerald-950/40';
  } else {
    toast.className += ' bg-slate-900 text-white border border-slate-700 shadow-slate-950/40';
  }

  toast.innerHTML = `
    <i data-lucide="${type === 'error' ? 'alert-circle' : type === 'success' ? 'check-circle' : 'info'}" aria-hidden="true" class="w-3.5 h-3.5 flex-shrink-0"></i>
    <span class="text-xs font-medium leading-none truncate">${escapeHtml(message)}</span>
  `;

  container.appendChild(toast);
  if (window.lucide) lucide.createIcons({ root: toast });

  if (hasNativePopover && typeof container.showPopover === 'function') {
    try {
      container.hidePopover();
    } catch (_) {}
    try {
      container.showPopover();
    } catch (_) {}
  }

  const duration = type === 'error' ? 5000 : 2800;
  toastTimeout = setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateY(-12px)';
    setTimeout(() => {
      toast.remove();
      if (container.children.length === 0 && hasNativePopover && typeof container.hidePopover === 'function') {
        try {
          container.hidePopover();
        } catch (_) {}
      }
    }, 200);
  }, duration);
}

function showConfirm(options = {}) {
  return new Promise((resolve) => {
    const modal = document.getElementById('confirm-modal');
    const titleEl = document.getElementById('confirm-title');
    const messageEl = document.getElementById('confirm-message');
    const btnOk = document.getElementById('confirm-btn-ok');
    const btnCancel = document.getElementById('confirm-btn-cancel');
    const iconContainer = document.getElementById('confirm-icon-container');

    if (!modal) {
      resolve(false);
      return;
    }

    if (titleEl) titleEl.textContent = options.title || 'Confirm Action';
    if (messageEl) messageEl.textContent = options.message || 'Are you sure you want to proceed?';
    if (btnOk) {
      btnOk.textContent = options.okText || 'Confirm';
      if (options.okColor === 'emerald') {
        btnOk.className = 'px-3.5 py-1.5 rounded-lg text-xs font-medium text-white bg-emerald-600 hover:bg-emerald-500 transition';
        if (iconContainer) {
          iconContainer.className = 'w-9 h-9 rounded-lg bg-emerald-100 dark:bg-emerald-900/30 text-emerald-600 dark:text-emerald-400 flex items-center justify-center flex-shrink-0';
        }
      } else {
        btnOk.className = 'px-3.5 py-1.5 rounded-lg text-xs font-medium text-white bg-rose-600 hover:bg-rose-500 transition';
        if (iconContainer) {
          iconContainer.className = 'w-9 h-9 rounded-lg bg-rose-100 dark:bg-rose-900/30 text-rose-600 dark:text-rose-400 flex items-center justify-center flex-shrink-0';
        }
      }
    }

    if (pendingConfirmResolve) {
      try {
        pendingConfirmResolve(false);
      } catch (_) {}
      pendingConfirmResolve = null;
      pendingConfirmCallback = null;
    }

    pendingConfirmCallback = options.onConfirm || null;
    pendingConfirmResolve = resolve;
    openDialog('confirm-modal');
    if (btnCancel && options.okColor !== 'emerald') {
      setTimeout(() => btnCancel.focus(), 20);
    }
  });
}

function finalizeConfirmResolution(confirmed) {
  const cb = pendingConfirmCallback;
  const res = pendingConfirmResolve;
  pendingConfirmCallback = null;
  pendingConfirmResolve = null;

  if (confirmed && typeof cb === 'function') {
    try {
      cb();
    } catch (e) {
      console.error("Confirm callback error:", e);
    }
  }
  if (typeof res === 'function') {
    res(Boolean(confirmed));
  }
}

function closeConfirmModal(confirmed = false) {
  finalizeConfirmResolution(confirmed);
  closeDialog('confirm-modal');
}

// ================= TAB ROUTER =================

function switchTab(tabName, updateHash = true) {
  if (!TAB_TITLES[tabName]) tabName = 'downloader';
  activeTabName = tabName;

  if (document.activeElement && typeof document.activeElement.blur === 'function') {
    document.activeElement.blur();
  }

  document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.nav-tab').forEach(el => {
    el.classList.remove('active');
    el.classList.add('text-slate-600', 'dark:text-slate-400');
    el.removeAttribute('aria-current');
  });
  document.querySelectorAll('.mobile-nav-tab').forEach(el => {
    el.classList.remove('active', 'text-emerald-600', 'dark:text-emerald-400');
    el.classList.add('text-slate-500', 'dark:text-slate-400');
    el.removeAttribute('aria-current');
  });

  const targetTab = document.getElementById(`tab-${tabName}`);
  const targetNav = document.getElementById(`nav-${tabName}`);
  const targetMobileNav = document.getElementById(`mobile-nav-${tabName}`);

  if (targetTab) targetTab.classList.add('active');
  if (targetNav) {
    targetNav.classList.remove('text-slate-600', 'dark:text-slate-400');
    targetNav.classList.add('active');
    targetNav.setAttribute('aria-current', 'page');
  }
  if (targetMobileNav) {
    targetMobileNav.classList.remove('text-slate-500', 'dark:text-slate-400');
    targetMobileNav.classList.add('active', 'text-emerald-600', 'dark:text-emerald-400');
    targetMobileNav.setAttribute('aria-current', 'page');
  }

  updateGlobalTitleBadge();

  if (updateHash && window.location.hash !== `#${tabName}`) {
    try {
      window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}#${tabName}`);
    } catch (_) {}
  }

  if (tabName === 'library' && typeof loadLibrary === 'function') loadLibrary();
  else if (tabName === 'storage' && typeof loadStorage === 'function') loadStorage();
  else if (tabName === 'queue' && typeof loadQueue === 'function') loadQueue();
}

function setDownloadMode(mode) {
  currentMode = mode;
  const singleContainer = document.getElementById('container-single-input');
  const batchContainer = document.getElementById('container-batch-input');
  const btnSingle = document.getElementById('mode-single');
  const btnBatch = document.getElementById('mode-batch');
  const submitText = document.getElementById('btn-submit-text');

  if (mode === 'batch') {
    if (singleContainer) singleContainer.classList.add('hidden');
    if (batchContainer) batchContainer.classList.remove('hidden');
    if (btnSingle) {
      btnSingle.classList.remove('bg-white', 'dark:bg-slate-900', 'text-slate-900', 'dark:text-white', 'shadow-sm');
      btnSingle.classList.add('text-slate-600', 'dark:text-slate-400');
    }
    if (btnBatch) {
      btnBatch.classList.add('bg-white', 'dark:bg-slate-900', 'text-slate-900', 'dark:text-white', 'shadow-sm');
      btnBatch.classList.remove('text-slate-600', 'dark:text-slate-400');
    }
    if (submitText) submitText.textContent = 'Enqueue Batch Downloads';
  } else {
    if (singleContainer) singleContainer.classList.remove('hidden');
    if (batchContainer) batchContainer.classList.add('hidden');
    if (btnSingle) {
      btnSingle.classList.add('bg-white', 'dark:bg-slate-900', 'text-slate-900', 'dark:text-white', 'shadow-sm');
      btnSingle.classList.remove('text-slate-600', 'dark:text-slate-400');
    }
    if (btnBatch) {
      btnBatch.classList.remove('bg-white', 'dark:bg-slate-900', 'text-slate-900', 'dark:text-white', 'shadow-sm');
      btnBatch.classList.add('text-slate-600', 'dark:text-slate-400');
    }
    if (submitText) submitText.textContent = 'Start Download';
  }
}

// ================= PREFERENCES & INPUT HELPERS =================

function saveDownloadPreferences() {
  try {
    const prefs = {
      quality: document.getElementById('select-quality')?.value || 'best',
      format: document.getElementById('select-format')?.value || 'mp4',
      player_client: document.getElementById('select-player-client')?.value || 'default',
      category: document.getElementById('select-category')?.value || '',
      turbo: document.getElementById('check-turbo')?.checked ?? false,
      sponsorblock: document.getElementById('check-sponsorblock')?.checked ?? false,
      chapters: document.getElementById('check-chapters')?.checked ?? true,
      subtitles: document.getElementById('check-subtitles')?.checked ?? true,
      thumbnail: document.getElementById('check-thumbnail')?.checked ?? true
    };
    localStorage.setItem('viddor_prefs', JSON.stringify(prefs));
  } catch (_) {}
}

function loadDownloadPreferences() {
  try {
    const raw = localStorage.getItem('viddor_prefs');
    if (!raw) return;
    const prefs = JSON.parse(raw);

    const qSel = document.getElementById('select-quality');
    if (qSel && prefs.quality && Array.from(qSel.options).some(o => o.value === prefs.quality)) {
      qSel.value = prefs.quality;
    }
    onQualityChanged();

    const fSel = document.getElementById('select-format');
    if (fSel && prefs.format && Array.from(fSel.options).some(o => o.value === prefs.format)) {
      fSel.value = prefs.format;
    }

    const cSel = document.getElementById('select-player-client');
    if (cSel && prefs.player_client && Array.from(cSel.options).some(o => o.value === prefs.player_client)) {
      cSel.value = prefs.player_client;
    }

    const turbo = document.getElementById('check-turbo');
    const sb = document.getElementById('check-sponsorblock');
    const ch = document.getElementById('check-chapters');
    const sub = document.getElementById('check-subtitles');
    const th = document.getElementById('check-thumbnail');
    if (turbo && typeof prefs.turbo === 'boolean') turbo.checked = prefs.turbo;
    if (sb && typeof prefs.sponsorblock === 'boolean') sb.checked = prefs.sponsorblock;
    if (ch && typeof prefs.chapters === 'boolean') ch.checked = prefs.chapters;
    if (sub && typeof prefs.subtitles === 'boolean') sub.checked = prefs.subtitles;
    if (th && typeof prefs.thumbnail === 'boolean') th.checked = prefs.thumbnail;
  } catch (_) {}
}

function updateUrlClearButton() {
  const input = document.getElementById('input-url');
  const clearBtn = document.getElementById('btn-clear-url');
  if (clearBtn && input) {
    clearBtn.classList.toggle('hidden', input.value.trim().length === 0);
  }
}

function clearUrlInput() {
  const input = document.getElementById('input-url');
  if (input) {
    input.value = '';
    input.focus();
  }
  updateUrlClearButton();
  closeInspectionCard();
}

function updateAdvancedBadge() {
  const badge = document.getElementById('advanced-active-badge');
  if (!badge) return;
  const fields = ['input-clip-start', 'input-clip-end', 'input-custom-title', 'input-referer', 'input-subtitles'];
  const hasAny = fields.some(id => (document.getElementById(id)?.value || '').trim().length > 0);
  badge.classList.toggle('hidden', !hasAny);
}

function resetAdvancedFields() {
  ['input-clip-start', 'input-clip-end', 'input-custom-title', 'input-referer', 'input-subtitles'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  updateAdvancedBadge();
}

// ================= URL VALIDATION =================

function isValidMediaUrl(string) {
  if (!string || typeof string !== 'string') return false;
  const s = string.trim();
  if (s.toLowerCase().startsWith('magnet:?')) {
    return s.length > 10 && s.toLowerCase().includes('xt=');
  }
  if (!s.toLowerCase().startsWith('http://') && !s.toLowerCase().startsWith('https://')) {
    return false;
  }
  try {
    const url = new URL(s);
    if (!url.hostname || url.hostname.includes(' ')) return false;
    return url.hostname.includes('.') || url.hostname === 'localhost' || /^\d{1,3}(\.\d{1,3}){3}$/.test(url.hostname);
  } catch (e) {
    return false;
  }
}

function updateBatchLineCount() {
  const text = document.getElementById('input-batch-urls')?.value || '';
  const lines = text.split('\n').map(l => l.trim()).filter(l => l.length > 0 && !l.startsWith('#'));
  const valid = lines.filter(l => isValidMediaUrl(l));
  const countEl = document.getElementById('batch-line-count');
  if (!countEl) return;
  if (lines.length === 0) {
    countEl.textContent = "0 URLs";
  } else if (valid.length === lines.length) {
    countEl.textContent = `${lines.length} ${lines.length === 1 ? 'URL' : 'URLs'}`;
  } else {
    countEl.textContent = `${valid.length} valid / ${lines.length - valid.length} invalid`;
  }
}

// ================= DYNAMIC CONTAINER FORMAT ADAPTER =================

function sanitizeTimestampInput(input, hintId = null) {
  if (!input) return;
  const raw = input.value;
  // Auto-insert colons as digits are typed (e.g. "015620" -> "01:56:20")
  const digits = raw.replace(/\D/g, '').slice(0, 6);
  let formatted = '';
  if (digits.length <= 2) {
    formatted = digits;
  } else if (digits.length <= 4) {
    formatted = `${digits.slice(0, 2)}:${digits.slice(2)}`;
  } else {
    formatted = `${digits.slice(0, 2)}:${digits.slice(2, 4)}:${digits.slice(4, 6)}`;
  }
  input.value = formatted;

  if (hintId) {
    const hintEl = document.getElementById(hintId);
    if (hintEl) {
      if (!digits) {
        hintEl.textContent = 'HH:MM:SS';
        hintEl.className = 'text-[10px] font-mono text-slate-400';
      } else if (digits.length < 6) {
        hintEl.textContent = `${digits.length}/6 digits`;
        hintEl.className = 'text-[10px] font-mono text-amber-500';
      } else {
        const hh = parseInt(digits.slice(0, 2), 10);
        const mm = parseInt(digits.slice(2, 4), 10);
        const ss = parseInt(digits.slice(4, 6), 10);
        if (mm > 59 || ss > 59) {
          hintEl.textContent = 'MM/SS ≤ 59';
          hintEl.className = 'text-[10px] font-mono text-rose-500';
        } else {
          hintEl.textContent = `${hh}h ${mm}m ${ss}s`;
          hintEl.className = 'text-[10px] font-mono text-emerald-600 dark:text-emerald-400';
        }
      }
    }
  }
}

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

function handlePastedTextIntoSingle(rawText) {
  const lines = (rawText || '').split(/\r?\n/).map(l => l.trim()).filter(Boolean);
  const validLines = lines.filter(isValidMediaUrl);
  if (lines.length >= 2 && validLines.length >= 2) {
    setDownloadMode('batch');
    const area = document.getElementById('input-batch-urls');
    if (area) {
      area.value = lines.join('\n');
      updateBatchLineCount();
      area.focus();
    }
    showToast(`Switched to Batch Mode (${validLines.length} links pasted)`, "info");
    return true;
  }
  return false;
}

async function pasteFromClipboard() {
  const input = document.getElementById('input-url');
  const focusUrlInput = () => {
    if (!input) return;
    input.focus();
    input.classList.add('ring-2', 'ring-emerald-500/70');
    setTimeout(() => input.classList.remove('ring-2', 'ring-emerald-500/70'), 1400);
  };

  if (navigator.clipboard && typeof navigator.clipboard.readText === 'function' && window.isSecureContext) {
    try {
      const text = await navigator.clipboard.readText();
      if (!text) {
        showToast("Clipboard is empty", "info");
        focusUrlInput();
        return;
      }
      if (handlePastedTextIntoSingle(text)) return;
      if (input) {
        input.value = text.trim();
        updateUrlClearButton();
      }
      return;
    } catch (err) {
      // Fall through to legacy/manual paste guidance below
    }
  }

  // Fallback for LAN HTTP (non-secure contexts) where browsers disable navigator.clipboard without prompting
  focusUrlInput();
  try {
    if (document.execCommand && document.execCommand('paste') && input && input.value.trim()) {
      updateUrlClearButton();
      return;
    }
  } catch (e) {}

  const isTouchDevice = (window.matchMedia && window.matchMedia('(pointer: coarse)').matches) || /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
  showToast(
    isTouchDevice
      ? "Browser restricts auto-paste on local HTTP — tap the box and choose Paste"
      : "Clipboard blocked on local HTTP — press Ctrl+V (or Cmd+V) in the box",
    "info"
  );
}

// ================= DOWNLOAD SUBMISSION =================

async function handleDownloadSubmit(event, bypassDuplicateCheck = false) {
  if (event && event.preventDefault) event.preventDefault();

  let urls = [];
  if (currentMode === 'batch') {
    const raw = document.getElementById('input-batch-urls')?.value || '';
    const rawLines = raw.split('\n').map(u => u.trim()).filter(u => u.length > 0 && !u.startsWith('#'));
    if (rawLines.length === 0) {
      showToast("Please enter at least one URL in the batch list", "error");
      return;
    }
    const validBatch = rawLines.filter(u => isValidMediaUrl(u));
    if (validBatch.length === 0) {
      showToast("None of the entered lines are valid HTTP/HTTPS URLs or magnet links", "error");
      return;
    }
    const invalidCount = rawLines.length - validBatch.length;
    if (invalidCount > 0) {
      showToast(`Filtered out ${invalidCount} invalid line(s). Proceeding with ${validBatch.length} valid links.`, "info");
    }
    urls = validBatch;
  } else {
    const single = document.getElementById('input-url')?.value.trim() || '';
    if (!single) {
      showToast("Please enter a media link or BitTorrent magnet", "error");
      return;
    }
    if (!isValidMediaUrl(single)) {
      showToast("Invalid link. Please enter a valid HTTP/HTTPS URL or BitTorrent magnet URI.", "error");
      return;
    }
    urls = [single];
  }

  // Accurate Duplicate Check against existing disk storage
  if (!bypassDuplicateCheck) {
    try {
      const dupRes = await fetch('/api/check-duplicate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ urls: urls })
      });
      if (dupRes.ok) {
        const dupData = await safeJson(dupRes, {});
        if (dupData.has_duplicates && Array.isArray(dupData.duplicates) && dupData.duplicates.length > 0) {
          const firstDup = dupData.duplicates[0];
          showConfirm({
            title: 'Duplicate File Found on Disk',
            message: `This video was already downloaded and is currently stored on disk:\n\n"${firstDup.filename}" (${firstDup.size_str})\nSaved in: ${firstDup.category || 'Downloads'}\n\nDo you want to download a duplicate copy anyway?`,
            okText: 'Download Duplicate',
            okColor: 'emerald',
            onConfirm: () => {
              handleDownloadSubmit(null, true);
            }
          });
          return;
        }
      }
    } catch (e) {
      console.warn("Duplicate check failed to reach server:", e);
    }
  }

  const quality = document.getElementById('select-quality')?.value || 'best';
  const format_container = document.getElementById('select-format')?.value || 'mp4';
  const player_client = document.getElementById('select-player-client')?.value || 'default';
  const download_playlist = document.getElementById('check-playlist')?.checked ?? false;
  const embed_thumbnail = document.getElementById('check-thumbnail')?.checked ?? true;
  const embed_subtitles = document.getElementById('check-subtitles')?.checked ?? true;
  const turbo_mode = document.getElementById('check-turbo')?.checked ?? false;
  const sponsorblock_remove = document.getElementById('check-sponsorblock')?.checked ?? false;
  const embed_chapters = document.getElementById('check-chapters')?.checked ?? true;
  const category = (document.getElementById('select-category')?.value || '').trim() || null;
  const start_time = document.getElementById('input-clip-start')?.value.trim() || null;
  const end_time = document.getElementById('input-clip-end')?.value.trim() || null;

  const TIME_PATTERN = /^(?:(?:(?:\d{1,2}):)?([0-5]?\d):)?([0-5]?\d)$|^\d+$/;
  if (start_time && !TIME_PATTERN.test(start_time)) {
    showToast("Invalid Start Time. Must be HH:MM:SS, MM:SS, or seconds (e.g. 00:01:30)", "error");
    return;
  }
  if (end_time && !TIME_PATTERN.test(end_time)) {
    showToast("Invalid End Time. Must be HH:MM:SS, MM:SS, or seconds (e.g. 00:04:15)", "error");
    return;
  }
  const custom_referer = document.getElementById('input-referer')?.value.trim() || null;
  const custom_title = document.getElementById('input-custom-title')?.value?.trim() || null;
  const subVal = document.getElementById('input-subtitles')?.value?.trim();
  const subtitle_urls = subVal
    ? subVal.split(',').map(s => s.trim()).filter(s => /^https?:\/\//i.test(s))
    : null;

  const payload = {
    urls: urls,
    quality: quality,
    format_container: format_container,
    download_playlist: download_playlist,
    player_client: player_client,
    embed_thumbnail: embed_thumbnail,
    embed_subtitles: embed_subtitles,
    turbo_mode: turbo_mode,
    sponsorblock_remove: sponsorblock_remove,
    embed_chapters: embed_chapters,
    category: category,
    start_time: start_time,
    end_time: end_time,
    custom_referer: custom_referer,
    custom_title: custom_title,
    subtitle_urls: subtitle_urls,
    cookies_enabled: true,
    allow_duplicate: bypassDuplicateCheck
  };

  const btnSubmit = document.getElementById('btn-submit');
  const originalText = btnSubmit ? btnSubmit.innerHTML : '';
  if (btnSubmit) {
    btnSubmit.disabled = true;
    btnSubmit.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-4 h-4 animate-spin"></i><span>Adding to Queue...</span>`;
    if (window.lucide) lucide.createIcons({ root: btnSubmit });
  }

  try {
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    const data = await safeJson(res, {});
    if (res.ok && data.success) {
      if (currentMode === 'single') {
        const inp = document.getElementById('input-url');
        if (inp) inp.value = '';
        updateUrlClearButton();
        closeInspectionCard();
        resetAdvancedFields();
      } else {
        const area = document.getElementById('input-batch-urls');
        if (area) area.value = '';
        updateBatchLineCount();
      }
      const itemWord = data.count === 1 ? 'item' : 'items';
      showToast(`Enqueued ${data.count} ${itemWord} successfully`, "success");
      if (typeof appendTerminalLine === 'function') {
        appendTerminalLine(`[UI] Queued ${data.count} ${itemWord} successfully.`);
      }
    } else {
      showToast("Error adding downloads: " + extractApiError(data, `Server error (${res.status})`), "error");
    }
  } catch (err) {
    showToast("Failed to submit download: " + err.message, "error");
  } finally {
    if (btnSubmit) {
      btnSubmit.disabled = false;
      btnSubmit.innerHTML = originalText;
      if (window.lucide) lucide.createIcons({ root: btnSubmit });
    }
  }
}

// ================= COOKIES MANAGEMENT =================

async function loadCookiesStatus() {
  try {
    const res = await fetch('/api/cookies', { cache: 'no-store' });
    if (!res.ok) return;
    const data = await safeJson(res, null);
    if (!data || typeof data !== 'object') return;

    const dot = document.getElementById('cookie-status-dot');
    const text = document.getElementById('cookie-status-text');
    const modalBadge = document.getElementById('cookies-modal-badge');
    const updatedEl = document.getElementById('cookies-modal-updated');
    const servicesContainer = document.getElementById('cookies-detected-container');
    const servicesList = document.getElementById('cookies-detected-services');

    if (data.present) {
      if (dot) {
        dot.classList.remove('bg-rose-500', 'bg-slate-400');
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

      if (updatedEl) {
        if (data.last_modified) {
          updatedEl.textContent = `Last updated: ${data.last_modified}`;
          updatedEl.classList.remove('hidden');
        } else {
          updatedEl.classList.add('hidden');
        }
      }

      const servicesLabel = document.getElementById('cookies-detected-label');
      if (servicesLabel) {
        servicesLabel.textContent = services.length === 1 ? 'Detected Platform:' : 'Detected Platforms:';
      }

      if (servicesContainer && servicesList) {
        if (services.length > 0) {
          servicesContainer.classList.remove('hidden');
          servicesList.innerHTML = services.map(s =>
            `<span class="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-800">${escapeHtml(s)}</span>`
          ).join('');
        } else {
          servicesContainer.classList.add('hidden');
        }
      }
    } else {
      if (dot) {
        dot.classList.remove('bg-emerald-500', 'bg-slate-400');
        dot.classList.add('bg-rose-500');
      }
      if (text) text.textContent = 'No Cookies (Public Only)';
      const shortText = document.getElementById('cookie-status-short');
      if (shortText) shortText.textContent = 'Cookies';
      if (modalBadge) {
        modalBadge.className = "font-mono text-rose-500 font-semibold";
        modalBadge.textContent = "No cookies loaded";
      }
      if (updatedEl) updatedEl.classList.add('hidden');
      if (servicesContainer) {
        servicesContainer.classList.add('hidden');
      }
    }
  } catch (e) {
    console.error("Cookies status check failed:", e);
  }
}

function openCookiesModal() {
  openDialog('cookies-modal');
  loadCookiesStatus();
}

function closeCookiesModal() {
  closeDialog('cookies-modal');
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
    const data = await safeJson(res, {});
    if (res.ok) {
      if (textarea) textarea.value = '';
      await loadCookiesStatus();
      closeCookiesModal();
      const successMsg = merge ? "Cookies merged with existing platforms" : "Cookies updated successfully";
      showToast(successMsg, "success");
    } else {
      showToast(extractApiError(data, "Failed to save cookies"), "error");
    }
  } catch (e) {
    showToast("Error saving cookies: " + e.message, "error");
  }
}

async function uploadCookieFile(file) {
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
    const data = await safeJson(res, {});
    if (res.ok) {
      await loadCookiesStatus();
      closeCookiesModal();
      const successMsg = merge ? "Cookies file merged successfully" : "Cookies file uploaded successfully";
      showToast(successMsg, "success");
    } else {
      showToast(extractApiError(data, "Failed to upload cookie file"), "error");
    }
  } catch (e) {
    showToast("Error uploading cookies: " + e.message, "error");
  }
}

async function handleCookieFileUpload(event) {
  const file = event.target.files?.[0];
  event.target.value = ''; // Allow re-selecting a refreshed cookies.txt with the same filename
  if (!file) return;
  await uploadCookieFile(file);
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
        const data = await safeJson(res, {});
        if (res.ok && data.success !== false) {
          await loadCookiesStatus();
          closeCookiesModal();
          showToast("Cookies deleted successfully", "success");
        } else {
          showToast(extractApiError(data, "Failed to delete cookies"), "error");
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
    message: 'Update yt-dlp core engine and JS challenge solver (yt-dlp-ejs) to the latest release?',
    okText: 'Update Engine',
    okColor: 'emerald',
    onConfirm: async () => {
      if (typeof appendTerminalLine === 'function') appendTerminalLine("[System] Starting yt-dlp engine upgrade...");
      showToast("Starting yt-dlp core upgrade...", "info");
      try {
        const res = await fetch('/api/system/update-ytdlp', { method: 'POST' });
        const data = await safeJson(res, {});
        if (res.ok && data.success) {
          if (typeof appendTerminalLine === 'function') appendTerminalLine("[System] yt-dlp successfully updated to latest version.");
          showToast("yt-dlp successfully updated to latest version", "success");
        } else {
          const errMsg = extractApiError(data, "Upgrade finished with warnings or error.");
          if (typeof appendTerminalLine === 'function') appendTerminalLine(`[System Error] ${errMsg}`);
          showToast(errMsg, "error");
        }
      } catch (e) {
        if (typeof appendTerminalLine === 'function') appendTerminalLine("[System Error] Could not initiate upgrade: " + e.message);
        showToast("Upgrade failed: " + e.message, "error");
      }
    }
  });
}

// ================= PRE-DOWNLOAD STREAM INSPECTOR =================

let currentInspectionData = null;

async function inspectCurrentUrl() {
  const input = document.getElementById('input-url');
  const url = input?.value.trim();
  if (!url) {
    showToast("Please enter a media link or BitTorrent magnet to inspect", "error");
    return;
  }
  if (!isValidMediaUrl(url)) {
    showToast("Invalid link. Please enter a valid HTTP/HTTPS URL or BitTorrent magnet URI.", "error");
    return;
  }

  const btnInspect = document.getElementById('btn-inspect');
  if (btnInspect) {
    btnInspect.disabled = true;
    btnInspect.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-3.5 h-3.5 animate-spin"></i><span>Inspecting...</span>`;
    if (window.lucide) lucide.createIcons({ root: btnInspect });
  }

  try {
    const player_client = document.getElementById('select-player-client')?.value || 'default';
    const custom_referer = document.getElementById('input-referer')?.value.trim() || null;
    const res = await fetch('/api/inspect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url: url,
        cookies_enabled: true,
        player_client: player_client,
        custom_referer: custom_referer
      })
    });

    if (!res.ok) {
      const err = await safeJson(res, {});
      const detail = err.detail;
      const toastMsg = extractApiError(err, `Inspection failed (${res.status})`);
      const terminalMsg = (detail && typeof detail === 'object' && detail.raw_error) ? detail.raw_error : toastMsg;
      const errObj = new Error(toastMsg);
      errObj.rawError = terminalMsg;
      throw errObj;
    }

    const data = await safeJson(res, null);
    if (!data) throw new Error("Server returned an empty inspection response");
    currentInspectionData = data;
    renderInspectionCard(data);
    showToast("Metadata & streams extracted successfully", "success");
    if (typeof appendTerminalLine === 'function') {
      appendTerminalLine(`[Inspector] Extracted metadata for: "${data.title}" (${data.formats?.length || 0} stream profiles).`);
    }
  } catch (err) {
    showToast(err.message, "error");
    if (typeof appendTerminalLine === 'function') {
      appendTerminalLine(`[Inspector Error] ${err.rawError || err.message}`);
    }
  } finally {
    if (btnInspect) {
      btnInspect.disabled = false;
      btnInspect.innerHTML = `<i data-lucide="scan" id="inspect-icon" aria-hidden="true" class="w-3.5 h-3.5"></i><span id="inspect-text">Inspect</span>`;
      if (window.lucide) lucide.createIcons({ root: btnInspect });
    }
  }
}

function renderInspectionCard(data) {
  const card = document.getElementById('container-inspection');
  if (!card) return;

  const titleEl = document.getElementById('inspect-title');
  const thumbEl = document.getElementById('inspect-thumb');
  const durEl = document.getElementById('inspect-duration');
  const uploaderEl = document.getElementById('inspect-uploader');
  const extEl = document.getElementById('inspect-extractor');
  const playlistBadge = document.getElementById('inspect-playlist-badge');
  const formatsContainer = document.getElementById('inspect-formats-pills');

  if (titleEl) titleEl.textContent = data.title;
  if (thumbEl) {
    if (data.thumbnail) {
      thumbEl.src = data.thumbnail;
      thumbEl.style.display = 'block';
    } else {
      thumbEl.style.display = 'none';
    }
  }
  if (durEl) durEl.textContent = data.duration_str || (data.duration ? `${data.duration}s` : '');
  if (uploaderEl) uploaderEl.textContent = data.uploader || data.channel || 'Unknown Creator';
  if (extEl) extEl.textContent = data.extractor || 'Web';

  if (playlistBadge) {
    if (data.is_playlist) {
      playlistBadge.classList.remove('hidden');
      playlistBadge.textContent = `Playlist (${data.playlist_count || 'Multi'} items)`;
    } else {
      playlistBadge.classList.add('hidden');
    }
  }

  if (formatsContainer) {
    formatsContainer.innerHTML = '';
    if (data.formats && data.formats.length > 0) {
      data.formats.forEach(f => {
        const pill = document.createElement('button');
        pill.type = 'button';
        const isAudioOnly = (!f.vcodec || f.vcodec === 'none') && f.acodec && f.acodec !== 'none';
        pill.className = 'px-2 py-1 rounded text-[11px] font-mono bg-white dark:bg-slate-800 border border-slate-300 dark:border-slate-700 hover:border-emerald-500 hover:text-emerald-500 transition text-slate-700 dark:text-slate-300 flex items-center space-x-1.5';
        const extUpper = (f.ext || 'mp4').toUpperCase();
        const label = `${f.resolution || (f.height ? f.height + 'p' : extUpper)} ${extUpper}${f.filesize_str ? ' (' + f.filesize_str + ')' : ''}`;
        const iconHtml = isAudioOnly
          ? '<i data-lucide="music" aria-hidden="true" class="w-3 h-3 text-amber-500 flex-shrink-0"></i>'
          : '<i data-lucide="film" aria-hidden="true" class="w-3 h-3 text-emerald-500 flex-shrink-0"></i>';
        const badgeHtml = isAudioOnly
          ? '<span class="px-1 py-0.5 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30 text-[9px] font-sans font-semibold uppercase tracking-wide flex-shrink-0">Audio Only</span>'
          : '';
        pill.innerHTML = `${iconHtml}<span>${escapeHtml(label)}</span>${badgeHtml}`;
        pill.title = `${isAudioOnly ? 'Audio-only track' : 'Video stream'} • Codecs: ${f.vcodec || 'none'}/${f.acodec || 'none'}`;
        pill.onclick = () => selectInspectedFormat(f, pill);
        formatsContainer.appendChild(pill);
      });
    } else {
      formatsContainer.innerHTML = '<span class="text-xs text-slate-400">Default auto best stream will be downloaded</span>';
    }
  }

  const multiContainer = document.getElementById('inspect-multi-streams');
  const multiList = document.getElementById('inspect-multi-streams-list');
  if (multiContainer && multiList) {
    if (data.has_multiple_streams && data.detected_streams && data.detected_streams.length > 1) {
      multiContainer.classList.remove('hidden');
      multiList.innerHTML = data.detected_streams.map(s => `
        <button type="button" onclick="selectDetectedStream('${encodeURIComponent(s.url).replace(/'/g, "%27")}')" class="px-2.5 py-1.5 rounded-lg text-xs font-medium bg-white dark:bg-slate-800 border border-slate-300 dark:border-slate-700 hover:border-emerald-500 hover:text-emerald-500 text-slate-800 dark:text-slate-200 text-left transition flex items-center justify-between gap-2 shadow-sm">
          <span class="truncate flex items-center space-x-1.5">
            <i data-lucide="${s.media_type === 'hls' ? 'play-circle' : 'video'}" aria-hidden="true" class="w-3.5 h-3.5 text-emerald-500 flex-shrink-0"></i>
            <span class="truncate">${escapeHtml(s.title)}</span>
          </span>
          <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300 uppercase">${escapeHtml(s.media_type)}</span>
        </button>
      `).join('');
    } else {
      multiContainer.classList.add('hidden');
      multiList.innerHTML = '';
    }
  }

  card.classList.remove('hidden');
  if (window.lucide) lucide.createIcons({ root: card });
}

function selectDetectedStream(encodedUrl) {
  const url = safeDecode(encodedUrl);
  const input = document.getElementById('input-url');
  if (input) {
    input.value = url;
    updateUrlClearButton();
  }
  showToast("Selected stream loaded into input", "info");
  inspectCurrentUrl();
}

// ================= CUSTOM FOLDER / CATEGORY MANAGEMENT & MODALS =================

let currentDeleteFolderTarget = null;
let cachedCategoriesDetails = [];

function openCreateFolderModal() {
  const input = document.getElementById('folder-modal-input');
  const counter = document.getElementById('folder-modal-counter');
  if (input) input.value = '';
  if (counter) counter.textContent = '0 / 32';
  openDialog('folder-modal');
  if (input) setTimeout(() => input.focus(), 40);
}

function closeFolderModal() {
  closeDialog('folder-modal');
}

async function handleCreateFolderSubmit(e) {
  if (e && e.preventDefault) e.preventDefault();
  const input = document.getElementById('folder-modal-input');
  const name = input?.value.trim();
  if (!name) {
    showToast("Please enter a collection folder name", "error");
    return;
  }
  if (name.length > 32) {
    showToast("Folder name cannot exceed 32 characters", "error");
    return;
  }
  const invalidRegex = /[\\/:*?"<>|]/;
  if (invalidRegex.test(name)) {
    showToast("Folder name contains invalid characters (/ \\ : * ? \" < > |)", "error");
    return;
  }

  const btn = document.getElementById('folder-modal-btn-submit');
  const origHtml = btn ? btn.innerHTML : '';
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-3.5 h-3.5 animate-spin"></i><span>Creating...</span>`;
    if (window.lucide) lucide.createIcons({ root: btn });
  }

  try {
    const res = await fetch('/api/categories', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name })
    });
    const data = await safeJson(res, {});
    if (res.ok && data.success) {
      showToast(`Created collection folder: "${data.category}"`, "success");
      closeFolderModal();
      await loadCategoriesList();
      const catSelect = document.getElementById('select-category');
      if (catSelect) {
        catSelect.value = data.category;
        saveDownloadPreferences();
      }
      if (typeof loadLibrary === "function") loadLibrary();
    } else {
      showToast(extractApiError(data, "Failed to create folder"), "error");
    }
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
      if (window.lucide) lucide.createIcons({ root: btn });
    }
  }
}

function promptCreateCategory() {
  openCreateFolderModal();
}

async function loadCategoriesList(preserveSelection = true, updatePills = true) {
  try {
    const res = await fetch('/api/categories', { cache: 'no-store' });
    if (!res.ok) return;
    const data = await safeJson(res, null);
    if (!data || !Array.isArray(data.details)) return;
    cachedCategoriesDetails = data.details;
    window.cachedCategoriesDetails = cachedCategoriesDetails;

    const select = document.getElementById('select-category');
    if (select) {
      let currentVal = preserveSelection ? select.value : '';
      if (!currentVal && preserveSelection) {
        try {
          const prefs = JSON.parse(localStorage.getItem('viddor_prefs') || '{}');
          if (prefs.category) currentVal = prefs.category;
        } catch (_) {}
      }
      let html = '<option value="">Default (Downloads Root)</option>';
      if (Array.isArray(cachedCategoriesDetails) && cachedCategoriesDetails.length > 0) {
        cachedCategoriesDetails.forEach(d => {
          const count = d.file_count || 0;
          const label = `${escapeHtml(d.name)} (${count} ${count === 1 ? 'file' : 'files'})`;
          html += `<option value="${escapeHtml(d.name)}">${label}</option>`;
        });
      }
      select.innerHTML = html;
      if (currentVal && Array.isArray(cachedCategoriesDetails) && cachedCategoriesDetails.some(d => d.name === currentVal)) {
        select.value = currentVal;
      }
    }

    if (updatePills && typeof renderCategoryPills === 'function' && typeof libraryFiles !== 'undefined' && libraryFiles.length > 0) {
      renderCategoryPills(libraryFiles);
    }
    if (typeof renderStorageCollections === 'function' && typeof latestStorageInfo !== 'undefined' && latestStorageInfo) {
      renderStorageCollections(cachedCategoriesDetails, latestStorageInfo.downloads_bytes || 0);
    }
  } catch (e) {
    console.warn("Could not load categories list:", e);
  }
}

async function openFolderManagerModal() {
  openDialog('folder-manager-modal');
  await renderFolderManagerList();
}

function closeFolderManagerModal() {
  closeDialog('folder-manager-modal');
}

async function renderFolderManagerList() {
  const listEl = document.getElementById('folder-manager-list');
  if (!listEl) return;

  listEl.innerHTML = `
    <div class="py-8 flex flex-col items-center justify-center text-slate-400">
      <i data-lucide="loader-2" aria-hidden="true" class="w-5 h-5 animate-spin mb-2"></i>
      <span class="text-xs">Loading collection folders...</span>
    </div>
  `;
  if (window.lucide) lucide.createIcons({ root: listEl });

  try {
    const res = await fetch('/api/categories', { cache: 'no-store' });
    const data = await safeJson(res, {});
    if (!res.ok) {
      throw new Error(extractApiError(data, `Server error (${res.status})`));
    }
    cachedCategoriesDetails = data.details || [];
    window.cachedCategoriesDetails = cachedCategoriesDetails;

    if (!cachedCategoriesDetails || cachedCategoriesDetails.length === 0) {
      listEl.innerHTML = `
        <div class="py-8 px-4 text-center rounded-lg border border-dashed border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/30">
          <i data-lucide="folder" aria-hidden="true" class="w-8 h-8 text-slate-400 mx-auto mb-2"></i>
          <p class="text-xs font-semibold text-slate-700 dark:text-slate-300">No Collection Folders Yet</p>
          <p class="text-[11px] text-slate-500 dark:text-slate-400 mt-1">Create subfolders to automatically route downloads into organized directories.</p>
        </div>
      `;
      if (window.lucide) lucide.createIcons({ root: listEl });
      return;
    }

    const selectVal = document.getElementById('select-category')?.value || '';

    listEl.innerHTML = cachedCategoriesDetails.map(folder => {
      const safeEncoded = encodeURIComponent(folder.name).replace(/'/g, "%27");
      const isSelected = selectVal === folder.name;
      const count = folder.file_count || 0;
      const sizeStr = folder.total_size_str || '0 B';
      const fileBadge = count === 0
        ? `<span class="text-[10px] text-slate-400 font-medium">Empty folder</span>`
        : `<span class="text-[10px] text-slate-500 dark:text-slate-400 font-medium">${count} ${count === 1 ? 'file' : 'files'} &bull; ${escapeHtml(sizeStr)}</span>`;

      return `
        <div class="p-2.5 rounded-lg border ${isSelected ? 'border-emerald-500/50 bg-emerald-50/40 dark:bg-emerald-950/20' : 'border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40'} flex items-center justify-between transition hover:border-slate-300 dark:hover:border-slate-700">
          <div class="flex items-center space-x-2.5 min-w-0 pr-2">
            <div class="w-7 h-7 rounded bg-emerald-100 dark:bg-emerald-900/40 text-emerald-600 dark:text-emerald-400 flex items-center justify-center flex-shrink-0">
              <i data-lucide="folder" aria-hidden="true" class="w-3.5 h-3.5"></i>
            </div>
            <div class="min-w-0">
              <div class="text-xs font-semibold text-slate-800 dark:text-white truncate flex items-center space-x-1.5">
                <span>${escapeHtml(folder.name)}</span>
                ${isSelected ? '<span class="text-[9px] px-1.5 py-0.2 rounded font-bold uppercase tracking-wider bg-emerald-500 text-white">Active</span>' : ''}
              </div>
              <div class="mt-0.5 truncate">${fileBadge}</div>
            </div>
          </div>
          <div class="flex items-center space-x-1.5 flex-shrink-0">
            <button type="button" onclick="selectFolderFromManager('${safeEncoded}')" class="px-2.5 py-1 rounded text-[11px] font-medium ${isSelected ? 'bg-emerald-600 text-white' : 'bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-200 hover:bg-emerald-600 hover:text-white'} transition" title="Select this folder for current download">
              ${isSelected ? 'Selected' : 'Select'}
            </button>
            <button type="button" onclick="promptDeleteFolder('${safeEncoded}')" aria-label="Delete folder ${escapeHtml(folder.name)}" class="p-1.5 rounded text-rose-500 hover:bg-rose-100 dark:hover:bg-rose-950/50 transition" title="Delete folder">
              <i data-lucide="trash-2" aria-hidden="true" class="w-3.5 h-3.5"></i>
            </button>
          </div>
        </div>
      `;
    }).join('');

    if (window.lucide) lucide.createIcons({ root: listEl });
  } catch (err) {
    listEl.innerHTML = `
      <div class="py-4 text-center text-xs text-rose-500 font-medium">
        Failed to load collection folders: ${escapeHtml(err.message)}
      </div>
    `;
  }
}

function selectFolderFromManager(encodedOrRaw) {
  const folderName = safeDecode(encodedOrRaw);
  const select = document.getElementById('select-category');
  if (select) {
    select.value = folderName;
    saveDownloadPreferences();
  }
  closeFolderManagerModal();
  showToast(`Selected collection folder: "${folderName}"`, "info");
}

async function promptDeleteFolder(encodedOrRaw) {
  const folderName = safeDecode(encodedOrRaw);
  try {
    const res = await fetch('/api/categories/' + encodeURIComponent(folderName));
    if (!res.ok) {
      const errPayload = await safeJson(res, {});
      showToast(extractApiError(errPayload, "Folder not found or already deleted"), "error");
      await renderFolderManagerList();
      await loadCategoriesList();
      return;
    }
    const data = await safeJson(res, {});
    const files = data.files || [];

    if (files.length === 0) {
      const confirmed = await showConfirm({
        title: 'Delete Empty Folder',
        message: `Delete empty collection folder "${folderName}" from disk?`,
        okText: 'Delete Folder',
        okColor: 'rose',
        danger: true
      });
      if (!confirmed) return;

      const delRes = await fetch('/api/categories/' + encodeURIComponent(folderName), { method: 'DELETE' });
      const delData = await safeJson(delRes, {});
      if (delRes.ok) {
        showToast(`Folder "${folderName}" deleted`, "success");
        await renderFolderManagerList();
        await loadCategoriesList();
        if (typeof loadLibrary === "function") loadLibrary();
      } else {
        showToast(extractApiError(delData, "Failed to delete folder"), "error");
      }
      return;
    }

    currentDeleteFolderTarget = folderName;
    const msgEl = document.getElementById('folder-delete-message');
    const countEl = document.getElementById('folder-delete-count');
    const listEl = document.getElementById('folder-delete-file-list');

    if (countEl) countEl.textContent = files.length;
    if (msgEl) {
      msgEl.textContent = `Folder "${folderName}" contains ${files.length} file(s). Deleting this folder will permanently remove all files inside it:`;
    }

    if (listEl) {
      listEl.innerHTML = files.map(f => `
        <div class="px-3 py-1.5 flex items-center justify-between text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800/40">
          <div class="flex items-center space-x-2 min-w-0 pr-3">
            <i data-lucide="file-video" aria-hidden="true" class="w-3.5 h-3.5 text-slate-400 flex-shrink-0"></i>
            <span class="truncate font-mono text-[11px]">${escapeHtml(f.name)}</span>
          </div>
          <span class="text-[11px] font-mono text-slate-400 flex-shrink-0">${escapeHtml(f.size_str)}</span>
        </div>
      `).join('');
    }

    openDialog('folder-delete-modal');
  } catch (err) {
    showToast("Error inspecting folder: " + err.message, "error");
  }
}

function closeFolderDeleteModal() {
  currentDeleteFolderTarget = null;
  closeDialog('folder-delete-modal');
}

async function executeDeleteFolderConfirmed() {
  if (!currentDeleteFolderTarget) return;
  const folderName = currentDeleteFolderTarget;
  const btn = document.getElementById('folder-delete-confirm-btn');
  const origHtml = btn ? btn.innerHTML : '';
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-3.5 h-3.5 animate-spin"></i><span>Deleting...</span>`;
    if (window.lucide) lucide.createIcons({ root: btn });
  }

  try {
    const res = await fetch(`/api/categories/${encodeURIComponent(folderName)}?force=true`, {
      method: 'DELETE'
    });
    const data = await safeJson(res, {});
    if (res.ok && data.success) {
      showToast(`Deleted folder "${folderName}" and all contents (${data.deleted_count} files)`, "success");
      closeFolderDeleteModal();
      await renderFolderManagerList();
      await loadCategoriesList();
      if (typeof loadLibrary === "function") loadLibrary();
    } else {
      showToast(extractApiError(data, "Failed to delete folder"), "error");
    }
  } catch (err) {
    showToast("Delete failed: " + err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
      if (window.lucide) lucide.createIcons({ root: btn });
    }
  }
}

function selectInspectedFormat(f, btnElement) {
  const qualitySelect = document.getElementById('select-quality');
  const formatSelect = document.getElementById('select-format');

  let height = null;
  if (f.height) {
    height = parseInt(f.height);
  } else if (f.resolution) {
    if (f.resolution.includes('x')) {
      const parts = f.resolution.split('x');
      height = parseInt(parts[1]);
    } else if (f.resolution.includes('p')) {
      height = parseInt(f.resolution.replace('p', ''));
    }
  }

  const isAudioOnly = (!f.vcodec || f.vcodec === 'none') && f.acodec && f.acodec !== 'none';

  if (isAudioOnly) {
    if (qualitySelect) {
      qualitySelect.value = (f.ext === 'm4a' || f.ext === 'aac') ? 'audio-m4a' : 'audio-mp3';
      onQualityChanged();
    }
  } else if (height && !isNaN(height)) {
    if (qualitySelect) {
      const hStr = height.toString();
      let exists = false;
      for (let opt of qualitySelect.options) {
        if (opt.value === hStr) {
          exists = true;
          break;
        }
      }
      if (!exists) {
        const newOpt = document.createElement('option');
        newOpt.value = hStr;
        newOpt.textContent = `${height}p`;
        let inserted = false;
        for (let i = 0; i < qualitySelect.options.length; i++) {
          const val = parseInt(qualitySelect.options[i].value);
          if (!isNaN(val) && val < height) {
            qualitySelect.insertBefore(newOpt, qualitySelect.options[i]);
            inserted = true;
            break;
          }
        }
        if (!inserted) {
          qualitySelect.appendChild(newOpt);
        }
      }
      qualitySelect.value = hStr;
      onQualityChanged();
    }
  } else {
    if (qualitySelect) {
      qualitySelect.value = 'best';
      onQualityChanged();
    }
  }

  if (formatSelect && f.ext) {
    const extLower = f.ext.toLowerCase();
    for (let opt of formatSelect.options) {
      if (opt.value.toLowerCase() === extLower) {
        formatSelect.value = opt.value;
        break;
      }
    }
  }

  const allPills = document.querySelectorAll('#inspect-formats-pills button');
  allPills.forEach(p => {
    p.classList.remove('border-emerald-500', 'bg-emerald-500/15', 'dark:bg-emerald-500/25', 'text-emerald-700', 'dark:text-emerald-300', 'ring-1', 'ring-emerald-500');
    p.classList.add('border-slate-300', 'dark:border-slate-700', 'text-slate-700', 'dark:text-slate-300');
  });

  if (btnElement) {
    btnElement.classList.remove('border-slate-300', 'dark:border-slate-700', 'text-slate-700', 'dark:text-slate-300');
    btnElement.classList.add('border-emerald-500', 'bg-emerald-500/15', 'dark:bg-emerald-500/25', 'text-emerald-700', 'dark:text-emerald-300', 'ring-1', 'ring-emerald-500');
  }

  const extUpper = (f.ext || 'mp4').toUpperCase();
  const resLabel = height ? `${height}p` : (f.resolution || extUpper);
  showToast(`Preselected ${resLabel} (${extUpper})`, "info");
}

function closeInspectionCard() {
  const card = document.getElementById('container-inspection');
  if (card) card.classList.add('hidden');
}

// ================= BOOKMARKLET & DEEP-LINK INGESTION =================

function buildBookmarkletCode(origin) {
  return `javascript:(function(){try{var p=window.location.href;var perf=(window.performance&&performance.getEntriesByType)?performance.getEntriesByType('resource').map(function(e){return e.name}).filter(Boolean):[];var v=document.querySelector('video source[src]')||document.querySelector('video[src]')||document.querySelector('iframe[src*="embed"], iframe[src*="player"], iframe[src*="stream"], iframe[src*="vidnest"], iframe[src*="vidfast"], iframe[src*="vidcore"], iframe[src*="vidsrc"], iframe[src*="megacloud"], iframe[src*="rabbitstream"], iframe[src*="filemoon"], iframe[src*="mediadelivery"], iframe[src*="bunny"], iframe[src*="wistia"], iframe[src*="vimeo"], iframe[src*="mux"], iframe[src*="loom"]');var s=v?(v.currentSrc||v.src||v.getAttribute('src')):'';if(!s||!/^https?:\\/\\//i.test(s)){var ms=perf.filter(function(u){return /^https?:\\/\\//i.test(u)&&/\\.(m3u8|mpd|mp4|mkv|webm)(\\?|$)/i.test(u)&&!/\\/(a\\d+\\.m3u8|audio\\/|ads?\\/|telemetry|beacon|preview|thumb|intro)/i.test(u)&&!/\\.m4s(\\?|$)/i.test(u)});ms.sort(function(a,b){var score=function(u){var sc=/\\.(m3u8|mpd)(\\?|$)/i.test(u)?20:10;if(/master|playlist|index/i.test(u))sc+=5;return sc};return score(b)-score(a)});if(ms.length)s=ms[0];}var t=(s&&/^https?:\\/\\//i.test(s))?s:p;var r=(t!==p)?'&ref='+encodeURIComponent(p):'';var isSub=function(u){return u&&/^https?:\\/\\//i.test(u)&&(/\\.(vtt|srt)(\\?|&|$)/i.test(u)||/[?&](format|ext|type)=(vtt|srt)\\b/i.test(u)||/\\/wyzie(\\/[A-Za-z0-9_-]{20,}|\\?[^#]*\\bid=)/i.test(u))&&!/\\/(thumbs?|thumbnails?|sprites?|storyboards?|previews?)\\//i.test(u)&&!/(^|\\/)(thumbs?|thumbnails?|sprites?|storyboards?|bif|seek|preview)(?:[-_.]\\w*)?\\.(vtt|srt)(\\?|&|$)/i.test(u)};var trks=Array.from(document.querySelectorAll('video track[src]')).map(function(k){return k.src}).concat(perf).filter(isSub);trks=Array.from(new Set(trks));var sc=function(u){var en=/(^|\\/|[-_?&=])(eng|en|en[-_]us|en[-_]gb|english)(\\.|\\/|[-_?&=$]|$)/i.test(u)?10:0;var direct=/\\.(vtt|srt)(\\?|&|$)|\\/wyzie\\/[A-Za-z0-9_-]{20,}/i.test(u)?4:0;var vtt=/\\.vtt(\\?|&|$)|[?&](format|ext|type)=vtt\\b/i.test(u)?1:0;return en+direct+vtt};trks.sort(function(a,b){return sc(b)-sc(a)});var tEl=document.querySelector('h1')||document.querySelector('[aria-label*="Video Player"]');var tStr=tEl?(tEl.innerText||tEl.getAttribute('aria-label')||''):document.title;tStr=tStr.replace(/^Video Player\\s*-\\s*/i,'').replace(/\\s*-\\s*(?:Cineby|VidNest|VidFast|VidCore).*$/i,'').trim();var titQ=tStr?'&title='+encodeURIComponent(tStr.slice(0,120)):'';var dest='${origin}/?url='+encodeURIComponent(t)+r+titQ;for(var i=0;i<Math.min(trks.length,4);i++){var part='&sub='+encodeURIComponent(trks[i]);if(dest.length+part.length<=3800)dest+=part;}window.open(dest,'_blank');}catch(e){window.open('${origin}/?url='+encodeURIComponent(window.location.href),'_blank');}})();`;
}

function openBookmarkletModal() {
  const btn = document.getElementById('bookmarklet-button');
  if (btn) {
    btn.setAttribute('href', buildBookmarkletCode(window.location.origin));
  }
  openDialog('bookmarklet-modal');
}

function closeBookmarkletModal() {
  closeDialog('bookmarklet-modal');
}

async function copyToClipboard(text, successMsg = "Copied to clipboard!") {
  let copied = false;
  if (navigator.clipboard && (window.isSecureContext || window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1')) {
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
    } catch (_) {}
  }
  if (!copied) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.top = "-9999px";
      ta.style.left = "-9999px";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      ta.setSelectionRange(0, ta.value.length);
      copied = document.execCommand("copy");
      document.body.removeChild(ta);
    } catch (_) {}
  }
  if (copied) {
    showToast(successMsg, "success");
  } else {
    try {
      window.prompt("Press Ctrl+C to copy:", text);
    } catch (_) {
      showToast("Copy failed: " + text, "error");
    }
  }
  return copied;
}

function openUserscriptDirect(event) {
  if (event) event.preventDefault();
  const url = `${window.location.origin}/viddor-sniffer.user.js?t=${Date.now()}`;
  window.open(url, '_blank');
}

async function copyUserscriptCode() {
  try {
    const res = await fetch(`/viddor-sniffer.user.js?t=${Date.now()}`);
    if (!res.ok) throw new Error("Could not load script");
    const code = await res.text();
    await copyToClipboard(code, "Full userscript copied! Paste into Tampermonkey and save (Ctrl+S).");
  } catch (e) {
    showToast("Failed to fetch script code: " + e.message, "error");
  }
}

async function copyUserscriptUrl() {
  const origin = window.location.origin;
  const scriptUrl = `${origin}/viddor-sniffer.user.js`;
  await copyToClipboard(scriptUrl, "Userscript URL copied to clipboard");
}

async function copyBookmarkletCode() {
  const code = buildBookmarkletCode(window.location.origin);
  await copyToClipboard(code, "Bookmarklet JavaScript copied to clipboard");
}

function handleDeepLinkQuery() {
  // URLSearchParams.get() / getAll() already percent-decode values once; never double-decode!
  const params = new URLSearchParams(window.location.search);
  const targetUrl = params.get('url') || params.get('download');
  const refUrl = params.get('ref') || params.get('referer');
  const repeatedSubs = params.getAll('sub').map(s => s.trim()).filter(s => /^https?:\/\//i.test(s));
  const legacySubsRaw = params.get('subs') || params.get('subtitles') || '';
  const legacySubs = legacySubsRaw
    ? legacySubsRaw.split(/,(?=\s*https?:\/\/)/i).map(s => s.trim()).filter(s => /^https?:\/\//i.test(s))
    : [];
  const subList = Array.from(new Set(repeatedSubs.concat(legacySubs)));
  const titleUrl = params.get('title');

  if (refUrl) {
    const inputReferer = document.getElementById('input-referer');
    if (inputReferer) inputReferer.value = refUrl.trim();
  }
  const cleanSubs = subList.join(', ');
  if (cleanSubs) {
    const inputSubs = document.getElementById('input-subtitles');
    if (inputSubs) inputSubs.value = cleanSubs;
    const chkSub = document.getElementById('check-subtitles');
    if (chkSub) chkSub.checked = true;
  }
  if (titleUrl) {
    const inputTitle = document.getElementById('input-custom-title');
    if (inputTitle) inputTitle.value = titleUrl.trim();
  }

  if (refUrl || cleanSubs || titleUrl) {
    const adv = document.getElementById('details-advanced');
    if (adv) adv.open = true;
    updateAdvancedBadge();
  }

  if (targetUrl) {
    switchTab('downloader');
    const input = document.getElementById('input-url');
    if (input) {
      input.value = targetUrl.trim();
      updateUrlClearButton();
      showToast("Link ingested from browser sniffer", "info");

      try {
        const cleanUrl = window.location.pathname + window.location.hash;
        window.history.replaceState({}, document.title, cleanUrl);
      } catch (e) {
        console.warn("Could not clean url query param:", e);
      }

      setTimeout(() => {
        inspectCurrentUrl();
      }, 350);
    }
  }
}

// ================= IN-APP SETTINGS MODAL =================
window.viddorAppSettings = { max_concurrent: 3, speed_limit: "", default_quality: "best", default_category: "", autoplay_next: true };

async function loadAppSettings() {
  try {
    const res = await fetch('/api/settings', { cache: 'no-store' });
    if (!res.ok) return;
    const data = await safeJson(res, {});
    if (data && data.settings) {
      window.viddorAppSettings = data.settings;
    }
    const verEl = document.getElementById('settings-ytdlp-version');
    if (verEl && data.ytdlp_version) verEl.textContent = `yt-dlp ${data.ytdlp_version}`;
    const authEl = document.getElementById('settings-auth-badge');
    if (authEl) {
      authEl.textContent = data.auth_enabled ? 'Auth: On' : 'Auth: Off';
      authEl.className = data.auth_enabled
        ? 'text-[10px] font-mono px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30'
        : 'text-[10px] font-mono px-2 py-0.5 rounded bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300';
    }
  } catch (_) {}
}

async function openSettingsModal() {
  await loadAppSettings();
  const s = window.viddorAppSettings || {};
  const mc = document.getElementById('settings-max-concurrent');
  const sl = document.getElementById('settings-speed-limit');
  const dq = document.getElementById('settings-default-quality');
  const dc = document.getElementById('settings-default-category');
  const ap = document.getElementById('settings-autoplay-next');
  if (mc) mc.value = s.max_concurrent || 3;
  if (sl) sl.value = s.speed_limit || '';
  if (dq) dq.value = s.default_quality || 'best';
  if (dc) dc.value = s.default_category || '';
  if (ap) ap.checked = s.autoplay_next !== false;
  openDialog('settings-modal');
}

function closeSettingsModal() {
  closeDialog('settings-modal');
}

async function saveAppSettingsSubmit(e) {
  if (e && e.preventDefault) e.preventDefault();
  const payload = {
    max_concurrent: Math.max(1, Math.min(8, parseInt(document.getElementById('settings-max-concurrent')?.value || '3', 10) || 3)),
    speed_limit: (document.getElementById('settings-speed-limit')?.value || '').trim(),
    default_quality: (document.getElementById('settings-default-quality')?.value || 'best').trim(),
    default_category: (document.getElementById('settings-default-category')?.value || '').trim(),
    autoplay_next: Boolean(document.getElementById('settings-autoplay-next')?.checked)
  };
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await safeJson(res, {});
    if (res.ok && data.success) {
      window.viddorAppSettings = data.settings;
      closeSettingsModal();
      showToast("Settings saved!", "success");
    } else {
      showToast(extractApiError(data, "Could not save settings"), "error");
    }
  } catch (err) {
    showToast("Settings save error: " + (err.message || err), "error");
  }
}

// ================= INITIALIZATION =================

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  onQualityChanged();
  loadDownloadPreferences();
  loadAppSettings();
  initDialogLightDismissFallback();

  // Native <dialog> close event cleanup hooks (covers Esc dismissal automatically)
  const confirmModal = document.getElementById('confirm-modal');
  if (confirmModal) {
    confirmModal.addEventListener('close', () => finalizeConfirmResolution(false));
  }
  const folderDeleteModal = document.getElementById('folder-delete-modal');
  if (folderDeleteModal) {
    folderDeleteModal.addEventListener('close', () => { currentDeleteFolderTarget = null; });
  }
  const folderModal = document.getElementById('folder-modal');
  if (folderModal) {
    folderModal.addEventListener('close', () => {
      const counter = document.getElementById('folder-modal-counter');
      if (counter) counter.textContent = '0 / 32';
    });
  }

  // Cookies dropzone drag & drop support
  const dropzone = document.getElementById('cookies-dropzone');
  if (dropzone) {
    ['dragenter', 'dragover'].forEach(ev => {
      dropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropzone.classList.add('border-emerald-500', 'bg-emerald-50/40', 'dark:bg-emerald-950/20');
      });
    });
    ['dragleave', 'drop'].forEach(ev => {
      dropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropzone.classList.remove('border-emerald-500', 'bg-emerald-50/40', 'dark:bg-emerald-950/20');
      });
    });
    dropzone.addEventListener('drop', (e) => {
      const file = e.dataTransfer?.files?.[0];
      if (file) uploadCookieFile(file);
    });
  }

  initTerminalWebSocket();
  initStatusWebSocket();
  loadCookiesStatus();
  if (typeof loadLibrary === 'function') loadLibrary();
  if (typeof loadStorage === 'function') loadStorage();
  loadCategoriesList();

  // Horizontal mouse-wheel scrolling on hidden-scrollbar pill bars
  ['library-category-bar', 'queue-filter-bar'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener('wheel', (e) => {
      if (Math.abs(e.deltaY) > Math.abs(e.deltaX) && el.scrollWidth > el.clientWidth) {
        e.preventDefault();
        el.scrollLeft += e.deltaY;
      }
    }, { passive: false });
  });

  // Restore active tab from URL hash if present
  const initialHash = window.location.hash.replace('#', '');
  if (initialHash && TAB_TITLES[initialHash]) {
    switchTab(initialHash, false);
  } else {
    updateGlobalTitleBadge();
  }
  window.addEventListener('hashchange', () => {
    const h = window.location.hash.replace('#', '');
    if (h && TAB_TITLES[h] && h !== activeTabName) {
      switchTab(h, false);
    }
  });

  handleDeepLinkQuery();

  const inputUrl = document.getElementById('input-url');
  if (inputUrl) {
    inputUrl.addEventListener('input', () => {
      updateUrlClearButton();
      if (currentInspectionData && inputUrl.value.trim() !== currentInspectionData.url) {
        closeInspectionCard();
      }
    });
    inputUrl.addEventListener('paste', (e) => {
      const pasted = e.clipboardData?.getData('text');
      if (pasted && handlePastedTextIntoSingle(pasted)) {
        e.preventDefault();
      }
    });
    updateUrlClearButton();
  }

  updateAdvancedBadge();
  if (typeof loadStorage === 'function') {
    setInterval(loadStorage, 30000);
  }
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      if (typeof ensureStatusWebSocket === 'function') ensureStatusWebSocket();
      if (typeof ensureTerminalWebSocket === 'function') ensureTerminalWebSocket();
      if (typeof loadQueue === 'function') loadQueue();
    }
  });
});
