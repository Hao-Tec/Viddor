// Viddor Download Queue & Real-time Task Manager

let statusWs = null;
let currentJobs = [];

function initStatusWebSocket() {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${protocol}//${window.location.host}/ws/status`;

  statusWs = new WebSocket(wsUrl);

  let lastCompletedCount = -1;

  statusWs.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      if (data.type === "queue_update" && data.jobs) {
        currentJobs = data.jobs;
        renderQueue(currentJobs);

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

  statusWs.onclose = () => {
    setTimeout(initStatusWebSocket, 3000);
  };
}

// Direct synchronous load on page reload / tab switch to avoid empty queue flash
async function loadQueue() {
  try {
    const res = await fetch('/api/queue');
    const data = await res.json();
    if (data.jobs) {
      currentJobs = data.jobs;
      renderQueue(currentJobs);
    }
  } catch (e) {
    console.error("Failed to load queue:", e);
  }
}

function renderQueue(jobs) {
  const container = document.getElementById("queue-list");
  const emptyState = document.getElementById("queue-empty");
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
    if (activeJobs.length > 0) {
      mobileBadge.classList.remove("hidden");
    } else {
      mobileBadge.classList.add("hidden");
    }
  }

  if (!container) return;

  if (jobs.length === 0) {
    container.innerHTML = "";
    if (emptyState) emptyState.classList.remove("hidden");
    return;
  }

  if (emptyState) emptyState.classList.add("hidden");

  container.innerHTML = jobs.map(job => {
    const isDownloading = job.status === "downloading" || job.status === "merging";
    const isPaused = job.status === "paused";
    const isCompleted = job.status === "completed";
    const isFailed = job.status === "failed";
    const isCancelled = job.status === "cancelled";

    let badgeClass = "bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700";
    if (isDownloading) badgeClass = "bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-400 border-emerald-300 dark:border-emerald-700";
    else if (isPaused) badgeClass = "bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-400 border-amber-300 dark:border-amber-700";
    else if (isCompleted) badgeClass = "bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-400 border-blue-300 dark:border-blue-700";
    else if (isFailed) badgeClass = "bg-rose-50 dark:bg-rose-950/40 text-rose-700 dark:text-rose-400 border-rose-300 dark:border-rose-700";
    else if (isCancelled) badgeClass = "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-300 dark:border-slate-700";

    const title = job.title || job.url;
    const progress = Math.min(100, Math.max(0, job.progress || 0));
    const safeTitle = (job.title || job.url).replace(/'/g, "\\'").replace(/"/g, '&quot;');
    const previewTarget = job.filename || (job.part_filepath ? job.part_filepath.replace(/\.part$/, '') : '');

    return `
      <div class="bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 rounded-lg p-3.5 transition-all">
        <div class="flex items-start justify-between gap-3">
          <div class="flex-1 min-w-0">
            <div class="flex items-center space-x-2">
              <span class="px-2 py-0.5 rounded text-[11px] font-mono border uppercase font-medium ${badgeClass}">
                ${job.status}
              </span>
              <span class="text-[11px] text-slate-400 font-mono">#${job.id}</span>
            </div>
            <h4 class="text-xs font-semibold text-slate-900 dark:text-white truncate mt-1.5" title="${title}">${title}</h4>
            <p class="text-[11px] text-slate-500 dark:text-slate-400 truncate font-mono mt-0.5">${job.url}</p>
          </div>

          <div class="flex items-center space-x-1.5">
            <!-- Watch Live Preview while downloading -->
            ${(isDownloading || isPaused) && (job.can_preview || (previewTarget && progress > 0.5)) ? `
              <button onclick="openPlayerModal('${encodeURIComponent(previewTarget).replace(/'/g, "%27")}', '${encodeURIComponent(title).replace(/'/g, "%27")}')" class="px-2 py-1 rounded bg-emerald-100 hover:bg-emerald-200 dark:bg-emerald-950/60 dark:hover:bg-emerald-900/60 text-emerald-700 dark:text-emerald-300 text-xs font-medium flex items-center space-x-1 transition" title="Watch video while downloading">
                <i data-lucide="play" class="w-3.5 h-3.5"></i>
                <span>Watch Live</span>
              </button>
            ` : ''}

            <!-- Pause button -->
            ${isDownloading ? `
              <button onclick="pauseJob('${job.id}')" class="p-1 rounded bg-slate-200 dark:bg-slate-700 hover:bg-amber-100 dark:hover:bg-amber-900/40 text-slate-600 dark:text-slate-300 hover:text-amber-600 dark:hover:text-amber-400 transition" title="Pause Download">
                <i data-lucide="pause" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}

            <!-- Resume button -->
            ${isPaused ? `
              <button onclick="resumeJob('${job.id}')" class="p-1 rounded bg-slate-200 dark:bg-slate-700 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 text-slate-600 dark:text-slate-300 hover:text-emerald-600 dark:hover:text-emerald-400 transition" title="Resume Download">
                <i data-lucide="play" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}

            <!-- Cancel button -->
            ${isDownloading || isPaused || job.status === 'queued' ? `
              <button onclick="cancelJob('${job.id}')" class="p-1 rounded bg-slate-200 dark:bg-slate-700 hover:bg-rose-100 dark:hover:bg-rose-900/40 text-slate-600 dark:text-slate-300 hover:text-rose-600 dark:hover:text-rose-400 transition" title="Cancel Download">
                <i data-lucide="x" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}

            <!-- Retry button -->
            ${isFailed || isCancelled ? `
              <button onclick="retryJob('${job.id}')" class="p-1 rounded bg-slate-200 dark:bg-slate-700 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 text-slate-600 dark:text-slate-300 hover:text-emerald-600 dark:hover:text-emerald-400 transition" title="Retry">
                <i data-lucide="rotate-cw" class="w-3.5 h-3.5"></i>
              </button>
            ` : ''}
          </div>
        </div>

        <!-- Progress Bar -->
        <div class="mt-2.5">
          <div class="w-full bg-slate-200 dark:bg-slate-700 rounded-full h-1.5 overflow-hidden">
            <div class="bg-emerald-600 dark:bg-emerald-500 h-1.5 rounded-full transition-all duration-200" style="width: ${progress}%"></div>
          </div>
          <div class="flex justify-between items-center text-[11px] text-slate-500 dark:text-slate-400 mt-1.5 font-mono">
            <div>
              <span>${progress.toFixed(1)}%</span>
              ${job.total_bytes_str && job.total_bytes_str !== '--' ? `<span class="ml-1">of ${job.total_bytes_str}</span>` : ''}
            </div>
            <div class="flex space-x-3">
              ${isDownloading ? `
                <span>${job.speed}</span>
                <span>ETA: ${job.eta}</span>
              ` : isPaused ? `
                <span class="text-amber-500 dark:text-amber-400 font-medium">Paused</span>
              ` : `
                <span>${job.completed_at || job.created_at}</span>
              `}
            </div>
          </div>
        </div>

        ${job.error ? `
          <div class="mt-2 text-[11px] text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-950/20 p-2 rounded border border-rose-200 dark:border-rose-900/40 font-mono break-all">
            ${job.error}
          </div>
        ` : ''}
      </div>
    `;
  }).join("");

  if (window.lucide) {
    const qList = document.getElementById("queue-list");
    if (qList) lucide.createIcons({ root: qList });
    else lucide.createIcons();
  }
}

async function cancelJob(jobId) {
  try {
    await fetch(`/api/queue/cancel/${jobId}`, { method: 'POST' });
  } catch (e) {
    console.error("Cancel failed:", e);
  }
}

async function pauseJob(jobId) {
  try {
    await fetch(`/api/queue/pause/${jobId}`, { method: 'POST' });
    showToast("Download paused. Progress saved.", "info");
  } catch (e) {
    console.error("Pause failed:", e);
  }
}

async function resumeJob(jobId) {
  try {
    await fetch(`/api/queue/resume/${jobId}`, { method: 'POST' });
    showToast("Download resumed.", "success");
  } catch (e) {
    console.error("Resume failed:", e);
  }
}

async function retryJob(jobId) {
  try {
    await fetch(`/api/queue/retry/${jobId}`, { method: 'POST' });
  } catch (e) {
    console.error("Retry failed:", e);
  }
}

async function clearCompletedQueue() {
  try {
    await fetch('/api/queue/clear', { method: 'POST' });
  } catch (e) {
    console.error("Clear completed failed:", e);
  }
}

// Auto-load queue on page ready
document.addEventListener("DOMContentLoaded", () => {
  loadQueue();
});
