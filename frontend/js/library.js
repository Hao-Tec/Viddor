// Viddor Media Library & In-Browser Player

let libraryFiles = [];
let selectedCategoryFilter = null;
let isLibraryInitialRender = true;
let hasInitialFetchCompleted = false;

// Preload cached library from localStorage immediately so the UI is instantaneous with 0ms flicker
try {
  const cached = localStorage.getItem("viddor_cached_library");
  const cachedCats = localStorage.getItem("viddor_cached_categories");
  const cachedBusts = localStorage.getItem("viddor_thumb_busts");
  if (cached) {
    const parsedFiles = JSON.parse(cached);
    if (Array.isArray(parsedFiles)) libraryFiles = parsedFiles;
  }
  if (cachedCats) {
    const parsedCats = JSON.parse(cachedCats);
    if (Array.isArray(parsedCats)) window.cachedCategoriesDetails = parsedCats;
  }
  if (cachedBusts) {
    const parsedBusts = JSON.parse(cachedBusts);
    if (parsedBusts && typeof parsedBusts === "object" && !Array.isArray(parsedBusts)) {
      window.thumbBustMap = parsedBusts;
    }
  }
} catch (_) {}

function _decodeSafe(val) {
  if (typeof safeDecode === "function") return safeDecode(val);
  if (val === null || val === undefined) return "";
  try {
    return decodeURIComponent(val);
  } catch (_) {
    return String(val);
  }
}

async function _readJsonSafe(res, fallback = {}) {
  if (typeof safeJson === "function") return safeJson(res, fallback);
  try {
    return await res.json();
  } catch (_) {
    return fallback;
  }
}

function _readApiErr(data, fallback = "Request failed") {
  if (typeof extractApiError === "function") return extractApiError(data, fallback);
  if (data && typeof data === "object") {
    if (typeof data.detail === "string" && data.detail.trim()) return data.detail.trim();
    if (typeof data.message === "string" && data.message.trim()) return data.message.trim();
  }
  return fallback;
}

function buildThumbUrl(thumbUrl, relPath, modified) {
  if (!thumbUrl) return '';
  const localBust = window.thumbBustMap && window.thumbBustMap[relPath];
  if (localBust) {
    return `${thumbUrl}${thumbUrl.includes('?') ? '&' : '?'}v=${localBust}`;
  }
  if (thumbUrl.includes('?')) {
    return thumbUrl;
  }
  return `${thumbUrl}?v=${encodeURIComponent(modified || '')}`;
}

function renderSkeletonGrid() {
  const container = document.getElementById("library-grid");
  const emptyState = document.getElementById("library-empty");
  const noMatches = document.getElementById("library-no-matches");
  if (!container || (libraryFiles && libraryFiles.length > 0)) return;
  if (emptyState) emptyState.classList.add("hidden");
  if (noMatches) noMatches.classList.add("hidden");

  let skeletons = '';
  for (let i = 0; i < 6; i++) {
    skeletons += `
      <div class="v-card overflow-hidden flex flex-col justify-between animate-pulse">
        <div class="aspect-video bg-slate-200 dark:bg-slate-800/60 w-full"></div>
        <div class="p-4 space-y-3">
          <div class="h-3.5 bg-slate-200 dark:bg-slate-800 rounded w-3/4"></div>
          <div class="h-2.5 bg-slate-200 dark:bg-slate-800 rounded w-1/3"></div>
          <div class="pt-2 border-t border-slate-200 dark:border-slate-800 flex justify-between">
            <div class="h-6 bg-slate-200 dark:bg-slate-800 rounded w-16"></div>
            <div class="h-6 bg-slate-200 dark:bg-slate-800 rounded w-12"></div>
          </div>
        </div>
      </div>
    `;
  }
  container.innerHTML = skeletons;
}

