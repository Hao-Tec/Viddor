// Viddor Download Queue & Real-time Task Manager

let statusWs = null;
let statusWsReconnectTimer = null;
let statusWsRetryDelay = 2000;
let statusWsHasConnectedOnce = false;
let currentJobs = [];
let selectedQueueFilter = 'all';
let lastQueueSignature = '';
let lastActiveStripSignature = '';
let lastCompletedCount = -1;

function initStatusWebSocket() {
  if (statusWsReconnectTimer) {
    clearTimeout(statusWsReconnectTimer);
    statusWsReconnectTimer = null;
  }
  if (statusWs && (statusWs.readyState === WebSocket.OPEN || statusWs.readyState === WebSocket.CONNECTING)) {
    return;
  }

  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${protocol}//${window.location.host}/ws/status`;

  const socket = new WebSocket(wsUrl);
  statusWs = socket;

  socket.onopen = () => {
    const isReconnect = statusWsHasConnectedOnce;
    statusWsHasConnectedOnce = true;
    statusWsRetryDelay = 2000;
    if (isReconnect) {
      loadQueue();
    }
  };

  socket.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      if (data.type === "queue_update" && Array.isArray(data.jobs)) {
        currentJobs = data.jobs;
        renderQueue(currentJobs);
        renderDownloaderActiveStrip(currentJobs);

        // Auto-refresh downloads library when a job completes
        const completedCount = currentJobs.filter(j => j.status === "completed").length;
        if (lastCompletedCount !== -1 && completedCount > lastCompletedCount) {
          if (typeof loadLibrary === "function") {
            loadLibrary(false);
          }
          if (typeof loadStorage === "function") {
            loadStorage();
          }
        }
        lastCompletedCount = completedCount;
      }
    } catch (e) {
      console.error("Status WS error:", e);
    }
  };

  socket.onerror = () => {
    try {
      socket.close();
    } catch (_) {}
  };

  socket.onclose = () => {
    if (statusWs === socket) {
      statusWs = null;
    }
    if (statusWsReconnectTimer) {
      clearTimeout(statusWsReconnectTimer);
    }
    const delay = statusWsRetryDelay;
    statusWsRetryDelay = Math.min(15000, Math.round(statusWsRetryDelay * 1.5));
    statusWsReconnectTimer = setTimeout(initStatusWebSocket, delay);
  };
}

function ensureStatusWebSocket() {
  if (!statusWs || (statusWs.readyState !== WebSocket.OPEN && statusWs.readyState !== WebSocket.CONNECTING)) {
    initStatusWebSocket();
  }
}
window.ensureStatusWebSocket = ensureStatusWebSocket;

// Direct synchronous load on page reload / tab switch to avoid empty queue flash
async function loadQueue() {
  try {
    const res = await fetch('/api/queue', { cache: 'no-store' });
    if (!res.ok) return;
    const data = typeof safeJson === 'function' ? await safeJson(res, null) : await res.json().catch(() => null);
    if (data && Array.isArray(data.jobs)) {
      currentJobs = data.jobs;
      renderQueue(currentJobs);
      renderDownloaderActiveStrip(currentJobs);
    }
  } catch (e) {
    console.error("Failed to load queue:", e);
  }
}

function resolveJobPlayPath(job) {
  if (job.relative_path) return job.relative_path;
  const cat = job.request_params && job.request_params.category ? job.request_params.category.trim() : '';
  const baseName = job.filename || (job.part_filepath ? job.part_filepath.replace(/\.part$/, '') : '');
  if (!baseName) return '';
  if (baseName.includes('/')) return baseName;
  return cat ? `${cat}/${baseName}` : baseName;
}

function sortQueueJobs(jobs) {
  const priority = { downloading: 0, merging: 0, queued: 1, paused: 2, failed: 3, completed: 4, cancelled: 5 };
  return [...jobs].sort((a, b) => {
    const pa = priority[a.status] ?? 9;
    const pb = priority[b.status] ?? 9;
    if (pa !== pb) return pa - pb;
    return (b.created_at || '').localeCompare(a.created_at || '');
  });
}

function setQueueFilter(filter) {
  selectedQueueFilter = filter || 'all';
  lastQueueSignature = '';
  renderQueue(currentJobs);
}

