// Viddor Media Library & In-Browser Player

let libraryFiles = [];

async function loadLibrary(manual = false) {
  const icon = document.getElementById("library-refresh-icon");
  if (manual && icon) icon.classList.add("animate-spin");

  try {
    const res = await fetch('/api/files');
    const data = await res.json();
    libraryFiles = data.files || [];
    renderLibrary(libraryFiles);

    const badge = document.getElementById("badge-library-count");
    const mobileBadge = document.getElementById("badge-mobile-library");
    if (badge) {
      if (libraryFiles.length > 0) {
        badge.textContent = libraryFiles.length;
        badge.classList.remove("hidden");
      } else {
        badge.classList.add("hidden");
      }
    }
    if (mobileBadge) {
      if (libraryFiles.length > 0) mobileBadge.classList.remove("hidden");
      else mobileBadge.classList.add("hidden");
    }
  } catch (e) {
    console.error("Failed to load library:", e);
  } finally {
    if (manual) {
      setTimeout(() => {
        const liveIcon = document.getElementById("library-refresh-icon");
        if (liveIcon) liveIcon.classList.remove("animate-spin");
      }, 500);
    }
  }
}

function filterLibrary() {
  const query = (document.getElementById("library-search")?.value || "").toLowerCase().trim();
  if (!query) {
    renderLibrary(libraryFiles);
    return;
  }
  const filtered = libraryFiles.filter(f => f.name.toLowerCase().includes(query));
  renderLibrary(filtered);
}