async function loadLibrary(manual = false, silent = false) {
  const icon = document.getElementById("library-refresh-icon");
  if (manual && icon) icon.classList.add("animate-spin");

  // Immediate 0ms display if we have files in memory or cache
  if (libraryFiles && libraryFiles.length > 0) {
    renderCategoryPills(libraryFiles);
    filterLibrary();
    isLibraryInitialRender = false;
  } else if (!silent && (!libraryFiles || libraryFiles.length === 0) && !hasInitialFetchCompleted) {
    renderSkeletonGrid();
  }

  try {
    const res = await fetch(`/api/files?_t=${Date.now()}`, {
      cache: 'no-store',
      headers: {
        'Cache-Control': 'no-cache, no-store, must-revalidate',
        'Pragma': 'no-cache'
      }
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const filesData = await _readJsonSafe(res, null);
    if (!filesData || !Array.isArray(filesData.files)) {
      throw new Error("Invalid library response");
    }

    hasInitialFetchCompleted = true;
    libraryFiles = filesData.files;
    if (filesData.categories && Array.isArray(filesData.categories)) {
      window.cachedCategoriesDetails = filesData.categories;
      if (typeof cachedCategoriesDetails !== 'undefined') {
        cachedCategoriesDetails = filesData.categories;
      }
      try {
        localStorage.setItem("viddor_cached_categories", JSON.stringify(filesData.categories));
      } catch (_) {}
    }

    try {
      localStorage.setItem("viddor_cached_library", JSON.stringify(libraryFiles));
    } catch (_) {}

    renderCategoryPills(libraryFiles);
    filterLibrary();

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
      mobileBadge.classList.toggle("hidden", libraryFiles.length === 0);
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

function renderCategoryPills(files) {
  const bar = document.getElementById("library-category-bar");
  if (!bar) return;

  const esc = typeof escapeHtml === 'function' ? escapeHtml : (s => String(s || ''));
  const categories = {};
  let uncategorizedCount = 0;

  files.forEach(f => {
    if (f.category) {
      categories[f.category] = (categories[f.category] || 0) + 1;
    } else {
      uncategorizedCount++;
    }
  });

  // Ensure ALL folders on disk (including empty ones) are represented
  if (Array.isArray(window.cachedCategoriesDetails)) {
    window.cachedCategoriesDetails.forEach(d => {
      if (!(d.name in categories)) {
        categories[d.name] = 0;
      }
    });
  }

  const catNames = Object.keys(categories).sort();
  if (catNames.length === 0 && files.length === 0) {
    bar.innerHTML = `
      <button type="button" onclick="promptCreateCategory()" class="px-2.5 py-1 rounded-full text-xs font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-600 dark:text-emerald-400 border border-dashed border-emerald-500/40 flex items-center space-x-1 flex-shrink-0 whitespace-nowrap transition" title="Create new collection folder">
        <i data-lucide="folder-plus" aria-hidden="true" class="w-3 h-3"></i>
        <span>+ Folder</span>
      </button>
    `;
    if (window.lucide) lucide.createIcons({ root: bar });
    return;
  }

  let html = `
    <button type="button" onclick="selectCategoryFilter(null)" class="category-pill ${selectedCategoryFilter === null ? 'active bg-emerald-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'} px-3 py-1 rounded-full text-xs font-semibold shadow-sm transition whitespace-nowrap">
      All (${files.length})
    </button>
  `;

  if (uncategorizedCount > 0 || catNames.length > 0) {
    html += `
      <button type="button" onclick="selectCategoryFilter('__uncategorized__')" class="category-pill ${selectedCategoryFilter === '__uncategorized__' ? 'active bg-emerald-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'} px-3 py-1 rounded-full text-xs font-semibold shadow-sm transition whitespace-nowrap">
        General (${uncategorizedCount})
      </button>
    `;
  }

  catNames.forEach(cat => {
    const isAct = selectedCategoryFilter === cat;
    const count = categories[cat] || 0;
    const safeCat = encodeURIComponent(cat).replace(/'/g, "%27");
    html += `
      <button type="button" onclick="selectCategoryFilter(_decodeSafe('${safeCat}'))" class="category-pill ${isAct ? 'active bg-emerald-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'} px-3 py-1 rounded-full text-xs font-semibold shadow-sm transition whitespace-nowrap">
        ${esc(cat)} (${count})
      </button>
    `;
  });

  html += `
    <button type="button" onclick="promptCreateCategory()" class="px-2.5 py-1 rounded-full text-xs font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-600 dark:text-emerald-400 border border-dashed border-emerald-500/40 flex items-center space-x-1 flex-shrink-0 whitespace-nowrap transition" title="Create new collection folder">
      <i data-lucide="folder-plus" aria-hidden="true" class="w-3 h-3"></i>
      <span>+ Folder</span>
    </button>
    <button type="button" onclick="openFolderManagerModal()" class="px-2.5 py-1 rounded-full text-xs font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700 flex items-center space-x-1 flex-shrink-0 whitespace-nowrap transition" title="Manage collection folders">
      <i data-lucide="folder-cog" aria-hidden="true" class="w-3 h-3"></i>
      <span>Manage</span>
    </button>
  `;

  bar.innerHTML = html;
  const activePill = bar.querySelector('.category-pill.active');
  if (activePill && typeof activePill.scrollIntoView === 'function') {
    activePill.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
  }
  if (window.lucide) lucide.createIcons({ root: bar });
}

function selectCategoryFilter(category) {
  selectedCategoryFilter = category;
  renderCategoryPills(libraryFiles);
  filterLibrary();
}

function clearLibrarySearch() {
  const inp = document.getElementById("library-search");
  if (inp) inp.value = "";
  filterLibrary();
}

function clearLibraryFilters() {
  selectedCategoryFilter = null;
  const inp = document.getElementById("library-search");
  const typeSel = document.getElementById("library-type-filter");
  if (inp) inp.value = "";
  if (typeSel) typeSel.value = "all";
  renderCategoryPills(libraryFiles);
  filterLibrary();
}

function formatTotalLibraryBytes(bytes) {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val >= 10 ? val.toFixed(1) : val.toFixed(2)} ${units[idx]}`;
}

function filterLibrary() {
  const searchEl = document.getElementById("library-search");
  const clearBtn = document.getElementById("library-search-clear");
  const typeFilter = document.getElementById("library-type-filter")?.value || "all";
  const sortBy = document.getElementById("library-sort")?.value || "newest";
  const summaryEl = document.getElementById("library-summary");

  const query = (searchEl?.value || "").toLowerCase().trim();
  if (clearBtn) {
    clearBtn.classList.toggle("hidden", query.length === 0);
  }

  let filtered = [...libraryFiles];

  if (selectedCategoryFilter === '__uncategorized__') {
    filtered = filtered.filter(f => !f.category);
  } else if (selectedCategoryFilter !== null) {
    filtered = filtered.filter(f => f.category === selectedCategoryFilter);
  }

  if (typeFilter === 'video') {
    filtered = filtered.filter(f => f.is_video);
  } else if (typeFilter === 'audio') {
    filtered = filtered.filter(f => f.is_audio);
  }

  if (query) {
    filtered = filtered.filter(f => f.name.toLowerCase().includes(query) || (f.category && f.category.toLowerCase().includes(query)));
  }

  // Sort results
  if (sortBy === 'oldest') {
    filtered.sort((a, b) => (a.modified || '').localeCompare(b.modified || ''));
  } else if (sortBy === 'name') {
    filtered.sort((a, b) => (a.name || '').localeCompare(b.name || ''));
  } else if (sortBy === 'size-desc') {
    filtered.sort((a, b) => (b.size || 0) - (a.size || 0));
  } else if (sortBy === 'size-asc') {
    filtered.sort((a, b) => (a.size || 0) - (b.size || 0));
  } else {
    filtered.sort((a, b) => (b.modified || '').localeCompare(a.modified || ''));
  }

  if (summaryEl) {
    if (libraryFiles.length > 0) {
      const totalBytes = filtered.reduce((acc, f) => acc + (f.size || 0), 0);
      const catPrefix = selectedCategoryFilter === null
        ? ''
        : (selectedCategoryFilter === '__uncategorized__' ? 'General • ' : `${selectedCategoryFilter} • `);
      summaryEl.textContent = `${catPrefix}Showing ${filtered.length} of ${libraryFiles.length} ${libraryFiles.length === 1 ? 'file' : 'files'} (${formatTotalLibraryBytes(totalBytes)})`;
    } else {
      summaryEl.textContent = "";
    }
  }

  renderLibrary(filtered);
}

function renderLibrary(files) {
  const container = document.getElementById("library-grid");
  const emptyState = document.getElementById("library-empty");
  const noMatches = document.getElementById("library-no-matches");

  if (!container) return;

  if (files.length === 0) {
    if (!hasInitialFetchCompleted) {
      renderSkeletonGrid();
      return;
    }
    container.innerHTML = "";
    if (libraryFiles.length > 0) {
      if (emptyState) emptyState.classList.add("hidden");
      if (noMatches) noMatches.classList.remove("hidden");
    } else {
      if (noMatches) noMatches.classList.add("hidden");
      if (emptyState) emptyState.classList.remove("hidden");
    }
    return;
  }

  if (emptyState) emptyState.classList.add("hidden");
  if (noMatches) noMatches.classList.add("hidden");

  const esc = typeof escapeHtml === 'function' ? escapeHtml : (s => String(s || ''));

  container.innerHTML = files.map((file, idx) => {
    const safeRelPath = encodeURIComponent(file.relative_path).replace(/'/g, "%27");
    const safeTitle = encodeURIComponent(file.name).replace(/'/g, "%27");
    const safeCat = encodeURIComponent(file.category || "").replace(/'/g, "%27");
    const safeSub = file.subtitle_url ? encodeURIComponent(file.subtitle_url).replace(/'/g, "%27") : "";
    const downloadUrl = `/api/files/download/${safeRelPath}`;
    const displayTitle = esc(file.name);
    const thumbSrc = buildThumbUrl(file.thumbnail_url, file.relative_path, file.modified);
    const isDeferred = idx >= 6;

    return `
      <div class="v-card v-card-hover overflow-hidden flex flex-col justify-between ${isDeferred ? 'library-card-deferred' : ''}">
        <!-- Thumbnail / Preview Area -->
        <div class="relative aspect-video bg-slate-900 flex items-center justify-center overflow-hidden group cursor-pointer" onclick="openPlayerModal('${safeRelPath}', '${safeTitle}', '${safeSub}')">
          ${thumbSrc ? `
            <img src="${thumbSrc}" data-relpath="${safeRelPath}" alt="${displayTitle}" ${isDeferred ? 'loading="lazy" decoding="async"' : ''} class="w-full h-full object-cover group-hover:scale-105 transition duration-200" onerror="this.style.display='none'">
          ` : ''}
          <div class="absolute inset-0 bg-black/40 group-hover:bg-black/20 flex items-center justify-center transition">
            <div class="w-10 h-10 rounded-full bg-emerald-600 text-white flex items-center justify-center shadow-md group-hover:scale-110 transition">
              <i data-lucide="${file.is_video ? 'play' : 'music'}" aria-hidden="true" class="w-5 h-5 fill-current"></i>
            </div>
          </div>
          <!-- Type Badge & CC indicator -->
          <div class="absolute top-2 left-2 flex items-center space-x-1">
            <span class="px-1.5 py-0.5 rounded bg-black/80 text-slate-200 text-[10px] font-mono uppercase tracking-wider">
              ${esc(file.relative_path.split('.').pop())}
            </span>
            ${file.subtitle_url ? `
              <span class="px-1.5 py-0.5 rounded bg-emerald-600 text-white text-[10px] font-bold font-mono tracking-wider" title="Subtitles Embedded & Ready">
                CC
              </span>
            ` : ''}
          </div>
          <!-- Size Badge -->
          <span class="absolute bottom-2 right-2 px-1.5 py-0.5 rounded bg-black/80 text-slate-200 text-[11px] font-mono">
            ${esc(file.size_str)}
          </span>
        </div>

        <!-- Info Area -->
        <div class="p-4 flex-1 flex flex-col justify-between space-y-3">
          <div>
            <div class="flex items-start justify-between gap-2">
              <h4 class="text-xs font-semibold text-slate-900 dark:text-white line-clamp-2 leading-relaxed" title="${displayTitle}">${displayTitle}</h4>
              ${file.category ? `
                <span class="px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 text-[10px] font-medium font-mono uppercase flex-shrink-0">
                  ${esc(file.category)}
                </span>
              ` : ''}
            </div>
            <div class="flex items-center space-x-1.5 text-[11px] text-slate-500 mt-1.5 font-mono">
              <i data-lucide="calendar" aria-hidden="true" class="w-3 h-3"></i>
              <span>${esc(file.modified)}</span>
            </div>
          </div>

          <!-- Actions -->
          <div class="flex items-center justify-between pt-2 border-t border-slate-200 dark:border-slate-800">
            <div class="flex items-center space-x-1.5">
              <button type="button" onclick="openPlayerModal('${safeRelPath}', '${safeTitle}', '${safeSub}')" class="px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-600 dark:text-emerald-400 text-xs font-medium flex items-center space-x-1 transition">
                <i data-lucide="play" aria-hidden="true" class="w-3.5 h-3.5"></i>
                <span>Watch</span>
              </button>

              <a href="${downloadUrl}" download class="px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-blue-600 dark:text-blue-400 text-xs font-medium flex items-center space-x-1 transition" title="Download directly to your device">
                <i data-lucide="download" aria-hidden="true" class="w-3.5 h-3.5"></i>
                <span>Save</span>
              </a>

              <button type="button" onclick="promptMoveFile('${safeRelPath}', '${safeTitle}', '${safeCat}')" class="px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 hover:text-emerald-600 dark:hover:text-emerald-400 text-xs font-medium flex items-center space-x-1 transition" title="Move to another collection folder">
                <i data-lucide="folder-input" aria-hidden="true" class="w-3.5 h-3.5"></i>
                <span>Move</span>
              </button>
            </div>

            <div class="flex items-center space-x-0.5">
              <button type="button" onclick="repairLibraryFile(event, '${safeRelPath}', this)" aria-label="Repair and optimize for browser playback" title="Repair & optimize audio/video for browser playback" class="min-w-[30px] min-h-[30px] flex items-center justify-center rounded text-slate-400 hover:text-blue-500 transition">
                <i data-lucide="wrench" aria-hidden="true" class="w-4 h-4"></i>
              </button>

              <button type="button" onclick="regenerateThumbnail(event, '${safeRelPath}', this)" aria-label="Extract action frame thumbnail" title="Extract crisp action frame from video" class="min-w-[30px] min-h-[30px] flex items-center justify-center rounded text-slate-400 hover:text-emerald-500 transition">
                <i data-lucide="camera" aria-hidden="true" class="w-4 h-4"></i>
              </button>

              <button type="button" onclick="promptDeleteFile('${safeRelPath}')" aria-label="Delete file" title="Delete File" class="min-w-[30px] min-h-[30px] flex items-center justify-center rounded text-slate-400 hover:text-rose-500 transition">
                <i data-lucide="trash-2" aria-hidden="true" class="w-4 h-4"></i>
              </button>
            </div>
          </div>
        </div>
      </div>
    `;
  }).join("");

  if (window.lucide) {
    lucide.createIcons({ root: container });
  }
}

let currentPlayerPath = null;
let currentPlayerTitle = null;
let currentPlayerSubUrl = null;
let playerSubtitlesActive = true;
let playerSubOffsetSec = 0;
let playerSubSpeedFactor = 1.0;
let playerSubBaseCues = []; // [{ start, end }] captured once when the track loads

const PLAYER_SPEED_STEPS = [1, 1.25, 1.5, 2, 0.75];

function _updatePlayerSubButtonUI(active) {
  const btn = document.getElementById("player-sub-toggle-btn");
  const stateEl = document.getElementById("player-sub-toggle-state");
  if (!btn || !stateEl) return;

  if (active) {
    stateEl.textContent = "ON";
    btn.className = "px-2 sm:px-2.5 py-1 rounded border border-emerald-500 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 text-xs font-medium flex items-center space-x-1 transition whitespace-nowrap flex-shrink-0";
  } else {
    stateEl.textContent = "OFF";
    btn.className = "px-2 sm:px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-500 dark:text-slate-400 text-xs font-medium flex items-center space-x-1 transition whitespace-nowrap flex-shrink-0";
  }
  if (window.lucide) lucide.createIcons({ root: btn });
}

function togglePlayerSubtitles() {
  const video = document.getElementById("player-video");
  if (!video) return;

  playerSubtitlesActive = !playerSubtitlesActive;

  if (video.textTracks) {
    for (let i = 0; i < video.textTracks.length; i++) {
      video.textTracks[i].mode = playerSubtitlesActive ? "showing" : "disabled";
    }
  }

  _updatePlayerSubButtonUI(playerSubtitlesActive);
  showToast(playerSubtitlesActive ? "Subtitles enabled" : "Subtitles disabled", "info");
}

function cyclePlayerSpeed() {
  const video = document.getElementById("player-video");
  const btn = document.getElementById("player-speed-btn");
  if (!video) return;

  const currentIdx = PLAYER_SPEED_STEPS.findIndex(s => Math.abs(s - video.playbackRate) < 0.01);
  const nextSpeed = PLAYER_SPEED_STEPS[(currentIdx + 1) % PLAYER_SPEED_STEPS.length];
  video.playbackRate = nextSpeed;
  if (btn) btn.textContent = `${nextSpeed}x`;
  showToast(`Playback speed: ${nextSpeed}x`, "info");
}

async function togglePlayerPiP() {
  const video = document.getElementById("player-video");
  if (!video) return;
  try {
    if (document.pictureInPictureElement === video) {
      await document.exitPictureInPicture();
    } else if (document.pictureInPictureEnabled && !video.disablePictureInPicture) {
      await video.requestPictureInPicture();
    }
  } catch (err) {
    showToast("Picture-in-Picture is unavailable for this stream", "error");
  }
}

function formatPlayerClock(sec) {
  if (!isFinite(sec) || sec < 0) return "0:00";
  const total = Math.floor(sec);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return `${m}:${String(s).padStart(2, '0')}`;
}

function setPlayerBuffering(show) {
  const overlay = document.getElementById("player-loading-overlay");
  if (!overlay) return;
  overlay.classList.toggle("hidden", !show);
  if (show && window.lucide) lucide.createIcons({ root: overlay });
}

function updatePlayerTransportUI() {
  const video = document.getElementById("player-video");
  if (!video) return;
  const playBtn = document.getElementById("player-playpause-btn");
  if (playBtn) {
    const iconName = video.paused ? "play" : "pause";
    playBtn.innerHTML = `<i data-lucide="${iconName}" aria-hidden="true" class="w-3.5 h-3.5"></i>`;
    if (window.lucide) lucide.createIcons({ root: playBtn });
  }
  const muteBtn = document.getElementById("player-mute-btn");
  if (muteBtn) {
    const iconName = (video.muted || video.volume === 0) ? "volume-x" : "volume-2";
    muteBtn.innerHTML = `<i data-lucide="${iconName}" aria-hidden="true" class="w-3.5 h-3.5"></i>`;
    if (window.lucide) lucide.createIcons({ root: muteBtn });
  }
  const metaBadge = document.getElementById("player-meta-badge");
  if (metaBadge) {
    const cur = formatPlayerClock(video.currentTime || 0);
    const dur = isFinite(video.duration) && video.duration > 0 ? formatPlayerClock(video.duration) : "0:00";
    const res = video.videoHeight > 0 ? ` • ${video.videoHeight}p` : "";
    metaBadge.textContent = `${cur} / ${dur}${res}`;
    metaBadge.classList.remove("hidden");
  }
}

function togglePlayerPlayPause() {
  const video = document.getElementById("player-video");
  if (!video) return;
  if (video.paused) video.play().catch(() => {});
  else video.pause();
}

function seekPlayerBy(deltaSec) {
  const video = document.getElementById("player-video");
  if (!video) return;
  const maxDur = (isFinite(video.duration) && video.duration > 0) ? video.duration : Infinity;
  const target = Math.max(0, Math.min(maxDur, (video.currentTime || 0) + deltaSec));
  video.currentTime = target;
  updatePlayerTransportUI();
}

function togglePlayerMute() {
  const video = document.getElementById("player-video");
  if (!video) return;
  video.muted = !video.muted;
  updatePlayerTransportUI();
}

function togglePlayerTheaterMode(forceState = null) {
  const modal = document.getElementById("player-modal");
  const video = document.getElementById("player-video");
  const btn = document.getElementById("player-theater-btn");
  if (!modal) return;
  const enable = forceState !== null ? Boolean(forceState) : !modal.classList.contains("w-[98vw]");
  modal.classList.toggle("w-[min(95vw,56rem)]", !enable);
  modal.classList.toggle("w-[98vw]", enable);
  modal.classList.toggle("max-w-none", enable);
  if (video) {
    video.classList.toggle("max-h-[72dvh]", !enable);
    video.classList.toggle("max-h-[82dvh]", enable);
  }
  if (btn) {
    btn.classList.toggle("bg-emerald-600", enable);
    btn.classList.toggle("text-white", enable);
  }
}

let _lastMenuDismissAt = 0;
function dismissNativeVideoMenu() {
  const now = Date.now();
  if (now - _lastMenuDismissAt < 120) return;
  _lastMenuDismissAt = now;

  const modal = document.getElementById("player-modal");
  const video = document.getElementById("player-video");
  if (!modal || !modal.open || !video || !video.getAttribute("src")) return;

  if (document.activeElement === video) video.blur();
  // Briefly toggling controls forces mobile browser Shadow DOM overflow popups (3-dots menu) to close without stopping playback
  video.controls = false;
  requestAnimationFrame(() => {
    if (modal.open) video.controls = true;
  });
}

function _formatSubOffset(sec) {
  const rounded = Math.round(sec * 10) / 10;
  if (Math.abs(rounded) < 0.05) return "0.0s";
  return `${rounded > 0 ? "+" : ""}${rounded.toFixed(1)}s`;
}

function _updateSubSyncUI() {
  const readout = document.getElementById("player-sub-offset-readout");
  const badge = document.getElementById("player-sub-sync-badge");
  const saveBtn = document.getElementById("player-sub-save-btn");
  const speedSelect = document.getElementById("player-sub-speed-select");
  const txt = _formatSubOffset(playerSubOffsetSec);
  const speedChanged = Math.abs(playerSubSpeedFactor - 1.0) >= 0.0005;
  const changed = Math.abs(playerSubOffsetSec) >= 0.05 || speedChanged;

  if (readout) {
    readout.textContent = txt;
    readout.className = changed
      ? "min-w-[3.4rem] text-center font-mono font-semibold text-emerald-700 dark:text-emerald-300 px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/30"
      : "min-w-[3.4rem] text-center font-mono font-semibold text-slate-800 dark:text-white px-1.5 py-0.5 rounded bg-slate-200/80 dark:bg-slate-800";
  }
  if (badge) {
    if (changed) {
      badge.textContent = speedChanged && Math.abs(playerSubOffsetSec) < 0.05 ? `${playerSubSpeedFactor.toFixed(3)}x` : txt;
      badge.classList.remove("hidden");
    } else {
      badge.textContent = "";
      badge.classList.add("hidden");
    }
  }
  if (saveBtn) {
    saveBtn.disabled = !changed;
  }
  if (speedSelect && !speedChanged) {
    speedSelect.value = "1";
  }
}

function _captureBaseCuesIfReady(video) {
  if (!video || !video.textTracks || !video.textTracks[0]) return false;
  const track = video.textTracks[0];
  if (!track.cues || track.cues.length === 0) return false;
  if (playerSubBaseCues.length !== track.cues.length) {
    playerSubBaseCues = [];
    for (let i = 0; i < track.cues.length; i++) {
      playerSubBaseCues.push({
        start: track.cues[i].startTime,
        end: track.cues[i].endTime,
      });
    }
  }
  return true;
}

function _applyLiveSubOffset(offsetSec, speedFactor = playerSubSpeedFactor) {
  const video = document.getElementById("player-video");
  playerSubOffsetSec = Math.round(offsetSec * 10) / 10;
  playerSubSpeedFactor = Number(speedFactor) || 1.0;
  _updateSubSyncUI();
  if (!video || !video.textTracks || !video.textTracks[0]) return;
  const tt = video.textTracks[0];
  if (!_captureBaseCuesIfReady(video)) return;

  const anchor = playerSubBaseCues.length ? playerSubBaseCues[0].start : 0;
  for (let i = 0; i < tt.cues.length; i++) {
    const base = playerSubBaseCues[i];
    const dur = Math.max(0.1, (base.end - base.start) * playerSubSpeedFactor);
    const ns = Math.max(0, anchor + (base.start - anchor) * playerSubSpeedFactor + playerSubOffsetSec);
    const ne = Math.max(ns + Math.min(dur, 0.25), anchor + (base.end - anchor) * playerSubSpeedFactor + playerSubOffsetSec);
    tt.cues[i].startTime = ns;
    tt.cues[i].endTime = ne;
  }
}

function setSubtitleSpeedFactor(val) {
  const parsed = parseFloat(val);
  const factor = isFinite(parsed) && parsed >= 0.8 && parsed <= 1.25 ? parsed : 1.0;
  _applyLiveSubOffset(playerSubOffsetSec, factor);
  if (Math.abs(factor - 1.0) >= 0.0005) {
    showToast(`Subtitle FPS speed set to ${factor.toFixed(4)}x (anchored at Line #1 — click Save to File to keep)`, "info");
  } else {
    showToast("Subtitle FPS speed reset to Normal (1.0x)", "info");
  }
}

function togglePlayerSubSyncBar(forceState = null) {
  const bar = document.getElementById("player-sub-sync-bar");
  const btn = document.getElementById("player-sub-sync-toggle-btn");
  if (!bar) return;
  const show = forceState !== null ? Boolean(forceState) : bar.classList.contains("hidden");
  bar.classList.toggle("hidden", !show);
  if (btn) {
    btn.classList.toggle("border-emerald-500", show);
    btn.classList.toggle("bg-emerald-500/10", show);
  }
  if (show && window.lucide) lucide.createIcons({ root: bar });
}

function nudgeSubtitleOffset(deltaSec, quiet = false) {
  const next = Math.max(-600, Math.min(600, (playerSubOffsetSec || 0) + deltaSec));
  _applyLiveSubOffset(next);
  if (!quiet) {
    const hint = Math.abs(playerSubOffsetSec) >= 0.05 ? " (click Save to File to keep)" : "";
    showToast(`Subtitle sync: ${_formatSubOffset(playerSubOffsetSec)}${hint}`, "info");
  }
}

function resetSubtitleOffset() {
  _applyLiveSubOffset(0, 1.0);
  showToast("Subtitle sync and FPS speed reset to 0.0s / 1.0x", "info");
}

function anchorSubtitleLineNow() {
  const video = document.getElementById("player-video");
  if (!video || !video.textTracks || !video.textTracks[0]) {
    showToast("Subtitles are still loading — try again in a second.", "info");
    return;
  }
  if (!_captureBaseCuesIfReady(video) || playerSubBaseCues.length === 0) {
    showToast("No subtitle cues loaded yet.", "info");
    return;
  }
  const nowT = video.currentTime || 0;
  // Anchor the very first subtitle cue (Line #1) to `nowT`, shifting the entire file uniformly
  // so every subsequent line keeps its exact relative timing from the subtitle file.
  const firstCue = playerSubBaseCues[0];
  const targetOffset = nowT - firstCue.start;
  if (Math.abs(targetOffset) > 600) {
    showToast("Playback position is more than 10 minutes away from Line #1 — seek near the first spoken line first.", "error");
    return;
  }
  _applyLiveSubOffset(targetOffset);
  togglePlayerSubSyncBar(true);

  let preview = "";
  try {
    const rawText = (video.textTracks[0].cues[0]?.text || "").replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
    if (rawText) preview = ` ("${rawText.length > 34 ? rawText.slice(0, 34) + "…" : rawText}")`;
  } catch (_) {}

  showToast(`Started subtitle${preview} at ${formatPlayerClock(nowT)} → ${_formatSubOffset(playerSubOffsetSec)} (click Save to File to keep)`, "success");
}

async function autoSyncPlayerSubtitles() {
  if (!currentPlayerPath) return;
  const decodedPath = _decodeSafe(currentPlayerPath);
  const btn = document.getElementById("player-sub-autosync-btn");
  const origHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-3 h-3 animate-spin"></i><span>Scanning...</span>`;
    if (window.lucide) lucide.createIcons({ root: btn });
  }
  try {
    const res = await fetch(`/api/files/subtitle/autosync?path=${encodeURIComponent(decodedPath)}`, {
      method: "POST",
    });
    const data = await _readJsonSafe(res, {});
    if (res.ok && data.success) {
      const off = Number(data.suggested_offset || 0);
      if (Math.abs(off) >= 0.1) {
        _applyLiveSubOffset(off);
        showToast(`Auto-Sync (${data.confidence}): ${_formatSubOffset(off)} — ${data.reason}`, data.confidence === "high" ? "success" : "info");
      } else {
        showToast(`Subtitles already look aligned (${data.reason})`, "info");
      }
    } else {
      showToast(_readApiErr(data, "Auto-Sync could not analyze this video."), "error");
    }
  } catch (err) {
    showToast("Auto-Sync error: " + err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
      if (window.lucide) lucide.createIcons({ root: btn });
    }
  }
}

async function saveSubtitleOffsetToFile() {
  const speedChanged = Math.abs(playerSubSpeedFactor - 1.0) >= 0.0005;
  if (!currentPlayerPath || (Math.abs(playerSubOffsetSec) < 0.05 && !speedChanged)) return;
  const decodedPath = _decodeSafe(currentPlayerPath);
  const offsetToSave = playerSubOffsetSec;
  const speedToSave = playerSubSpeedFactor;
  const anchorToSave = playerSubBaseCues.length ? playerSubBaseCues[0].start : 0;
  const btn = document.getElementById("player-sub-save-btn");
  const origHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-3 h-3 animate-spin"></i><span>Saving...</span>`;
    if (window.lucide) lucide.createIcons({ root: btn });
  }
  try {
    const qs = `path=${encodeURIComponent(decodedPath)}&offset_seconds=${encodeURIComponent(offsetToSave)}&speed_factor=${encodeURIComponent(speedToSave)}&anchor_seconds=${encodeURIComponent(anchorToSave)}`;
    const res = await fetch(`/api/files/subtitle/shift?${qs}`, {
      method: "POST",
    });
    const data = await _readJsonSafe(res, {});
    if (res.ok && data.success) {
      const video = document.getElementById("player-video");
      playerSubBaseCues = [];
      playerSubOffsetSec = 0;
      playerSubSpeedFactor = 1.0;
      _updateSubSyncUI();
      if (video && data.subtitle_url) {
        attachSubtitleTrackToPlayer(video, data.subtitle_url);
      }
      const speedNote = Math.abs(speedToSave - 1.0) >= 0.0005 ? ` @ ${speedToSave.toFixed(4)}x` : "";
      showToast(`Saved ${_formatSubOffset(offsetToSave)}${speedNote} to subtitle file (${data.shifted_cues} lines updated)!`, "success");
      await loadLibrary(false, true);
    } else {
      showToast(_readApiErr(data, "Could not save subtitle timing."), "error");
    }
  } catch (err) {
    showToast("Save subtitle error: " + err.message, "error");
  } finally {
    if (btn) {
      btn.innerHTML = origHtml;
      btn.disabled = Math.abs(playerSubOffsetSec) < 0.05 && Math.abs(playerSubSpeedFactor - 1.0) < 0.0005;
      if (window.lucide) lucide.createIcons({ root: btn });
    }
  }
}

function attachSubtitleTrackToPlayer(video, subUrl) {
  if (!video || !subUrl) return;
  const subBtn = document.getElementById("player-sub-toggle-btn");
  const syncToggleBtn = document.getElementById("player-sub-sync-toggle-btn");
  const existingTracks = video.querySelectorAll("track");
  existingTracks.forEach(t => t.remove());

  currentPlayerSubUrl = subUrl;
  playerSubBaseCues = [];
  playerSubOffsetSec = 0;
  playerSubSpeedFactor = 1.0;
  _updateSubSyncUI();

  const track = document.createElement("track");
  track.kind = "subtitles";
  track.label = "English";
  track.srclang = "en";
  track.src = subUrl;
  track.default = true;
  track.addEventListener("load", () => {
    _captureBaseCuesIfReady(video);
    if (Math.abs(playerSubOffsetSec) >= 0.05) {
      _applyLiveSubOffset(playerSubOffsetSec);
    }
  });
  video.appendChild(track);

  playerSubtitlesActive = true;
  if (subBtn) {
    subBtn.classList.remove("hidden");
    _updatePlayerSubButtonUI(true);
  }
  if (syncToggleBtn) {
    syncToggleBtn.classList.remove("hidden");
    if (window.lucide) lucide.createIcons({ root: syncToggleBtn });
  }

  setTimeout(() => {
    if (video.textTracks && video.textTracks[0]) {
      video.textTracks[0].mode = playerSubtitlesActive ? "showing" : "disabled";
      _captureBaseCuesIfReady(video);
    }
  }, 150);
}

function openPlayerModal(encodedPath, encodedTitle, encodedSubUrl = null) {
  const modal = document.getElementById("player-modal");
  const video = document.getElementById("player-video");
  const titleEl = document.getElementById("player-title");
  const dlBtn = document.getElementById("player-download-btn");
  const errDlBtn = document.getElementById("player-error-download-btn");
  const errBanner = document.getElementById("player-error-banner");
  const subBtn = document.getElementById("player-sub-toggle-btn");
  const speedBtn = document.getElementById("player-speed-btn");
  const pipBtn = document.getElementById("player-pip-btn");
  const audioNotice = document.getElementById("player-audio-only-notice");

  if (!modal || !video) return;

  video.controls = true;
  video.playbackRate = 1;
  if (speedBtn) speedBtn.textContent = "1x";
  if (pipBtn) {
    if (document.pictureInPictureEnabled && !video.disablePictureInPicture) {
      pipBtn.classList.remove("hidden");
      if (window.lucide) lucide.createIcons({ root: pipBtn });
    } else {
      pipBtn.classList.add("hidden");
    }
  }

  const rawPath = _decodeSafe(encodedPath);
  const title = encodedTitle ? _decodeSafe(encodedTitle) : rawPath.split('/').pop();

  currentPlayerPath = encodedPath;
  currentPlayerTitle = title;

  const matchedFile = Array.isArray(libraryFiles) ? libraryFiles.find(f => f.relative_path === rawPath) : null;
  const cacheKey = matchedFile && matchedFile.modified_at ? `?v=${encodeURIComponent(matchedFile.modified_at)}` : `?t=${Date.now()}`;
  const streamUrl = `/api/files/stream/${encodedPath}${cacheKey}`;
  const downloadUrl = `/api/files/download/${encodedPath}`;

  if (titleEl) titleEl.textContent = title;
  if (dlBtn) dlBtn.href = downloadUrl;
  if (errDlBtn) errDlBtn.href = downloadUrl;
  if (errBanner) errBanner.classList.add("hidden");
  if (audioNotice) audioNotice.classList.add("hidden");

  // Clean previous tracks & attach subtitles if available (direct arg, cached library match, or live endpoint lookup)
  const existingTracks = video.querySelectorAll("track");
  existingTracks.forEach(t => t.remove());

  const resolvedSubUrl = encodedSubUrl
    ? _decodeSafe(encodedSubUrl)
    : (matchedFile && matchedFile.subtitle_url ? matchedFile.subtitle_url : null);

  if (resolvedSubUrl) {
    attachSubtitleTrackToPlayer(video, resolvedSubUrl);
  } else {
    if (subBtn) subBtn.classList.add("hidden");
    fetch(`/api/files/subtitle?path=${encodeURIComponent(rawPath)}`, { cache: "no-store" })
      .then(res => res.ok ? res.json() : null)
      .then(data => {
        if (data && data.subtitle_url && currentPlayerPath === encodedPath && modal.open) {
          attachSubtitleTrackToPlayer(video, data.subtitle_url);
        }
      })
      .catch(() => {});
  }

  video.onerror = () => {
    setPlayerBuffering(false);
    if (!video.getAttribute("src")) return;
    if (video.error && video.error.code === 1) return; // Ignore intentional abort
    if (errBanner) {
      errBanner.classList.remove("hidden");
      if (window.lucide) lucide.createIcons({ root: errBanner });
    }
  };

  video.onloadstart = () => setPlayerBuffering(true);
  video.onwaiting = () => setPlayerBuffering(true);
  video.oncanplay = () => {
    setPlayerBuffering(false);
    updatePlayerTransportUI();
  };
  video.onplaying = () => {
    setPlayerBuffering(false);
    updatePlayerTransportUI();
  };
  video.onplay = updatePlayerTransportUI;
  video.onpause = updatePlayerTransportUI;
  video.onvolumechange = updatePlayerTransportUI;
  video.ontimeupdate = updatePlayerTransportUI;

  video.onloadedmetadata = () => {
    updatePlayerTransportUI();
    let notice = document.getElementById("player-audio-only-notice");
    if (video.videoWidth === 0 && video.videoHeight === 0) {
      if (pipBtn) pipBtn.classList.add("hidden");
      if (!notice) {
        notice = document.createElement("div");
        notice.id = "player-audio-only-notice";
        // Leave bottom-14 clear so native <video> transport controls remain clickable
        notice.className = "absolute inset-x-0 top-0 bottom-14 flex flex-col items-center justify-center bg-slate-950/95 text-center p-6 z-10 select-none";
        notice.innerHTML = `
          <div class="w-16 h-16 rounded-full bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center text-emerald-400 mb-3 animate-pulse">
            <i data-lucide="music" aria-hidden="true" class="w-8 h-8"></i>
          </div>
          <h4 class="text-base font-semibold text-white mb-1">Audio Track Active</h4>
          <p class="text-xs text-slate-400 max-w-sm mb-3">Playing audio-only stream without video frames.</p>
          <span class="text-[11px] font-mono text-emerald-400 bg-emerald-500/10 px-2.5 py-1 rounded-full border border-emerald-500/20">Audio &bull; ${(isFinite(video.duration) && video.duration > 0) ? formatPlayerClock(video.duration) : 'Audio Stream'}</span>
        `;
        video.parentElement.appendChild(notice);
        if (window.lucide) lucide.createIcons({ root: notice });
      } else {
        notice.classList.remove("hidden");
      }
    } else if (notice) {
      notice.classList.add("hidden");
    }
  };

  video.src = streamUrl;
  if (typeof openDialog === 'function') {
    openDialog("player-modal");
  } else if (typeof modal.showModal === 'function') {
    if (!modal.open) modal.showModal();
  }
  video.play().catch(() => {});
}

async function repairCurrentPlayerFile() {
  if (!currentPlayerPath) return;
  const decodedPath = _decodeSafe(currentPlayerPath);
  const btn = document.getElementById("player-repair-btn");
  const origHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-3.5 h-3.5 animate-spin"></i><span class="hidden sm:inline">Repairing...</span>`;
    if (window.lucide) lucide.createIcons({ root: btn });
  }
  showToast("Repairing & optimizing video for web playback...", "info");

  try {
    const res = await fetch(`/api/files/repair?path=${encodeURIComponent(decodedPath)}`, {
      method: 'POST'
    });
    const data = await _readJsonSafe(res, {});
    if (res.ok && data.success) {
      showToast(data.message || "Video repaired! Reloading player...", "success");
      const errBanner = document.getElementById("player-error-banner");
      if (errBanner) errBanner.classList.add("hidden");

      const video = document.getElementById("player-video");
      if (video) {
        video.src = `/api/files/stream/${currentPlayerPath}?t=${Date.now()}`;
        video.play().catch(() => {});
      }
      await loadLibrary(false, true);
    } else {
      showToast(_readApiErr(data, "Repair could not be completed automatically. Use 'Save' to play in VLC."), res.ok ? "info" : "error");
    }
  } catch (e) {
    showToast("Repair error: " + e.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
      if (window.lucide) lucide.createIcons({ root: btn });
    }
  }
}

function cleanupPlayerState() {
  const video = document.getElementById("player-video");
  const errBanner = document.getElementById("player-error-banner");
  const subBtn = document.getElementById("player-sub-toggle-btn");
  const syncToggleBtn = document.getElementById("player-sub-sync-toggle-btn");
  const speedBtn = document.getElementById("player-speed-btn");
  const pipBtn = document.getElementById("player-pip-btn");
  const audioNotice = document.getElementById("player-audio-only-notice");

  if (errBanner) errBanner.classList.add("hidden");
  setPlayerBuffering(false);
  togglePlayerTheaterMode(false);
  togglePlayerSubSyncBar(false);
  if (subBtn) subBtn.classList.add("hidden");
  if (syncToggleBtn) syncToggleBtn.classList.add("hidden");
  if (pipBtn) pipBtn.classList.add("hidden");
  if (speedBtn) speedBtn.textContent = "1x";
  if (audioNotice) audioNotice.classList.add("hidden");
  currentPlayerPath = null;
  currentPlayerTitle = null;
  currentPlayerSubUrl = null;
  playerSubBaseCues = [];
  playerSubOffsetSec = 0;
  playerSubSpeedFactor = 1.0;
  _updateSubSyncUI();

  if (video) {
    if (document.pictureInPictureElement === video) {
      document.exitPictureInPicture().catch(() => {});
    }
    video.onerror = null;
    video.playbackRate = 1;
    video.controls = true;
    video.pause();
    video.removeAttribute("src");
    video.load();
  }
}

function closePlayerModal() {
  cleanupPlayerState();
  if (typeof closeDialog === 'function') {
    closeDialog("player-modal");
  } else {
    const modal = document.getElementById("player-modal");
    if (modal && modal.open) modal.close();
  }
}

function promptDeleteFile(encodedPath) {
  const relativePath = _decodeSafe(encodedPath);
  showConfirm({
    title: 'Delete Media File',
    message: `Are you sure you want to permanently delete:\n"${relativePath}"?`,
    okText: 'Delete File',
    okColor: 'rose',
    onConfirm: async () => {
      const prevFiles = [...libraryFiles];
      libraryFiles = libraryFiles.filter(f => f.relative_path !== relativePath);
      renderCategoryPills(libraryFiles);
      filterLibrary();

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
        mobileBadge.classList.toggle("hidden", libraryFiles.length === 0);
      }

      try {
        const res = await fetch(`/api/files?path=${encodeURIComponent(relativePath)}`, {
          method: 'DELETE'
        });
        if (res.ok) {
          showToast("File deleted successfully", "success");
          if (typeof loadStorage === "function") loadStorage();
          loadLibrary(false, true);
        } else {
          const errData = await _readJsonSafe(res, {});
          libraryFiles = prevFiles;
          renderCategoryPills(libraryFiles);
          filterLibrary();
          showToast(_readApiErr(errData, "Failed to delete file"), "error");
        }
      } catch (e) {
        libraryFiles = prevFiles;
        renderCategoryPills(libraryFiles);
        filterLibrary();
        showToast("Delete error: " + e.message, "error");
      }
    }
  });
}