function filterJobsByStatus(jobs, filter) {
  if (filter === 'active') return jobs.filter(j => j.status === 'downloading' || j.status === 'merging' || j.status === 'queued');
  if (filter === 'paused') return jobs.filter(j => j.status === 'paused');
  if (filter === 'failed') return jobs.filter(j => j.status === 'failed' || j.status === 'cancelled');
  if (filter === 'completed') return jobs.filter(j => j.status === 'completed');
  return jobs;
}

function renderQueueFilterBar(jobs) {
  const bar = document.getElementById('queue-filter-bar');
  const btnPauseAll = document.getElementById('btn-pause-all');
  const btnResumeAll = document.getElementById('btn-resume-all');
  const btnRetryFailed = document.getElementById('btn-retry-failed');

  const activeCount = jobs.filter(j => j.status === 'downloading' || j.status === 'merging' || j.status === 'queued').length;
  const pausedCount = jobs.filter(j => j.status === 'paused').length;
  const failedCount = jobs.filter(j => j.status === 'failed' || j.status === 'cancelled').length;
  const completedCount = jobs.filter(j => j.status === 'completed').length;

  if (btnPauseAll) btnPauseAll.classList.toggle('hidden', activeCount === 0);
  if (btnResumeAll) btnResumeAll.classList.toggle('hidden', pausedCount === 0);
  if (btnRetryFailed) btnRetryFailed.classList.toggle('hidden', jobs.filter(j => j.status === 'failed').length === 0);

  if (!bar) return;
  if (jobs.length === 0) {
    bar.classList.add('hidden');
    bar.innerHTML = '';
    return;
  }

  bar.classList.remove('hidden');
  const pills = [
    { id: 'all', label: `All (${jobs.length})` },
    { id: 'active', label: `Active (${activeCount})` },
    { id: 'paused', label: `Paused (${pausedCount})` },
    { id: 'failed', label: `Failed (${failedCount})` },
    { id: 'completed', label: `Completed (${completedCount})` }
  ];

  bar.innerHTML = pills.map(p => {
    const isAct = selectedQueueFilter === p.id;
    return `
      <button type="button" onclick="setQueueFilter('${p.id}')" class="px-3 py-1 rounded-full text-xs font-semibold transition whitespace-nowrap ${
        isAct
          ? 'bg-emerald-600 text-white shadow-sm'
          : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
      }">
        ${p.label}
      </button>
    `;
  }).join('');
}