function renderLibrary(files) {
  const container = document.getElementById("library-grid");
  const emptyState = document.getElementById("library-empty");

  if (!container) return;

  if (files.length === 0) {
    container.innerHTML = "";
    if (emptyState) emptyState.classList.remove("hidden");
    return;
  }

  if (emptyState) emptyState.classList.add("hidden");

  container.innerHTML = files.map(file => {
    const encodedPath = encodeURIComponent(file.relative_path);
    const downloadUrl = `/api/files/download/${encodedPath}`;
    const safeTitle = file.name.replace(/"/g, '&quot;');

    return `
      <div class="v-card v-card-hover overflow-hidden flex flex-col justify-between">
        <!-- Thumbnail / Preview Area -->
        <div class="relative aspect-video bg-slate-900 flex items-center justify-center overflow-hidden group cursor-pointer" onclick="openPlayerModal('${encodedPath}', '${safeTitle}')">
          ${file.thumbnail_url ? `
            <img src="${file.thumbnail_url}" alt="${safeTitle}" class="w-full h-full object-cover group-hover:scale-105 transition duration-200" onerror="this.style.display='none'">
          ` : ''}
          <div class="absolute inset-0 bg-black/40 group-hover:bg-black/20 flex items-center justify-center transition">
            <div class="w-10 h-10 rounded-full bg-emerald-600 text-white flex items-center justify-center shadow-md group-hover:scale-110 transition">
              <i data-lucide="${file.is_video ? 'play' : 'music'}" class="w-5 h-5 fill-current"></i>
            </div>
          </div>
          <!-- Type Badge -->
          <span class="absolute top-2 left-2 px-1.5 py-0.5 rounded bg-black/80 text-slate-200 text-[10px] font-mono uppercase tracking-wider">
            ${file.relative_path.split('.').pop()}
          </span>
          <!-- Size Badge -->
          <span class="absolute bottom-2 right-2 px-1.5 py-0.5 rounded bg-black/80 text-slate-200 text-[11px] font-mono">
            ${file.size_str}
          </span>
        </div>

        <!-- Info Area -->
        <div class="p-4 flex-1 flex flex-col justify-between space-y-3">
          <div>
            <h4 class="text-xs font-semibold text-slate-900 dark:text-white line-clamp-2 leading-relaxed" title="${safeTitle}">${file.name}</h4>
            <div class="flex items-center space-x-1.5 text-[11px] text-slate-500 mt-1.5 font-mono">
              <i data-lucide="calendar" class="w-3 h-3"></i>
              <span>${file.modified}</span>
            </div>
          </div>

          <!-- Actions -->
          <div class="flex items-center justify-between pt-2 border-t border-slate-200 dark:border-slate-800">
            <div class="flex items-center space-x-2">
              <!-- Play in Browser -->
              <button onclick="openPlayerModal('${encodedPath}', '${safeTitle}')" class="px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-600 dark:text-emerald-400 text-xs font-medium flex items-center space-x-1 transition">
                <i data-lucide="play" class="w-3.5 h-3.5"></i>
                <span>Watch</span>
              </button>

              <!-- Direct Browser Download Button -->
              <a href="${downloadUrl}" download class="px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-blue-600 dark:text-blue-400 text-xs font-medium flex items-center space-x-1 transition" title="Download directly to your device">
                <i data-lucide="download" class="w-3.5 h-3.5"></i>
                <span>Save</span>
              </a>
            </div>

            <!-- Delete Button (triggers custom confirm dialog) -->
            <button onclick="promptDeleteFile('${file.relative_path}')" class="p-1 rounded text-slate-400 hover:text-rose-500 transition" title="Delete File">
              <i data-lucide="trash-2" class="w-4 h-4"></i>
            </button>
          </div>
        </div>
      </div>
    `;
  }).join("");

  if (window.lucide) {
    const grid = document.getElementById("library-grid");
    if (grid) lucide.createIcons({ root: grid });
    else lucide.createIcons();
  }
}

let currentPlayerPath = null;
let currentPlayerTitle = null;

function openPlayerModal(encodedPath, title) {
  const modal = document.getElementById("player-modal");
  const video = document.getElementById("player-video");
  const titleEl = document.getElementById("player-title");
  const dlBtn = document.getElementById("player-download-btn");
  const errDlBtn = document.getElementById("player-error-download-btn");
  const errBanner = document.getElementById("player-error-banner");
  const repairBtn = document.getElementById("player-repair-btn");

  if (!modal || !video) return;

  currentPlayerPath = encodedPath;
  currentPlayerTitle = title;

  const streamUrl = `/api/files/stream/${encodedPath}`;
  const downloadUrl = `/api/files/download/${encodedPath}`;

  titleEl.textContent = title;
  dlBtn.href = downloadUrl;
  if (errDlBtn) errDlBtn.href = downloadUrl;
  if (errBanner) errBanner.classList.add("hidden");

  video.onerror = () => {
    if (errBanner) {
      errBanner.classList.remove("hidden");
      if (window.lucide) lucide.createIcons({ root: errBanner });
    }
  };

  video.src = streamUrl;
  modal.classList.remove("hidden");
  video.play().catch(() => {});
}

async function repairCurrentPlayerFile() {
  if (!currentPlayerPath) return;
  const decodedPath = decodeURIComponent(currentPlayerPath);
  showToast("Repairing & optimizing video for web playback...", "info");

  try {
    const res = await fetch(`/api/files/repair?path=${encodeURIComponent(decodedPath)}`, {
      method: 'POST'
    });
    const data = await res.json();
    if (data.success) {
      showToast("Video repaired! Reloading player...", "success");
      const errBanner = document.getElementById("player-error-banner");
      if (errBanner) errBanner.classList.add("hidden");
      
      const video = document.getElementById("player-video");
      if (video) {
        // Add cache busting param to reload repaired file
        video.src = `/api/files/stream/${currentPlayerPath}?t=${Date.now()}`;
        video.play().catch(() => {});
      }
      await loadLibrary();
    } else {
      showToast(data.message || "Repair could not be completed automatically. Use 'Save' to play in VLC.", "error");
    }
  } catch (e) {
    showToast("Repair error: " + e.message, "error");
  }
}

function closePlayerModal() {
  const modal = document.getElementById("player-modal");
  const video = document.getElementById("player-video");
  const errBanner = document.getElementById("player-error-banner");
  const repairBtn = document.getElementById("player-repair-btn");

  if (!modal || !video) return;

  if (errBanner) errBanner.classList.add("hidden");
  currentPlayerPath = null;
  currentPlayerTitle = null;

  video.pause();
  video.removeAttribute("src");
  video.load();
  modal.classList.add("hidden");
}

function promptDeleteFile(relativePath) {
  showConfirm({
    title: 'Delete Media File',
    message: `Are you sure you want to permanently delete:\n"${relativePath}"?`,
    okText: 'Delete File',
    okColor: 'rose',
    onConfirm: async () => {
      try {
        const res = await fetch(`/api/files?path=${encodeURIComponent(relativePath)}`, {
          method: 'DELETE'
        });
        if (res.ok) {
          showToast("File deleted successfully", "success");
          await loadLibrary();
          if (typeof loadStorage === "function") loadStorage();
        } else {
          showToast("Failed to delete file", "error");
        }
      } catch (e) {
        showToast("Delete error: " + e.message, "error");
      }
    }
  });
}

// Close player modal on click outside or escape key
document.addEventListener("DOMContentLoaded", () => {
  const modal = document.getElementById("player-modal");
  if (modal) {
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closePlayerModal();
    });
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closePlayerModal();
  });
});