async function regenerateThumbnail(event, encodedRelPath, btnEl) {
  if (event) {
    event.stopPropagation();
    event.preventDefault();
  }
  const relPath = _decodeSafe(encodedRelPath);

  if (!window.thumbCycles) window.thumbCycles = {};
  window.thumbCycles[relPath] = (window.thumbCycles[relPath] || 0) + 1;
  const cycle = window.thumbCycles[relPath];

  let origHTML = '';
  if (btnEl) {
    btnEl.disabled = true;
    origHTML = btnEl.innerHTML;
    btnEl.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-4 h-4 animate-spin text-emerald-500"></i>`;
    if (window.lucide) lucide.createIcons({ root: btnEl });
  }

  try {
    showToast(`Extracting action frame (scene #${cycle})...`, "info");
    const res = await fetch(`/api/files/thumbnail/regenerate?path=${encodeURIComponent(relPath)}&cycle=${cycle}`, {
      method: "POST"
    });
    const data = await _readJsonSafe(res, { detail: res.statusText || "Server error" });
    if (res.ok && data.success) {
      const timeLabel = data.timestamp_str ? ` (${data.timestamp_str})` : '';
      showToast(`Updated thumbnail: scene #${cycle}${timeLabel}`, "success");
      const bust = Date.now();
      if (!window.thumbBustMap) window.thumbBustMap = {};
      window.thumbBustMap[relPath] = bust;
      try {
        const stored = JSON.parse(localStorage.getItem('viddor_thumb_busts') || '{}');
        stored[relPath] = bust;
        localStorage.setItem('viddor_thumb_busts', JSON.stringify(stored));
      } catch (_) {}

      const imgs = Array.from(document.querySelectorAll('img[data-relpath]')).filter(img => img.dataset.relpath === encodedRelPath);
      if (imgs.length > 0) {
        imgs.forEach(img => {
          const base = img.src.split('?')[0];
          img.src = `${base}?v=${bust}`;
          img.style.display = 'block';
        });
      } else {
        filterLibrary();
      }

      if (btnEl) {
        btnEl.innerHTML = `<i data-lucide="check" aria-hidden="true" class="w-4 h-4 text-emerald-500"></i>`;
        if (window.lucide) lucide.createIcons({ root: btnEl });
        setTimeout(() => {
          btnEl.disabled = false;
          btnEl.innerHTML = origHTML || `<i data-lucide="camera" aria-hidden="true" class="w-4 h-4"></i>`;
          if (window.lucide) lucide.createIcons({ root: btnEl });
        }, 1200);
      }

      await loadLibrary(false, true);
    } else {
      showToast(_readApiErr(data, "Could not generate thumbnail from video"), "error");
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.innerHTML = origHTML || `<i data-lucide="camera" aria-hidden="true" class="w-4 h-4"></i>`;
        if (window.lucide) lucide.createIcons({ root: btnEl });
      }
    }
  } catch (err) {
    showToast("Thumbnail generation failed: " + (err.message || err), "error");
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origHTML || `<i data-lucide="camera" aria-hidden="true" class="w-4 h-4"></i>`;
      if (window.lucide) lucide.createIcons({ root: btnEl });
    }
  }
}