function renderDownloaderActiveStrip(jobs) {
  const strip = document.getElementById('downloader-active-strip');
  if (!strip) return;

  const esc = typeof escapeHtml === 'function' ? escapeHtml : (s => String(s || ''));
  const liveJobs = sortQueueJobs(jobs).filter(j => j.status === 'downloading' || j.status === 'merging' || j.status === 'queued' || j.status === 'paused');

  if (liveJobs.length === 0) {
    lastActiveStripSignature = '';
    strip.classList.add('hidden');
    strip.innerHTML = '';
    return;
  }

  strip.classList.remove('hidden');
  const topJobs = liveJobs.slice(0, 3);
  const extraCount = liveJobs.length - topJobs.length;
  const stripSig = `${liveJobs.length}|` + topJobs.map(j => `${j.id}:${j.status}`).join('|');

  if (stripSig === lastActiveStripSignature) {
    let allUpdated = true;
    for (const job of topJobs) {
      const row = strip.querySelector(`[data-strip-job="${job.id}"]`);
      if (!row) {
        allUpdated = false;
        break;
      }
      const progress = Math.min(100, Math.max(0, job.progress || 0));
      const isPaused = job.status === 'paused';
      const isDownloading = job.status === 'downloading';
      const isMerging = job.status === 'merging';
      const titleEl = row.querySelector('[data-strip-title]');
      const metaEl = row.querySelector('[data-strip-meta]');
      const barEl = row.querySelector('[data-strip-progress]');
      if (titleEl) titleEl.textContent = job.title || job.url;
      if (metaEl) {
        if (isPaused) {
          metaEl.textContent = `${progress.toFixed(1)}% • Paused`;
        } else if (isMerging) {
          metaEl.textContent = `${progress.toFixed(1)}% • ${job.eta || 'Finalizing...'}`;
        } else {
          const etaPart = isDownloading && job.eta ? ` • ETA ${job.eta}` : '';
          metaEl.textContent = `${progress.toFixed(1)}% • ${job.speed || '--'}${etaPart}`;
        }
      }
      if (barEl) barEl.style.width = `${progress}%`;
    }
    if (allUpdated) return;
  }

  lastActiveStripSignature = stripSig;

  strip.innerHTML = `
    <div class="flex items-center justify-between gap-2 pb-1">
      <div class="flex items-center space-x-2">
        <span class="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
        <span class="text-xs font-semibold text-slate-800 dark:text-slate-200">Active Transfers (${liveJobs.length})</span>
      </div>
      <button type="button" onclick="switchTab('queue')" class="text-xs font-semibold text-emerald-600 dark:text-emerald-400 hover:underline flex items-center space-x-1">
        <span>Open Queue</span>
        ${extraCount > 0 ? `<span class="text-[10px] font-mono">(+${extraCount} more)</span>` : ''}
      </button>
    </div>
    <div class="space-y-2">
      ${topJobs.map(job => {
        const progress = Math.min(100, Math.max(0, job.progress || 0));
        const isPaused = job.status === 'paused';
        const isDownloading = job.status === 'downloading';
        const isMerging = job.status === 'merging';
        const title = esc(job.title || job.url);
        const metaText = isPaused
          ? `${progress.toFixed(1)}% &bull; Paused`
          : isMerging
            ? `${progress.toFixed(1)}% &bull; ${esc(job.eta || 'Finalizing...')}`
            : `${progress.toFixed(1)}% &bull; ${esc(job.speed || '--')}${isDownloading && job.eta ? ` &bull; ETA ${esc(job.eta)}` : ''}`;
        return `
          <div data-strip-job="${esc(job.id)}" class="p-2.5 rounded-lg bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 flex items-center justify-between gap-3">
            <div class="flex-1 min-w-0">
              <div class="flex items-center justify-between gap-2 text-xs">
                <span data-strip-title class="font-medium text-slate-900 dark:text-white truncate">${title}</span>
                <span data-strip-meta class="text-[11px] font-mono text-slate-500 dark:text-slate-400 flex-shrink-0">
                  ${metaText}
                </span>
              </div>
              <div class="w-full bg-slate-200 dark:bg-slate-700 rounded-full h-1.5 mt-1.5 overflow-hidden">
                <div data-strip-progress class="${isPaused ? 'bg-amber-500' : (isMerging ? 'bg-indigo-500 animate-pulse' : 'bg-emerald-500')} h-1.5 rounded-full transition-all duration-200" style="width: ${progress}%"></div>
              </div>
            </div>
            <div class="flex items-center space-x-1 flex-shrink-0">
              ${isDownloading ? `
                <button type="button" onclick="pauseJob('${job.id}')" aria-label="Pause download" title="Pause" class="p-1.5 rounded bg-slate-200 dark:bg-slate-700 hover:bg-amber-100 dark:hover:bg-amber-900/40 text-slate-600 dark:text-slate-300 hover:text-amber-600 transition">
                  <i data-lucide="pause" aria-hidden="true" class="w-3.5 h-3.5"></i>
                </button>
              ` : isPaused ? `
                <button type="button" onclick="resumeJob('${job.id}')" aria-label="Resume download" title="Resume" class="p-1.5 rounded bg-slate-200 dark:bg-slate-700 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 text-slate-600 dark:text-slate-300 hover:text-emerald-600 transition">
                  <i data-lucide="play" aria-hidden="true" class="w-3.5 h-3.5"></i>
                </button>
              ` : ''}
              <button type="button" onclick="cancelJob('${job.id}')" aria-label="Cancel download" title="Cancel" class="p-1.5 rounded bg-slate-200 dark:bg-slate-700 hover:bg-rose-100 dark:hover:bg-rose-900/40 text-slate-600 dark:text-slate-300 hover:text-rose-600 transition">
                <i data-lucide="x" aria-hidden="true" class="w-3.5 h-3.5"></i>
              </button>
            </div>
          </div>
        `;
      }).join('')}
    </div>
  `;

  if (window.lucide) lucide.createIcons({ root: strip });
}

