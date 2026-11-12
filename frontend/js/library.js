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
    libraryFiles = JSON.parse(cached);
  }
  if (cachedCats) {
    window.cachedCategoriesDetails = JSON.parse(cachedCats);
  }
  if (cachedBusts) {
    window.thumbBustMap = JSON.parse(cachedBusts);
  }
} catch (_) {}

function renderSkeletonGrid() {
  const container = document.getElementById("library-grid");
  const emptyState = document.getElementById("library-empty");
  if (!container || (libraryFiles && libraryFiles.length > 0)) return;
  if (emptyState) emptyState.classList.add("hidden");
  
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

  // Immediate 0ms instant display if we have any files in memory or cache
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
    const filesData = await res.json().catch(() => ({ files: [], categories: [] }));

    hasInitialFetchCompleted = true;
    libraryFiles = filesData.files || [];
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

function renderCategoryPills(files) {
  const bar = document.getElementById("library-category-bar");
  if (!bar) return;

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
      <button onclick="promptCreateCategory()" class="px-2.5 py-1 rounded-full text-xs font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-600 dark:text-emerald-400 border border-dashed border-emerald-500/40 flex items-center space-x-1 flex-shrink-0 whitespace-nowrap transition" title="Create new collection folder">
        <i data-lucide="folder-plus" class="w-3 h-3"></i>
        <span>+ Folder</span>
      </button>
    `;
    if (window.lucide) lucide.createIcons({ root: bar });
    return;
  }

  let html = `
    <button onclick="selectCategoryFilter(null)" class="category-pill ${selectedCategoryFilter === null ? 'active bg-emerald-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'} px-3 py-1 rounded-full text-xs font-semibold shadow-sm transition whitespace-nowrap">
      All (${files.length})
    </button>
  `;

  if (uncategorizedCount > 0 || catNames.length > 0) {
    html += `
      <button onclick="selectCategoryFilter('__uncategorized__')" class="category-pill ${selectedCategoryFilter === '__uncategorized__' ? 'active bg-emerald-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'} px-3 py-1 rounded-full text-xs font-semibold shadow-sm transition whitespace-nowrap">
        General (${uncategorizedCount})
      </button>
    `;
  }

  catNames.forEach(cat => {
    const isAct = selectedCategoryFilter === cat;
    const count = categories[cat] || 0;
    const safeCat = encodeURIComponent(cat).replace(/'/g, "%27");
    html += `
      <button onclick="selectCategoryFilter(decodeURIComponent('${safeCat}'))" class="category-pill ${isAct ? 'active bg-emerald-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'} px-3 py-1 rounded-full text-xs font-semibold shadow-sm transition whitespace-nowrap">
        ${cat} (${count})
      </button>
    `;
  });

  html += `
    <button onclick="promptCreateCategory()" class="px-2.5 py-1 rounded-full text-xs font-medium bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-600 dark:text-emerald-400 border border-dashed border-emerald-500/40 flex items-center space-x-1 flex-shrink-0 whitespace-nowrap transition" title="Create new collection folder">
      <i data-lucide="folder-plus" class="w-3 h-3"></i>
      <span>+ Folder</span>
    </button>
  `;

  bar.innerHTML = html;
  if (window.lucide) lucide.createIcons({ root: bar });
}

function selectCategoryFilter(category) {
  selectedCategoryFilter = category;
  renderCategoryPills(libraryFiles);
  filterLibrary();
}

function filterLibrary() {
  const query = (document.getElementById("library-search")?.value || "").toLowerCase().trim();
  let filtered = libraryFiles;

  if (selectedCategoryFilter === '__uncategorized__') {
    filtered = filtered.filter(f => !f.category);
  } else if (selectedCategoryFilter !== null) {
    filtered = filtered.filter(f => f.category === selectedCategoryFilter);
  }

  if (query) {
    filtered = filtered.filter(f => f.name.toLowerCase().includes(query) || (f.category && f.category.toLowerCase().includes(query)));
  }

  renderLibrary(filtered);
}

function renderLibrary(files) {
  const container = document.getElementById("library-grid");
  const emptyState = document.getElementById("library-empty");

  if (!container) return;

  if (files.length === 0) {
    if (!hasInitialFetchCompleted) {
      renderSkeletonGrid();
      return;
    }
    container.innerHTML = "";
    if (emptyState) emptyState.classList.remove("hidden");
    return;
  }

  if (emptyState) emptyState.classList.add("hidden");

  container.innerHTML = files.map(file => {
    const safeRelPath = encodeURIComponent(file.relative_path).replace(/'/g, "%27");
    const safeTitle = encodeURIComponent(file.name).replace(/'/g, "%27");
    const safeCat = encodeURIComponent(file.category || "").replace(/'/g, "%27");
    const safeSub = file.subtitle_url ? encodeURIComponent(file.subtitle_url).replace(/'/g, "%27") : "";
    const downloadUrl = `/api/files/download/${safeRelPath}`;
    const displayTitle = file.name.replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    const thumbBust = (window.thumbBustMap && window.thumbBustMap[file.relative_path])
      ? window.thumbBustMap[file.relative_path]
      : encodeURIComponent(file.modified || '');

    return `
      <div class="v-card v-card-hover overflow-hidden flex flex-col justify-between">
        <!-- Thumbnail / Preview Area -->
        <div class="relative aspect-video bg-slate-900 flex items-center justify-center overflow-hidden group cursor-pointer" onclick="openPlayerModal('${safeRelPath}', '${safeTitle}', '${safeSub}')">
          ${file.thumbnail_url ? `
            <img src="${file.thumbnail_url}?v=${thumbBust}" data-relpath="${safeRelPath}" alt="${displayTitle}" class="w-full h-full object-cover group-hover:scale-105 transition duration-200" onerror="this.style.display='none'">
          ` : ''}
          <div class="absolute inset-0 bg-black/40 group-hover:bg-black/20 flex items-center justify-center transition">
            <div class="w-10 h-10 rounded-full bg-emerald-600 text-white flex items-center justify-center shadow-md group-hover:scale-110 transition">
              <i data-lucide="${file.is_video ? 'play' : 'music'}" class="w-5 h-5 fill-current"></i>
            </div>
          </div>
          <!-- Type Badge & CC indicator -->
          <div class="absolute top-2 left-2 flex items-center space-x-1">
            <span class="px-1.5 py-0.5 rounded bg-black/80 text-slate-200 text-[10px] font-mono uppercase tracking-wider">
              ${file.relative_path.split('.').pop()}
            </span>
            ${file.subtitle_url ? `
              <span class="px-1.5 py-0.5 rounded bg-emerald-600 text-white text-[10px] font-bold font-mono tracking-wider" title="Subtitles Embedded & Ready">
                CC
              </span>
            ` : ''}
          </div>
          <!-- Size Badge -->
          <span class="absolute bottom-2 right-2 px-1.5 py-0.5 rounded bg-black/80 text-slate-200 text-[11px] font-mono">
            ${file.size_str}
          </span>
        </div>

        <!-- Info Area -->
        <div class="p-4 flex-1 flex flex-col justify-between space-y-3">
          <div>
            <div class="flex items-start justify-between gap-2">
              <h4 class="text-xs font-semibold text-slate-900 dark:text-white line-clamp-2 leading-relaxed" title="${displayTitle}">${displayTitle}</h4>
              ${file.category ? `
                <span class="px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 text-[10px] font-medium font-mono uppercase flex-shrink-0">
                  ${file.category}
                </span>
              ` : ''}
            </div>
            <div class="flex items-center space-x-1.5 text-[11px] text-slate-500 mt-1.5 font-mono">
              <i data-lucide="calendar" class="w-3 h-3"></i>
              <span>${file.modified}</span>
            </div>
          </div>

          <!-- Actions -->
          <div class="flex items-center justify-between pt-2 border-t border-slate-200 dark:border-slate-800">
            <div class="flex items-center space-x-2">
              <!-- Play in Browser -->
              <button onclick="openPlayerModal('${safeRelPath}', '${safeTitle}', '${safeSub}')" class="px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-600 dark:text-emerald-400 text-xs font-medium flex items-center space-x-1 transition">
                <i data-lucide="play" class="w-3.5 h-3.5"></i>
                <span>Watch</span>
              </button>

              <!-- Direct Browser Download Button -->
              <a href="${downloadUrl}" download class="px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-blue-600 dark:text-blue-400 text-xs font-medium flex items-center space-x-1 transition" title="Download directly to your device">
                <i data-lucide="download" class="w-3.5 h-3.5"></i>
                <span>Save</span>
              </a>

              <!-- Move to Collection Folder Button -->
              <button onclick="promptMoveFile('${safeRelPath}', '${safeTitle}', '${safeCat}')" class="px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 hover:text-emerald-600 dark:hover:text-emerald-400 text-xs font-medium flex items-center space-x-1 transition" title="Move to another collection folder">
                <i data-lucide="folder-input" class="w-3.5 h-3.5"></i>
                <span>Move</span>
              </button>
            </div>

            <div class="flex items-center space-x-1">
              <!-- Repair & Optimize Audio / Web Playback -->
              <button onclick="repairLibraryFile(event, '${safeRelPath}', this)" class="p-1 rounded text-slate-400 hover:text-blue-500 transition" title="Repair & optimize audio/video for browser playback">
                <i data-lucide="wrench" class="w-4 h-4"></i>
              </button>

              <!-- Regenerate Video Frame Thumbnail -->
              <button onclick="regenerateThumbnail(event, '${safeRelPath}', this)" class="p-1 rounded text-slate-400 hover:text-emerald-500 transition" title="Extract crisp action frame from video">
                <i data-lucide="camera" class="w-4 h-4"></i>
              </button>

              <!-- Delete Button (triggers custom confirm dialog) -->
              <button onclick="promptDeleteFile('${safeRelPath}')" class="p-1 rounded text-slate-400 hover:text-rose-500 transition" title="Delete File">
                <i data-lucide="trash-2" class="w-4 h-4"></i>
              </button>
            </div>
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
let playerSubtitlesActive = true;

function togglePlayerSubtitles() {
  const video = document.getElementById("player-video");
  const btn = document.getElementById("player-sub-toggle-btn");
  const label = document.getElementById("player-sub-toggle-label");
  if (!video) return;

  playerSubtitlesActive = !playerSubtitlesActive;

  if (video.textTracks) {
    for (let i = 0; i < video.textTracks.length; i++) {
      video.textTracks[i].mode = playerSubtitlesActive ? "showing" : "disabled";
    }
  }

  if (btn && label) {
    if (playerSubtitlesActive) {
      label.textContent = "Subtitles: ON";
      btn.className = "px-2 sm:px-2.5 py-1 rounded border border-emerald-500 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 text-xs font-medium flex items-center space-x-1.5 transition";
    } else {
      label.textContent = "Subtitles: OFF";
      btn.className = "px-2 sm:px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-500 dark:text-slate-400 text-xs font-medium flex items-center space-x-1.5 transition";
    }
    if (window.lucide) lucide.createIcons({ root: btn });
  }

  showToast(playerSubtitlesActive ? "Subtitles enabled" : "Subtitles disabled", "info");
}

function openPlayerModal(encodedPath, encodedTitle, encodedSubUrl = null) {
  const modal = document.getElementById("player-modal");
  const video = document.getElementById("player-video");
  const titleEl = document.getElementById("player-title");
  const dlBtn = document.getElementById("player-download-btn");
  const errDlBtn = document.getElementById("player-error-download-btn");
  const errBanner = document.getElementById("player-error-banner");
  const repairBtn = document.getElementById("player-repair-btn");
  const subBtn = document.getElementById("player-sub-toggle-btn");
  const subLabel = document.getElementById("player-sub-toggle-label");

  if (!modal || !video) return;

  const rawPath = decodeURIComponent(encodedPath);
  const title = encodedTitle ? decodeURIComponent(encodedTitle) : rawPath.split('/').pop();

  currentPlayerPath = encodedPath;
  currentPlayerTitle = title;

  const streamUrl = `/api/files/stream/${encodedPath}`;
  const downloadUrl = `/api/files/download/${encodedPath}`;

  titleEl.textContent = title;
  dlBtn.href = downloadUrl;
  if (errDlBtn) errDlBtn.href = downloadUrl;
  if (errBanner) errBanner.classList.add("hidden");

  // Clean previous tracks & attach subtitles if available
  const existingTracks = video.querySelectorAll("track");
  existingTracks.forEach(t => t.remove());

  if (encodedSubUrl) {
    const subUrl = decodeURIComponent(encodedSubUrl);
    const track = document.createElement("track");
    track.kind = "subtitles";
    track.label = "English";
    track.srclang = "en";
    track.src = subUrl;
    track.default = true;
    video.appendChild(track);

    playerSubtitlesActive = true;
    if (subBtn && subLabel) {
      subBtn.classList.remove("hidden");
      subLabel.textContent = "Subtitles: ON";
      subBtn.className = "px-2 sm:px-2.5 py-1 rounded border border-emerald-500 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 text-xs font-medium flex items-center space-x-1.5 transition";
      if (window.lucide) lucide.createIcons({ root: subBtn });
    }

    setTimeout(() => {
      if (video.textTracks && video.textTracks[0]) {
        video.textTracks[0].mode = playerSubtitlesActive ? "showing" : "disabled";
      }
    }, 150);
  } else {
    if (subBtn) subBtn.classList.add("hidden");
  }

  video.onerror = () => {
    if (errBanner) {
      errBanner.classList.remove("hidden");
      if (window.lucide) lucide.createIcons({ root: errBanner });
    }
  };

  video.onloadedmetadata = () => {
    let audioNotice = document.getElementById("player-audio-only-notice");
    if (video.videoWidth === 0 && video.videoHeight === 0) {
      if (!audioNotice) {
        audioNotice = document.createElement("div");
        audioNotice.id = "player-audio-only-notice";
        audioNotice.className = "absolute inset-0 flex flex-col items-center justify-center bg-slate-950/95 text-center p-6 z-10 select-none";
        audioNotice.innerHTML = `
          <div class="w-16 h-16 rounded-full bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center text-emerald-400 mb-3 animate-pulse">
            <i data-lucide="music" class="w-8 h-8"></i>
          </div>
          <h4 class="text-base font-semibold text-white mb-1">Audio-Only Track Detected</h4>
          <p class="text-xs text-slate-400 max-w-sm mb-3">This media contains an audio stream without video frames (intercepted child audio manifest). Use the Viddor Grabber to download the full master movie stream.</p>
          <span class="text-[11px] font-mono text-emerald-400 bg-emerald-500/10 px-2.5 py-1 rounded-full border border-emerald-500/20">Playing Audio • ${video.duration ? Math.round(video.duration) + 's' : 'AAC Stream'}</span>
        `;
        video.parentElement.appendChild(audioNotice);
        if (window.lucide) lucide.createIcons({ root: audioNotice });
      } else {
        audioNotice.classList.remove("hidden");
      }
    } else {
      if (audioNotice) audioNotice.classList.add("hidden");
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
  const subBtn = document.getElementById("player-sub-toggle-btn");
  const audioNotice = document.getElementById("player-audio-only-notice");

  if (!modal || !video) return;

  if (errBanner) errBanner.classList.add("hidden");
  if (subBtn) subBtn.classList.add("hidden");
  if (audioNotice) audioNotice.classList.add("hidden");
  currentPlayerPath = null;
  currentPlayerTitle = null;

  video.pause();
  video.removeAttribute("src");
  video.load();
  modal.classList.add("hidden");
}

function promptDeleteFile(encodedPath) {
  const relativePath = decodeURIComponent(encodedPath);
  showConfirm({
    title: 'Delete Media File',
    message: `Are you sure you want to permanently delete:\n"${relativePath}"?`,
    okText: 'Delete File',
    okColor: 'rose',
    onConfirm: async () => {
      // Immediate optimistic UI removal for instant feedback
      const prevFiles = [...libraryFiles];
      libraryFiles = libraryFiles.filter(f => f.relative_path !== relativePath);
      renderCategoryPills(libraryFiles);
      filterLibrary();

      // Update badge counts immediately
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

      try {
        const res = await fetch(`/api/files?path=${encodeURIComponent(relativePath)}`, {
          method: 'DELETE'
        });
        if (res.ok) {
          showToast("File deleted successfully", "success");
          if (typeof loadStorage === "function") loadStorage();
          // Background sync to ensure storage and disk consistency
          loadLibrary();
        } else {
          // Revert optimistic removal on server failure
          libraryFiles = prevFiles;
          renderCategoryPills(libraryFiles);
          filterLibrary();
          showToast("Failed to delete file", "error");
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
  const relPath = decodeURIComponent(encodedRelPath);
  
  if (!window.thumbCycles) window.thumbCycles = {};
  window.thumbCycles[relPath] = (window.thumbCycles[relPath] || 0) + 1;
  const cycle = window.thumbCycles[relPath];

  // Immediate visual feedback on the button
  let origHTML = '';
  if (btnEl) {
    btnEl.disabled = true;
    origHTML = btnEl.innerHTML;
    btnEl.innerHTML = `<i data-lucide="loader-2" class="w-4 h-4 animate-spin text-emerald-500"></i>`;
    if (window.lucide) lucide.createIcons({ root: btnEl });
  }

  try {
    showToast(`Extracting action frame (scene #${cycle})...`, "info");
    const res = await fetch(`/api/files/thumbnail/regenerate?path=${encodeURIComponent(relPath)}&cycle=${cycle}`, {
      method: "POST"
    });
    let data;
    try {
      data = await res.json();
    } catch {
      data = { detail: res.statusText || "Server error" };
    }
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

      const imgs = document.querySelectorAll(`img[data-relpath="${encodedRelPath}"]`);
      if (imgs.length > 0) {
        imgs.forEach(img => {
          const base = img.src.split('?')[0];
          img.src = `${base}?v=${bust}`;
        });
      } else {
        // If the card did not have an img element yet, reload library display immediately
        filterLibrary();
      }

      if (btnEl) {
        btnEl.innerHTML = `<i data-lucide="check" class="w-4 h-4 text-emerald-500"></i>`;
        if (window.lucide) lucide.createIcons({ root: btnEl });
        setTimeout(() => {
          btnEl.disabled = false;
          btnEl.innerHTML = origHTML || `<i data-lucide="camera" class="w-4 h-4"></i>`;
          if (window.lucide) lucide.createIcons({ root: btnEl });
        }, 1200);
      }

      await loadLibrary(false, true);
    } else {
      showToast(data.detail || "Could not generate thumbnail from video", "error");
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.innerHTML = origHTML || `<i data-lucide="camera" class="w-4 h-4"></i>`;
        if (window.lucide) lucide.createIcons({ root: btnEl });
      }
    }
  } catch (err) {
    showToast("Thumbnail generation failed: " + (err.message || err), "error");
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origHTML || `<i data-lucide="camera" class="w-4 h-4"></i>`;
      if (window.lucide) lucide.createIcons({ root: btnEl });
    }
  }
}

async function repairLibraryFile(event, encodedPath, btnEl) {
  if (event) {
    event.stopPropagation();
    event.preventDefault();
  }
  const relPath = decodeURIComponent(encodedPath);

  let origHTML = '';
  if (btnEl) {
    btnEl.disabled = true;
    origHTML = btnEl.innerHTML;
    btnEl.innerHTML = `<i data-lucide="loader-2" class="w-4 h-4 animate-spin text-blue-500"></i>`;
    if (window.lucide) lucide.createIcons({ root: btnEl });
  }

  showToast("Repairing & optimizing audio/video...", "info");
  try {
    const res = await fetch(`/api/files/repair?path=${encodeURIComponent(relPath)}`, {
      method: "POST"
    });
    let data;
    try {
      data = await res.json();
    } catch {
      data = { message: res.statusText || "Server error" };
    }
    if (res.ok && data.success) {
      showToast(`Optimized: ${data.message}`, "success");
      if (btnEl) {
        btnEl.innerHTML = `<i data-lucide="check" class="w-4 h-4 text-blue-500"></i>`;
        if (window.lucide) lucide.createIcons({ root: btnEl });
        setTimeout(() => {
          btnEl.disabled = false;
          btnEl.innerHTML = origHTML || `<i data-lucide="wrench" class="w-4 h-4"></i>`;
          if (window.lucide) lucide.createIcons({ root: btnEl });
        }, 1200);
      }
      await loadLibrary(false, true);
    } else {
      showToast(data.message || data.detail || "File is already optimal for playback", "info");
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.innerHTML = origHTML || `<i data-lucide="wrench" class="w-4 h-4"></i>`;
        if (window.lucide) lucide.createIcons({ root: btnEl });
      }
    }
  } catch (err) {
    showToast("Optimization failed: " + (err.message || err), "error");
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origHTML || `<i data-lucide="wrench" class="w-4 h-4"></i>`;
      if (window.lucide) lucide.createIcons({ root: btnEl });
    }
  }
}

// Move file to another collection folder modal & action
let currentMoveFilePath = null;
let currentMoveFileName = null;

function promptMoveFile(encodedPath, encodedTitle, encodedCategory) {
  const filePath = decodeURIComponent(encodedPath);
  const safeTitle = encodedTitle ? decodeURIComponent(encodedTitle) : filePath.split('/').pop();
  const currentCategory = encodedCategory ? decodeURIComponent(encodedCategory) : "";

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
      html += `<option value="${c.name}" ${isCurrent ? 'disabled' : ''}>${c.name} ${isCurrent ? '(Current Folder)' : ''}</option>`;
    });
  }
  selectEl.innerHTML = html;

  modal.classList.remove("hidden");
  if (window.lucide) lucide.createIcons({ root: modal });
}

function closeMoveModal() {
  currentMoveFilePath = null;
  currentMoveFileName = null;
  const modal = document.getElementById("file-move-modal");
  if (modal) modal.classList.add("hidden");
}

async function executeMoveFileConfirmed() {
  if (!currentMoveFilePath) return;

  const selectEl = document.getElementById("move-folder-select");
  const targetCategory = selectEl ? selectEl.value : "";
  const btn = document.getElementById("move-modal-submit-btn");
  const origHtml = btn ? btn.innerHTML : "";

  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" class="w-3.5 h-3.5 animate-spin"></i><span>Moving...</span>`;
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
    const data = await res.json();
    if (res.ok && data.success) {
      const destName = targetCategory || "Downloads Root";
      showToast(`Moved "${currentMoveFileName}" to ${destName}`, "success");
      closeMoveModal();
      await loadLibrary();
      if (typeof loadCategoriesList === "function") await loadCategoriesList();
    } else {
      showToast(data.detail || "Failed to move file", "error");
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

// Close player modal on click outside or escape key
document.addEventListener("DOMContentLoaded", () => {
  const modal = document.getElementById("player-modal");
  if (modal) {
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closePlayerModal();
    });
  }
  const moveModal = document.getElementById("file-move-modal");
  if (moveModal) {
    moveModal.addEventListener("click", (e) => {
      if (e.target === moveModal) closeMoveModal();
    });
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closePlayerModal();
      closeMoveModal();
    }
  });
});