async function repairLibraryFile(event, encodedPath, btnEl) {
  if (event) {
    event.stopPropagation();
    event.preventDefault();
  }
  const relPath = _decodeSafe(encodedPath);

  let origHTML = '';
  if (btnEl) {
    btnEl.disabled = true;
    origHTML = btnEl.innerHTML;
    btnEl.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-4 h-4 animate-spin text-blue-500"></i>`;
    if (window.lucide) lucide.createIcons({ root: btnEl });
  }

  showToast("Repairing & optimizing audio/video...", "info");
  try {
    const res = await fetch(`/api/files/repair?path=${encodeURIComponent(relPath)}`, {
      method: "POST"
    });
    const data = await _readJsonSafe(res, { message: res.statusText || "Server error" });
    if (res.ok && data.success) {
      showToast(`Optimized: ${data.message}`, "success");
      if (btnEl) {
        btnEl.innerHTML = `<i data-lucide="check" aria-hidden="true" class="w-4 h-4 text-blue-500"></i>`;
        if (window.lucide) lucide.createIcons({ root: btnEl });
        setTimeout(() => {
          btnEl.disabled = false;
          btnEl.innerHTML = origHTML || `<i data-lucide="wrench" aria-hidden="true" class="w-4 h-4"></i>`;
          if (window.lucide) lucide.createIcons({ root: btnEl });
        }, 1200);
      }
      await loadLibrary(false, true);
    } else {
      showToast(_readApiErr(data, "File is already optimal for playback"), res.ok ? "info" : "error");
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.innerHTML = origHTML || `<i data-lucide="wrench" aria-hidden="true" class="w-4 h-4"></i>`;
        if (window.lucide) lucide.createIcons({ root: btnEl });
      }
    }
  } catch (err) {
    showToast("Optimization failed: " + (err.message || err), "error");
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origHTML || `<i data-lucide="wrench" aria-hidden="true" class="w-4 h-4"></i>`;
      if (window.lucide) lucide.createIcons({ root: btnEl });
    }
  }
}