function updateQueueDomInPlace(sortedFilteredJobs) {
  let updated = true;
  for (const job of sortedFilteredJobs) {
    const card = document.querySelector(`[data-job-card="${job.id}"]`);
    if (!card) {
      updated = false;
      break;
    }
    const progress = Math.min(100, Math.max(0, job.progress || 0));
    const titleEl = card.querySelector('[data-job-title]');
    const progBar = card.querySelector('[data-job-progress]');
    const pctEl = card.querySelector('[data-job-pct]');
    const sizeEl = card.querySelector('[data-job-size]');
    const spdEl = card.querySelector('[data-job-speed]');
    const etaEl = card.querySelector('[data-job-eta]');

    if (titleEl && job.title) {
      titleEl.textContent = job.title;
      titleEl.title = job.title;
    }
    if (progBar) progBar.style.width = `${progress}%`;
    if (pctEl) pctEl.textContent = `${progress.toFixed(1)}%`;
    if (sizeEl) {
      sizeEl.textContent = job.total_bytes_str && job.total_bytes_str !== '--' ? `of ${job.total_bytes_str}` : '';
    }
    if (spdEl) spdEl.textContent = job.status === 'merging' ? '' : (job.speed || '');
    if (etaEl) {
      if (job.status === 'merging') {
        etaEl.textContent = job.eta || 'Finalizing...';
      } else {
        etaEl.textContent = job.eta ? `ETA: ${job.eta}` : '';
      }
    }
  }
  return updated;
}