// Move file to another collection folder modal & action
let currentMoveFilePath = null;
let currentMoveFileName = null;

function promptMoveFile(encodedPath, encodedTitle, encodedCategory) {
  const filePath = _decodeSafe(encodedPath);
  const safeTitle = encodedTitle ? _decodeSafe(encodedTitle) : filePath.split('/').pop();
  const currentCategory = encodedCategory ? _decodeSafe(encodedCategory) : "";
  const esc = typeof escapeHtml === 'function' ? escapeHtml : (s => String(s || ''));

  currentMoveFilePath = filePath;
  currentMoveFileName = safeTitle;

  const modal = document.getElementById("file-move-modal");
  const fileNameEl = document.getElementById("move-file-name");
  const selectEl = document.getElementById("move-folder-select");

  if (!modal || !fileNameEl || !selectEl) return;

  fileNameEl.textContent = safeTitle;

  let html = `<option value="">Root (Downloads Default)</option>`;
  if (Array.isArray(window.cachedCategoriesDetails)) {
    window.cachedCategoriesDetails.forEach(c => {
      const isCurrent = (currentCategory || "").toLowerCase() === c.name.toLowerCase();
      html += `<option value="${esc(c.name)}" ${isCurrent ? 'disabled' : ''}>${esc(c.name)} ${isCurrent ? '(Current Folder)' : ''}</option>`;
    });
  }
  selectEl.innerHTML = html;

  if (typeof openDialog === 'function') {
    openDialog("file-move-modal");
  } else if (typeof modal.showModal === 'function' && !modal.open) {
    modal.showModal();
  }
}

function closeMoveModal() {
  currentMoveFilePath = null;
  currentMoveFileName = null;
  if (typeof closeDialog === 'function') {
    closeDialog("file-move-modal");
  } else {
    const modal = document.getElementById("file-move-modal");
    if (modal && modal.open) modal.close();
  }
}

async function executeMoveFileConfirmed() {
  if (!currentMoveFilePath) return;

  const selectEl = document.getElementById("move-folder-select");
  const targetCategory = selectEl ? selectEl.value : "";
  const btn = document.getElementById("move-modal-submit-btn");
  const origHtml = btn ? btn.innerHTML : "";

  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-3.5 h-3.5 animate-spin"></i><span>Moving...</span>`;
    if (window.lucide) lucide.createIcons({ root: btn });
  }

  try {
    const res = await fetch("/api/files/move", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        relative_path: currentMoveFilePath,
        target_category: targetCategory || null
      })
    });
    const data = await _readJsonSafe(res, {});
    if (res.ok && data.success) {
      const destName = targetCategory || "Downloads Root";
      showToast(`Moved "${currentMoveFileName}" to ${destName}`, "success");
      closeMoveModal();
      await loadLibrary(false, true);
      if (typeof loadCategoriesList === "function") await loadCategoriesList();
    } else {
      showToast(_readApiErr(data, "Failed to move file"), "error");
    }
  } catch (err) {
    showToast("Move failed: " + err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
      if (window.lucide) lucide.createIcons({ root: btn });
    }
  }
}