function renderQueue(jobs) {
  const container = document.getElementById("queue-list");
  const emptyState = document.getElementById("queue-empty");
  const noMatches = document.getElementById("queue-no-matches");
  const badge = document.getElementById("badge-queue-count");

  const activeJobs = jobs.filter(j => j.status === "downloading" || j.status === "queued" || j.status === "merging" || j.status === "paused");
  const mobileBadge = document.getElementById("badge-mobile-queue");
  if (badge) {
    if (activeJobs.length > 0) {
      badge.textContent = activeJobs.length;
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }
  if (mobileBadge) {
    mobileBadge.classList.toggle("hidden", activeJobs.length === 0);
  }
  if (typeof updateGlobalTitleBadge === "function") {
    updateGlobalTitleBadge(activeJobs.length);
  }

  renderQueueFilterBar(jobs);

  if (!container) return;

  if (jobs.length === 0) {
    lastQueueSignature = '';
    container.innerHTML = "";
    if (noMatches) noMatches.classList.add("hidden");
    if (emptyState) emptyState.classList.remove("hidden");
    return;
  }

  if (emptyState) emptyState.classList.add("hidden");

  const filtered = filterJobsByStatus(sortQueueJobs(jobs), selectedQueueFilter);

  if (filtered.length === 0) {
    lastQueueSignature = '';
    container.innerHTML = "";
    if (noMatches) noMatches.classList.remove("hidden");
    return;
  }
  if (noMatches) noMatches.classList.add("hidden");

  const sig = filtered.map(j => {
    const playPath = resolveJobPlayPath(j);
    const hasPreview = (j.can_preview || (playPath && (j.progress || 0) > 0.5)) ? 1 : 0;
    return `${j.id}:${j.status}:${hasPreview}:${j.error || ''}:${j.warning || ''}:${playPath}:${j.token_expires_at || ''}`;
  }).join('|');

  if (sig === lastQueueSignature && updateQueueDomInPlace(filtered)) {
    return;
  }
  lastQueueSignature = sig;

  const esc = typeof escapeHtml === 'function' ? escapeHtml : (s => String(s || ''));

  container.innerHTML = filtered.map(job => {
    const isMerging = job.status === "merging";
    const isDownloading = job.status === "downloading";
    const isPaused = job.status === "paused";
    const isCompleted = job.status === "completed";
    const isFailed = job.status === "failed";
    const isCancelled = job.status === "cancelled";

    let badgeClass = "bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700";
    if (isMerging) badgeClass = "bg-indigo-50 dark:bg-indigo-950/40 text-indigo-700 dark:text-indigo-300 border-indigo-300 dark:border-indigo-700 animate-pulse";
    else if (isDownloading) badgeClass = "bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-400 border-emerald-300 dark:border-emerald-700";
    else if (isPaused) badgeClass = "bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-400 border-amber-300 dark:border-amber-700";
    else if (isCompleted) badgeClass = "bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-400 border-blue-300 dark:border-blue-700";
    else if (isFailed) badgeClass = "bg-rose-50 dark:bg-rose-950/40 text-rose-700 dark:text-rose-400 border-rose-300 dark:border-rose-700";
    else if (isCancelled) badgeClass = "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-300 dark:border-slate-700";

    const rawTitle = job.title || job.url;
    const title = esc(rawTitle);
    const progress = Math.min(100, Math.max(0, job.progress || 0));
    const previewTarget = resolveJobPlayPath(job);
    const safePlayPath = encodeURIComponent(previewTarget).replace(/'/g, "%27");
    const safeTitleEnc = encodeURIComponent(rawTitle).replace(/'/g, "%27");
    const errLow = (job.error || '').toLowerCase();
    const isCookieErr = errLow.includes('cookie') || errLow.includes('private video') || errLow.includes('authentication') || errLow.includes('sign in');
    let expiryBadgeHtml = '';
    if (job.token_expires_at && (isPaused || isFailed || job.status === 'queued')) {
      const remSec = Math.floor(job.token_expires_at - Date.now() / 1000);
      if (remSec <= 0) {
        expiryBadgeHtml = `<span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-600 dark:text-rose-400 border border-rose-500/30">Link Expired</span>`;
      } else {
        const hrs = Math.floor(remSec / 3600);
        const mins = Math.floor((remSec % 3600) / 60);
        const label = hrs >= 24 ? `${Math.floor(hrs / 24)}d ${hrs % 24}h left` : (hrs > 0 ? `${hrs}h ${mins}m left` : `${Math.max(1, mins)}m left`);
        const tone = remSec < 3600 ? 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30' : 'bg-slate-200/70 dark:bg-slate-700/70 text-slate-600 dark:text-slate-300 border-slate-300 dark:border-slate-600';
        expiryBadgeHtml = `<span class="text-[10px] font-mono px-1.5 py-0.5 rounded border ${tone}" title="Temporary stream link expiry">${label}</span>`;
      }
    }

    return `
      <div data-job-card="${esc(job.id)}" class="bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 rounded-lg p-3.5 transition-all">
        <div class="flex flex-wrap sm:flex-nowrap items-start justify-between gap-2 sm:gap-3">
          <div class="flex-1 min-w-[180px]">
            <div class="flex flex-wrap items-center gap-1.5">
              <span class="px-2 py-0.5 rounded text-[11px] font-mono border uppercase font-medium ${badgeClass}">
                ${isMerging ? 'FINALIZING' : esc(job.status)}
              </span>
              <span class="text-[11px] text-slate-400 font-mono">#${esc(job.id)}</span>
              ${job.request_params && job.request_params.category ? `
                <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">${esc(job.request_params.category)}</span>
              ` : ''}
              ${expiryBadgeHtml}
            </div>
            <h4 data-job-title class="text-xs font-semibold text-slate-900 dark:text-white truncate mt-1.5" title="${title}">${title}</h4>
            <p class="text-[11px] text-slate-500 dark:text-slate-400 truncate font-mono mt-0.5">${esc(job.url)}</p>
          </div>

          <div class="flex items-center space-x-1.5 flex-shrink-0">
            ${(isDownloading || isPaused) && (job.can_preview || (previewTarget && progress > 0.5)) ? `
              <button type="button" onclick="openPlayerModal('${safePlayPath}', '${safeTitleEnc}')" class="px-2 py-1 rounded bg-emerald-100 hover:bg-emerald-200 dark:bg-emerald-950/60 dark:hover:bg-emerald-900/60 text-emerald-700 dark:text-emerald-300 text-xs font-medium flex items-center space-x-1 transition" title="Watch video while downloading">
                <i data-lucide="play" aria-hidden="true" class="w-3.5 h-3.5"></i>
                <span>Watch Live</span>
              </button>
            ` : ''}

            ${isCompleted && previewTarget ? `
              <button type="button" onclick="openPlayerModal('${safePlayPath}', '${safeTitleEnc}')" class="px-2 py-1 rounded bg-blue-100 hover:bg-blue-200 dark:bg-blue-950/50 dark:hover:bg-blue-900/50 text-blue-700 dark:text-blue-300 text-xs font-medium flex items-center space-x-1 transition" title="Play downloaded video">
                <i data-lucide="play" aria-hidden="true" class="w-3.5 h-3.5"></i>
                <span>Watch</span>
              </button>
            ` : ''}

            ${isDownloading ? `
              <button type="button" onclick="pauseJob('${job.id}')" aria-label="Pause download" title="Pause Download" class="min-w-[28px] min-h-[28px] p-1.5 rounded bg-slate-200 dark:bg-slate-700 hover:bg-amber-100 dark:hover:bg-amber-900/40 text-slate-600 dark:text-slate-300 hover:text-amber-600 dark:hover:text-amber-400 transition flex items-center justify-center">
                <i data-lucide="pause" aria-hidden="true" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}

            ${isPaused ? `
              <button type="button" onclick="resumeJob('${job.id}')" aria-label="Resume download" title="Resume Download" class="min-w-[28px] min-h-[28px] p-1.5 rounded bg-slate-200 dark:bg-slate-700 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 text-slate-600 dark:text-slate-300 hover:text-emerald-600 dark:hover:text-emerald-400 transition flex items-center justify-center">
                <i data-lucide="play" aria-hidden="true" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}

            ${isDownloading || isPaused || job.status === 'queued' ? `
              <button type="button" onclick="cancelJob('${job.id}')" aria-label="Cancel download" title="Cancel Download" class="min-w-[28px] min-h-[28px] p-1.5 rounded bg-slate-200 dark:bg-slate-700 hover:bg-rose-100 dark:hover:bg-rose-900/40 text-slate-600 dark:text-slate-300 hover:text-rose-600 dark:hover:text-rose-400 transition flex items-center justify-center">
                <i data-lucide="x" aria-hidden="true" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}

            ${isFailed || isCancelled || isPaused ? `
              <button type="button" onclick="openRefreshLinkModal('${job.id}')" aria-label="Refresh expired link" title="Refresh Link & Resume" class="min-w-[28px] min-h-[28px] p-1.5 rounded bg-slate-200 dark:bg-slate-700 hover:bg-sky-100 dark:hover:bg-sky-900/40 text-slate-600 dark:text-slate-300 hover:text-sky-600 dark:hover:text-sky-400 transition flex items-center justify-center">
                <i data-lucide="link-2" aria-hidden="true" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}

            ${isFailed || isCancelled ? `
              <button type="button" onclick="retryJob('${job.id}')" aria-label="Retry download" title="Retry" class="min-w-[28px] min-h-[28px] p-1.5 rounded bg-slate-200 dark:bg-slate-700 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 text-slate-600 dark:text-slate-300 hover:text-emerald-600 dark:hover:text-emerald-400 transition flex items-center justify-center">
                <i data-lucide="rotate-cw" aria-hidden="true" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}

            ${isCompleted || isFailed || isCancelled || isPaused ? `
              <button type="button" onclick="deleteQueueJob('${job.id}')" aria-label="Remove job from queue" title="Remove from Queue" class="min-w-[28px] min-h-[28px] p-1.5 rounded bg-slate-200 dark:bg-slate-700 hover:bg-rose-100 dark:hover:bg-rose-900/40 text-slate-500 dark:text-slate-400 hover:text-rose-600 dark:hover:text-rose-400 transition flex items-center justify-center">
                <i data-lucide="x" aria-hidden="true" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}
          </div>
        </div>

        <!-- Progress Bar -->
        <div class="mt-2.5">
          <div class="w-full bg-slate-200 dark:bg-slate-700 rounded-full h-1.5 overflow-hidden">
            <div data-job-progress class="${isMerging ? 'bg-indigo-500 animate-pulse' : 'bg-emerald-600 dark:bg-emerald-500'} h-1.5 rounded-full transition-all duration-200" style="width: ${progress}%"></div>
          </div>
          <div class="flex justify-between items-center text-[11px] text-slate-500 dark:text-slate-400 mt-1.5 font-mono">
            <div>
              <span data-job-pct>${progress.toFixed(1)}%</span>
              <span data-job-size class="ml-1">${job.total_bytes_str && job.total_bytes_str !== '--' ? `of ${esc(job.total_bytes_str)}` : ''}</span>
            </div>
            <div class="flex space-x-3">
              ${isMerging ? `
                <span data-job-speed></span>
                <span data-job-eta class="text-indigo-600 dark:text-indigo-400 font-medium">${esc(job.eta || 'Finalizing...')}</span>
              ` : isDownloading ? `
                <span data-job-speed>${esc(job.speed)}</span>
                <span data-job-eta>ETA: ${esc(job.eta)}</span>
              ` : isPaused ? `
                <span class="text-amber-500 dark:text-amber-400 font-medium">Paused</span>
              ` : `
                <span>${esc(job.completed_at || job.created_at)}</span>
              `}
            </div>
          </div>
        </div>

        ${job.error ? `
          <div class="mt-2 text-[11px] text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-950/20 p-2 rounded border border-rose-200 dark:border-rose-900/40 font-mono break-words flex flex-wrap items-center justify-between gap-2">
            <span>${esc(job.error)}</span>
            <div class="flex items-center gap-1.5 flex-shrink-0">
              ${/expired|403|forbidden/i.test(job.error) ? `
                <button type="button" onclick="openRefreshLinkModal('${job.id}')" class="px-2 py-0.5 rounded bg-sky-600 hover:bg-sky-500 text-white font-sans text-[11px] font-semibold">
                  Refresh Link
                </button>
              ` : ''}
              ${isCookieErr ? `
                <button type="button" onclick="openCookiesModal()" class="px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-500 text-white font-sans text-[11px] font-semibold">
                  Update Cookies
                </button>
              ` : ''}
            </div>
          </div>
        ` : ''}
        ${job.warning && !job.error ? `
          <div class="mt-2 text-[11px] text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/30 p-2 rounded border border-amber-200 dark:border-amber-800/50 font-mono break-words">
            <span>${esc(job.warning)}</span>
          </div>
        ` : ''}
      </div>
    `;
  }).join("");

  if (window.lucide) {
    lucide.createIcons({ root: container });
  }
}

async function _postQueueAction(url) {
  const res = await fetch(url, { method: 'POST' });
  const data = typeof safeJson === 'function' ? await safeJson(res, {}) : await res.json().catch(() => ({}));
  return { res, data };
}

async function cancelJob(jobId) {
  try {
    const { res, data } = await _postQueueAction(`/api/queue/cancel/${encodeURIComponent(jobId)}`);
    if (!res.ok) {
      const msg = typeof extractApiError === 'function' ? extractApiError(data, "Cancel failed") : "Cancel failed";
      showToast(msg, "error");
      return;
    }
    showToast(data.success ? "Download cancelled" : "Task was already finished or inactive", "info");
  } catch (e) {
    showToast("Cancel failed: " + e.message, "error");
  }
}

async function pauseJob(jobId) {
  try {
    const { res, data } = await _postQueueAction(`/api/queue/pause/${encodeURIComponent(jobId)}`);
    if (!res.ok) {
      const msg = typeof extractApiError === 'function' ? extractApiError(data, "Pause failed") : "Pause failed";
      showToast(msg, "error");
      return;
    }
    showToast(data.success ? "Download paused. Progress saved." : "Task cannot be paused in its current state", "info");
  } catch (e) {
    showToast("Pause failed: " + e.message, "error");
  }
}

async function resumeJob(jobId) {
  try {
    const { res, data } = await _postQueueAction(`/api/queue/resume/${encodeURIComponent(jobId)}`);
    if (!res.ok) {
      const msg = typeof extractApiError === 'function' ? extractApiError(data, "Resume failed") : "Resume failed";
      showToast(msg, "error");
      return;
    }
    if (data.success) {
      showToast("Download resumed.", "success");
    } else {
      showToast("Task is not paused", "info");
    }
  } catch (e) {
    showToast("Resume failed: " + e.message, "error");
  }
}

async function retryJob(jobId) {
  try {
    const { res, data } = await _postQueueAction(`/api/queue/retry/${encodeURIComponent(jobId)}`);
    if (!res.ok) {
      const msg = typeof extractApiError === 'function' ? extractApiError(data, "Retry failed") : "Retry failed";
      showToast(msg, "error");
      return;
    }
    showToast(data.success ? "Download requeued" : "Task cannot be retried right now", "info");
  } catch (e) {
    showToast("Retry failed: " + e.message, "error");
  }
}

async function pauseAllJobs() {
  const targets = currentJobs.filter(j => j.status === 'downloading' || j.status === 'merging' || j.status === 'queued');
  if (!targets.length) return;
  const results = await Promise.all(
    targets.map(j => _postQueueAction(`/api/queue/pause/${encodeURIComponent(j.id)}`).catch(() => null))
  );
  const count = results.filter(r => r && r.res.ok && r.data.success).length;
  showToast(count > 0 ? `Paused ${count} ${count === 1 ? 'task' : 'tasks'}` : "No active tasks could be paused", count > 0 ? "info" : "error");
}

async function resumeAllJobs() {
  const targets = currentJobs.filter(j => j.status === 'paused');
  if (!targets.length) return;
  const results = await Promise.all(
    targets.map(j => _postQueueAction(`/api/queue/resume/${encodeURIComponent(j.id)}`).catch(() => null))
  );
  const count = results.filter(r => r && r.res.ok && r.data.success).length;
  showToast(count > 0 ? `Resumed ${count} ${count === 1 ? 'task' : 'tasks'}` : "No paused tasks could be resumed", count > 0 ? "success" : "error");
}

async function retryAllFailedJobs() {
  const targets = currentJobs.filter(j => j.status === 'failed');
  if (!targets.length) return;
  const results = await Promise.all(
    targets.map(j => _postQueueAction(`/api/queue/retry/${encodeURIComponent(j.id)}`).catch(() => null))
  );
  const count = results.filter(r => r && r.res.ok && r.data.success).length;
  showToast(count > 0 ? `Requeued ${count} failed ${count === 1 ? 'task' : 'tasks'}` : "No failed tasks could be requeued", count > 0 ? "info" : "error");
}

async function deleteQueueJob(jobId) {
  try {
    const res = await fetch(`/api/queue/${encodeURIComponent(jobId)}`, { method: 'DELETE' });
    const data = typeof safeJson === 'function' ? await safeJson(res, {}) : await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = typeof extractApiError === 'function' ? extractApiError(data, "Could not remove job") : "Could not remove job";
      showToast(msg, "error");
      return;
    }
    showToast("Removed job from queue", "info");
  } catch (e) {
    showToast("Remove failed: " + e.message, "error");
  }
}

async function clearCompletedQueue() {
  try {
    const { res, data } = await _postQueueAction('/api/queue/clear');
    if (!res.ok) {
      const msg = typeof extractApiError === 'function' ? extractApiError(data, "Failed to clear completed tasks") : "Failed to clear completed tasks";
      showToast(msg, "error");
      return;
    }
    showToast("Cleared finished tasks from queue", "info");
  } catch (e) {
    showToast("Clear failed: " + e.message, "error");
  }
}

let _refreshLinkJobId = null;

function openRefreshLinkModal(jobId) {
  const job = currentJobs.find(j => j.id === jobId);
  if (!job) return;
  _refreshLinkJobId = jobId;
  const titleEl = document.getElementById('refresh-link-job-title');
  const urlInput = document.getElementById('refresh-link-url-input');
  const refInput = document.getElementById('refresh-link-referer-input');
  if (titleEl) {
    const cat = job.request_params && job.request_params.category ? ` (${job.request_params.category})` : '';
    titleEl.textContent = `${job.title || job.filename || ('#' + job.id)}${cat}`;
  }
  if (urlInput) urlInput.value = '';
  if (refInput) refInput.value = (job.request_params && job.request_params.custom_referer) || '';
  if (typeof openDialog === 'function') openDialog('refresh-link-modal');
  if (urlInput) setTimeout(() => urlInput.focus(), 40);
}

function closeRefreshLinkModal() {
  _refreshLinkJobId = null;
  if (typeof closeDialog === 'function') closeDialog('refresh-link-modal');
}

async function submitRefreshLink(e) {
  if (e && e.preventDefault) e.preventDefault();
  if (!_refreshLinkJobId) return;
  const urlInput = document.getElementById('refresh-link-url-input');
  const refInput = document.getElementById('refresh-link-referer-input');
  const newUrl = (urlInput ? urlInput.value : '').trim();
  const newRef = (refInput ? refInput.value : '').trim();
  if (!newUrl) {
    showToast("Please paste a fresh stream URL", "error");
    return;
  }

  const btn = document.getElementById('refresh-link-submit-btn');
  const origHtml = btn ? btn.innerHTML : '';
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-3.5 h-3.5 animate-spin"></i><span>Resuming...</span>`;
    if (window.lucide) lucide.createIcons({ root: btn });
  }

  try {
    const res = await fetch(`/api/queue/${encodeURIComponent(_refreshLinkJobId)}/refresh-link`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url: newUrl,
        custom_referer: newRef || null
      })
    });
    const data = typeof safeJson === 'function' ? await safeJson(res, {}) : await res.json().catch(() => ({}));
    if (res.ok && data.success) {
      closeRefreshLinkModal();
      showToast("Link updated! Resuming from your saved progress.", "success");
    } else {
      const msg = typeof extractApiError === 'function' ? extractApiError(data, "Could not update link") : "Could not update link";
      showToast(msg, "error");
    }
  } catch (err) {
    showToast("Refresh link error: " + (err.message || err), "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
      if (window.lucide) lucide.createIcons({ root: btn });
    }
  }
}

// Auto-load queue on page ready
document.addEventListener("DOMContentLoaded", () => {
  loadQueue();
});