// Native <dialog> cleanup & player keyboard shortcuts
document.addEventListener("DOMContentLoaded", () => {
  const playerModal = document.getElementById("player-modal");
  if (playerModal) {
    playerModal.addEventListener("close", cleanupPlayerState);
    // Tapping outside the <video> surface (backdrop or modal chrome) closes stuck mobile 3-dots menus without exiting playback
    playerModal.addEventListener("click", (e) => {
      const video = document.getElementById("player-video");
      if (!video) return;
      if (e.target === playerModal || (!video.contains(e.target) && !e.target.closest("button, a, input, select, #player-error-banner"))) {
        dismissNativeVideoMenu();
      }
    });
  }

  const moveModal = document.getElementById("file-move-modal");
  if (moveModal) {
    moveModal.addEventListener("close", () => {
      currentMoveFilePath = null;
      currentMoveFileName = null;
    });
  }

  // Player keyboard shortcuts when video player dialog is open (capture phase prevents native <video> double-toggling Space/Arrows!)
  document.addEventListener("keydown", (e) => {
    if (!playerModal || !playerModal.open) return;
    const tag = (document.activeElement?.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    const video = document.getElementById("player-video");
    if (!video) return;

    if (e.code === "Space" && tag !== "BUTTON" && tag !== "A") {
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;
      if (video.paused) video.play().catch(() => {});
      else video.pause();
    } else if (e.code === "ArrowLeft") {
      e.preventDefault();
      e.stopPropagation();
      video.currentTime = Math.max(0, (video.currentTime || 0) - 5);
    } else if (e.code === "ArrowRight") {
      e.preventDefault();
      e.stopPropagation();
      const maxDur = (isFinite(video.duration) && video.duration > 0) ? video.duration : Infinity;
      video.currentTime = Math.min(maxDur, (video.currentTime || 0) + 5);
    } else if (e.code === "KeyM") {
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;
      video.muted = !video.muted;
      showToast(video.muted ? "Muted" : "Unmuted", "info");
    } else if (e.code === "KeyC") {
      const subBtn = document.getElementById("player-sub-toggle-btn");
      if (subBtn && !subBtn.classList.contains("hidden")) {
        e.preventDefault();
        e.stopPropagation();
        if (e.repeat) return;
        togglePlayerSubtitles();
      }
    } else if (e.code === "KeyG" || e.key === "[") {
      const syncBtn = document.getElementById("player-sub-sync-toggle-btn");
      if (syncBtn && !syncBtn.classList.contains("hidden")) {
        e.preventDefault();
        e.stopPropagation();
        togglePlayerSubSyncBar(true);
        nudgeSubtitleOffset(-0.5);
      }
    } else if (e.code === "KeyH" || e.key === "]") {
      const syncBtn = document.getElementById("player-sub-sync-toggle-btn");
      if (syncBtn && !syncBtn.classList.contains("hidden")) {
        e.preventDefault();
        e.stopPropagation();
        togglePlayerSubSyncBar(true);
        nudgeSubtitleOffset(0.5);
      }
    } else if (e.code === "KeyJ") {
      e.preventDefault();
      e.stopPropagation();
      seekPlayerBy(-10);
    } else if (e.code === "KeyL") {
      e.preventDefault();
      e.stopPropagation();
      seekPlayerBy(10);
    } else if (e.code === "KeyT") {
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;
      togglePlayerTheaterMode();
    } else if (e.code === "KeyF") {
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;
      if (document.fullscreenElement) {
        document.exitFullscreen().catch(() => {});
      } else if (video.requestFullscreen) {
        video.requestFullscreen().catch(() => {});
      }
    }
  }, true);
});
