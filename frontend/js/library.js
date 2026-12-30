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

// ================= CONTINUE WATCHING, BULK ACTIONS, RENAME, AUTO-PLAY & ONLINE SUBS =================
const PLAYBACK_POS_KEY = "viddor_playback_positions";
let lastFilteredLibraryFiles = [];
let bulkSelectMode = false;
let selectedLibraryPaths = new Set();
let _lastPosSaveAt = 0;

function _loadPlaybackPositions() {
  try {
    const raw = JSON.parse(localStorage.getItem(PLAYBACK_POS_KEY) || "{}");
    return (raw && typeof raw === "object") ? raw : {};
  } catch (_) {
    return {};
  }
}

function _savePlaybackPosition(relPath, currentTime, duration) {
  if (!relPath || !isFinite(currentTime) || !isFinite(duration) || duration < 30) return;
  try {
    const map = _loadPlaybackPositions();
    if (currentTime < 5 || (currentTime / duration) > 0.96) {
      delete map[relPath];
    } else {
      map[relPath] = { t: Math.round(currentTime), d: Math.round(duration), u: Date.now() };
      const keys = Object.keys(map);
      if (keys.length > 200) {
        keys.sort((a, b) => (map[a].u || 0) - (map[b].u || 0));
        for (let i = 0; i < keys.length - 200; i++) delete map[keys[i]];
      }
    }
    localStorage.setItem(PLAYBACK_POS_KEY, JSON.stringify(map));
  } catch (_) {}
}

function _getSavedPosition(relPath) {
  const entry = _loadPlaybackPositions()[relPath];
  if (!entry || !entry.t || !entry.d) return null;
  if (entry.t < 10 || entry.t > entry.d - 15) return null;
  return entry;
}

function toggleBulkSelectMode() {
  bulkSelectMode = !bulkSelectMode;
  if (!bulkSelectMode) selectedLibraryPaths.clear();
  const btn = document.getElementById("library-bulk-toggle-btn");
  if (btn) {
    btn.classList.toggle("bg-emerald-600", bulkSelectMode);
    btn.classList.toggle("text-white", bulkSelectMode);
    btn.classList.toggle("border-emerald-600", bulkSelectMode);
  }
  _updateBulkActionBar();
  renderLibrary(lastFilteredLibraryFiles);
}

function toggleBulkSelectItem(encodedPath, checked) {
  const rel = _decodeSafe(encodedPath);
  if (checked) selectedLibraryPaths.add(rel);
  else selectedLibraryPaths.delete(rel);
  _updateBulkActionBar();
}

function bulkSelectAllVisible() {
  const allSelected = lastFilteredLibraryFiles.length > 0 && lastFilteredLibraryFiles.every(f => selectedLibraryPaths.has(f.relative_path));
  if (allSelected) {
    lastFilteredLibraryFiles.forEach(f => selectedLibraryPaths.delete(f.relative_path));
  } else {
    lastFilteredLibraryFiles.forEach(f => selectedLibraryPaths.add(f.relative_path));
  }
  _updateBulkActionBar();
  renderLibrary(lastFilteredLibraryFiles);
}

function _updateBulkActionBar() {
  const bar = document.getElementById("library-bulk-bar");
  const countEl = document.getElementById("library-bulk-count");
  if (!bar) return;
  bar.classList.toggle("hidden", !bulkSelectMode);
  if (countEl) countEl.textContent = `${selectedLibraryPaths.size} selected`;
}

async function bulkDeleteSelected() {
  const paths = Array.from(selectedLibraryPaths);
  if (!paths.length) return;
  const names = paths.slice(0, 4).map(p => "• " + (p.split("/").pop() || p));
  if (paths.length > 4) names.push(`• ...and ${paths.length - 4} more`);
  showConfirm({
    title: `Delete ${paths.length} Selected File${paths.length === 1 ? '' : 's'}`,
    message: `Permanently delete these files and their companions?\n\n${names.join("\n")}`,
    okText: `Delete ${paths.length}`,
    okColor: "rose",
    onConfirm: async () => {
      let okCount = 0;
      for (const p of paths) {
        const res = await fetch(`/api/files?path=${encodeURIComponent(p)}`, { method: "DELETE" }).catch(() => null);
        if (res && res.ok) okCount++;
      }
      selectedLibraryPaths.clear();
      _updateBulkActionBar();
      showToast(`Deleted ${okCount} of ${paths.length} file(s)`, okCount > 0 ? "success" : "error");
      await loadLibrary(false, true);
      if (typeof loadStorage === "function") loadStorage();
    }
  });
}

async function bulkMoveSelected() {
  const paths = Array.from(selectedLibraryPaths);
  if (!paths.length) return;
  const countEl = document.getElementById("bulk-move-count");
  const selectEl = document.getElementById("bulk-move-select");
  const newInput = document.getElementById("bulk-move-new-folder");
  if (countEl) countEl.textContent = String(paths.length);
  if (newInput) newInput.value = "";
  if (selectEl) {
    const folders = Array.from(new Set(libraryFiles.map(f => f.category).filter(Boolean))).sort();
    try {
      const catRes = await fetch("/api/categories", { cache: "no-store" });
      if (catRes.ok) {
        const catData = await _readJsonSafe(catRes, {});
        (catData.categories || []).forEach(c => { if (c && !folders.includes(c)) folders.push(c); });
        folders.sort();
      }
    } catch (_) {}
    selectEl.innerHTML = `<option value="">General / Downloads Root</option>` +
      folders.map(f => `<option value="${escapeHtml(f)}">${escapeHtml(f)}</option>`).join("");
  }
  if (typeof openDialog === "function") openDialog("bulk-move-modal");
}

function closeBulkMoveModal() {
  if (typeof closeDialog === "function") closeDialog("bulk-move-modal");
}

async function submitBulkMoveFiles(e) {
  if (e && e.preventDefault) e.preventDefault();
  const paths = Array.from(selectedLibraryPaths);
  if (!paths.length) {
    closeBulkMoveModal();
    return;
  }
  const newFolder = (document.getElementById("bulk-move-new-folder")?.value || "").trim();
  const selectedFolder = (document.getElementById("bulk-move-select")?.value || "").trim();
  const targetCat = newFolder || selectedFolder || null;
  let okCount = 0;
  for (const p of paths) {
    const res = await fetch("/api/files/move", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ relative_path: p, target_category: targetCat })
    }).catch(() => null);
    if (res && res.ok) okCount++;
  }
  selectedLibraryPaths.clear();
  _updateBulkActionBar();
  closeBulkMoveModal();
  showToast(`Moved ${okCount} of ${paths.length} file(s)${targetCat ? ` to "${targetCat}"` : ""}`, okCount > 0 ? "success" : "error");
  await loadLibrary(false, true);
  if (typeof loadCategoriesList === "function") loadCategoriesList();
}

let _renameTargetPath = null;
function promptRenameFile(encodedPath, encodedName) {
  _renameTargetPath = _decodeSafe(encodedPath);
  const input = document.getElementById("rename-file-input");
  const curEl = document.getElementById("rename-file-current");
  const name = _decodeSafe(encodedName);
  if (curEl) curEl.textContent = name;
  if (input) input.value = name;
  if (typeof openDialog === "function") openDialog("rename-file-modal");
  if (input) {
    setTimeout(() => {
      input.focus();
      const dot = name.lastIndexOf(".");
      if (dot > 0) input.setSelectionRange(0, dot);
      else input.select();
    }, 40);
  }
}

function closeRenameFileModal() {
  _renameTargetPath = null;
  if (typeof closeDialog === "function") closeDialog("rename-file-modal");
}

async function submitRenameFile(e) {
  if (e && e.preventDefault) e.preventDefault();
  if (!_renameTargetPath) return;
  const input = document.getElementById("rename-file-input");
  const newName = (input ? input.value : "").trim();
  if (!newName) {
    showToast("Please enter a filename", "error");
    return;
  }
  try {
    const res = await fetch("/api/files/rename", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ relative_path: _renameTargetPath, new_name: newName })
    });
    const data = await _readJsonSafe(res, {});
    if (res.ok && data.success) {
      // Preserve Continue Watching position under the new path
      const posMap = _loadPlaybackPositions();
      if (posMap[_renameTargetPath] && data.relative_path) {
        posMap[data.relative_path] = posMap[_renameTargetPath];
        delete posMap[_renameTargetPath];
        try { localStorage.setItem(PLAYBACK_POS_KEY, JSON.stringify(posMap)); } catch (_) {}
      }
      closeRenameFileModal();
      const compNote = data.renamed_companions ? ` (+${data.renamed_companions} companion)` : "";
      showToast(`Renamed to "${data.name}"${compNote}`, "success");
      await loadLibrary(false, true);
    } else {
      showToast(_readApiErr(data, "Rename failed"), "error");
    }
  } catch (err) {
    showToast("Rename error: " + (err.message || err), "error");
  }
}

async function searchOnlineSubtitlesForPlayer(e) {
  if (e && e.preventDefault) e.preventDefault();
  const qEl = document.getElementById("player-sub-search-input");
  const listEl = document.getElementById("player-sub-search-results");
  if (!listEl || !currentPlayerPath) return;
  const q = (qEl ? qEl.value : "").trim();
  if (!q) {
    listEl.innerHTML = `<p class="text-[11px] text-amber-400 text-center py-3">Please enter a movie or show title first.</p>`;
    if (qEl) qEl.focus();
    return;
  }
  const decodedPath = _decodeSafe(currentPlayerPath);
  listEl.innerHTML = `<p class="text-[11px] text-slate-400 text-center py-4">Searching online subtitles...</p>`;
  try {
    const res = await fetch(`/api/files/subtitle/search?path=${encodeURIComponent(decodedPath)}&q=${encodeURIComponent(q)}`);
    const data = await _readJsonSafe(res, {});
    if (!res.ok) {
      listEl.innerHTML = `<p class="text-[11px] text-rose-400 text-center py-4">${escapeHtml(_readApiErr(data, "Search failed"))}</p>`;
      return;
    }
    const items = Array.isArray(data.results) ? data.results : [];
    if (!items.length) {
      listEl.innerHTML = `<p class="text-[11px] text-slate-400 text-center py-4">No subtitles found for "${escapeHtml(data.query || q)}". Try a shorter title.</p>`;
      return;
    }
    const header = data.matched_title ? `<p class="text-[10px] text-slate-400 px-1 pb-1">Matched: <span class="text-emerald-400 font-medium">${escapeHtml(data.matched_title)}</span></p>` : "";
    listEl.innerHTML = header + items.map((it, idx) => `
      <button type="button" data-sub-idx="${idx}" class="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 border border-slate-700/70 text-left transition">
        <div class="min-w-0">
          <div class="text-xs text-white font-medium truncate">${escapeHtml(it.label)}${it.hearing_impaired ? ' <span class="text-[9px] px-1 rounded bg-slate-700 text-slate-300">SDH</span>' : ''}</div>
          <div class="text-[10px] text-slate-400 font-mono uppercase">${escapeHtml(it.lang)} &bull; ${escapeHtml(it.format)}</div>
        </div>
        <span class="text-[10px] font-semibold text-emerald-400 flex-shrink-0">Use</span>
      </button>
    `).join("");
    listEl.querySelectorAll("button[data-sub-idx]").forEach(btn => {
      const it = items[Number(btn.dataset.subIdx)];
      btn.onclick = () => downloadOnlineSubtitleForPlayer(it, btn);
    });
  } catch (err) {
    listEl.innerHTML = `<p class="text-[11px] text-rose-400 text-center py-4">Search error: ${escapeHtml(err.message || String(err))}</p>`;
  }
}

async function downloadOnlineSubtitleForPlayer(item, btnEl) {
  if (!currentPlayerPath || !item || !item.url) return;
  const orig = btnEl ? btnEl.innerHTML : "";
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = `<span class="text-[11px] text-emerald-400">Downloading subtitle...</span>`;
  }
  try {
    const decodedPath = _decodeSafe(currentPlayerPath);
    const res = await fetch("/api/files/subtitle/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: decodedPath, url: item.url, label: item.label, lang: item.lang })
    });
    const data = await _readJsonSafe(res, {});
    if (res.ok && data.success) {
      currentPlayerSubTracks = Array.isArray(data.tracks) ? data.tracks : [];
      const video = document.getElementById("player-video");
      if (video && data.track) {
        currentPlayerSubFilename = data.track.filename;
        lastSelectedSubFilename = data.track.filename;
        playerSubtitlesActive = true;
        attachSubtitleTrackToPlayer(video, data.track.url, data.track);
      }
      renderPlayerSubTracksList();
      _updatePlayerSubButtonUI(true);
      showPlayerSubView("main");
      showToast(`Added subtitle: ${item.label}`, "success");
      loadLibrary(false, true);
    } else {
      showToast(_readApiErr(data, "Could not download subtitle"), "error");
      if (btnEl) { btnEl.disabled = false; btnEl.innerHTML = orig; }
    }
  } catch (err) {
    showToast("Subtitle download error: " + (err.message || err), "error");
    if (btnEl) { btnEl.disabled = false; btnEl.innerHTML = orig; }
  }
}

function _playNextVideoInLibrary() {
  if (!currentPlayerPath) return;
  const curRel = _decodeSafe(currentPlayerPath);
  const autoEnabled = window.viddorAppSettings ? Boolean(window.viddorAppSettings.autoplay_next) : true;
  if (!autoEnabled) return;
  const list = lastFilteredLibraryFiles.length ? lastFilteredLibraryFiles : libraryFiles;
  const videos = list.filter(f => f.is_video || f.is_audio);
  const idx = videos.findIndex(f => f.relative_path === curRel);
  if (idx === -1 || idx + 1 >= videos.length) return;
  const next = videos[idx + 1];
  if (!next) return;
  showToast(`Playing next: ${next.name}`, "info");
  const encPath = encodeURIComponent(next.relative_path).replace(/'/g, "%27");
  const encTitle = encodeURIComponent(next.name).replace(/'/g, "%27");
  const encSub = next.subtitle_url ? encodeURIComponent(next.subtitle_url).replace(/'/g, "%27") : null;
  openPlayerModal(encPath, encTitle, encSub);
}

function renderLibrary(files) {
  lastFilteredLibraryFiles = Array.isArray(files) ? files : [];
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
    const savedPos = _getSavedPosition(file.relative_path);
    const savedPct = savedPos ? Math.min(98, Math.max(2, Math.round((savedPos.t / savedPos.d) * 100))) : 0;
    const isChecked = selectedLibraryPaths.has(file.relative_path);

    return `
      <div class="v-card v-card-hover overflow-hidden flex flex-col justify-between ${isDeferred ? 'library-card-deferred' : ''} ${isChecked ? 'ring-2 ring-emerald-500' : ''}">
        <!-- Thumbnail / Preview Area -->
        <div class="relative aspect-video bg-slate-900 flex items-center justify-center overflow-hidden group cursor-pointer" onclick="${bulkSelectMode ? `const cb=this.querySelector('input[type=checkbox]');if(cb){cb.checked=!cb.checked;toggleBulkSelectItem('${safeRelPath}',cb.checked);}` : `openPlayerModal('${safeRelPath}', '${safeTitle}', '${safeSub}')`}">
          ${bulkSelectMode ? `
            <input type="checkbox" ${isChecked ? 'checked' : ''} onclick="event.stopPropagation(); toggleBulkSelectItem('${safeRelPath}', this.checked)" aria-label="Select ${displayTitle}" class="absolute top-2 right-2 z-20 w-4 h-4 accent-emerald-600 cursor-pointer rounded">
          ` : ''}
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
          ${savedPct > 0 ? `
            <div class="absolute inset-x-0 bottom-0 h-1 bg-black/60" title="Resume at ${formatPlayerClock(savedPos.t)}">
              <div class="h-1 bg-emerald-500" style="width:${savedPct}%"></div>
            </div>
          ` : ''}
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
          <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-200 dark:border-slate-800">
            <div class="flex flex-wrap items-center gap-1.5">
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
              <button type="button" onclick="promptRenameFile('${safeRelPath}', '${safeTitle}')" aria-label="Rename file" title="Rename file & companion subtitles/thumbnail" class="min-w-[30px] min-h-[30px] flex items-center justify-center rounded text-slate-400 hover:text-sky-500 transition">
                <i data-lucide="pencil" aria-hidden="true" class="w-3.5 h-3.5"></i>
              </button>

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
let currentPlayerSubTracks = [];
let currentPlayerSubFilename = null;
let lastSelectedSubFilename = null;
let playerSubtitlesActive = true;
let playerSubOffsetSec = 0;
let playerSubSpeedFactor = 1.0;
let playerSubBaseCues = []; // [{ start, end }] captured once when the track loads

const PLAYER_SPEED_STEPS = [1, 1.25, 1.5, 2, 0.75];
const SUBTITLE_STYLE_STORAGE_KEY = "viddor_subtitle_style";

const DEFAULT_SUBTITLE_STYLE = {
  fontSize: 100,
  fontFamily: "sans",
  fontBold: false,
  textColor: "#ffffff",
  textOpacity: 100,
  bgColor: "#000000",
  bgOpacity: 65,
  edgeStyle: "shadow",
  bottomOffset: 10,
};

const SUBTITLE_PRESETS = {
  default: { ...DEFAULT_SUBTITLE_STYLE },
  cinema: {
    fontSize: 110,
    fontFamily: "sans",
    fontBold: true,
    textColor: "#fde047",
    textOpacity: 100,
    bgColor: "#000000",
    bgOpacity: 0,
    edgeStyle: "outline",
    bottomOffset: 10,
  },
  contrast: {
    fontSize: 115,
    fontFamily: "sans",
    fontBold: true,
    textColor: "#ffffff",
    textOpacity: 100,
    bgColor: "#000000",
    bgOpacity: 90,
    edgeStyle: "none",
    bottomOffset: 12,
  },
  outline: {
    fontSize: 105,
    fontFamily: "rounded",
    fontBold: false,
    textColor: "#ffffff",
    textOpacity: 100,
    bgColor: "#000000",
    bgOpacity: 0,
    edgeStyle: "outline",
    bottomOffset: 10,
  },
};

function _loadSubtitleStyle() {
  try {
    const raw = localStorage.getItem(SUBTITLE_STYLE_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_SUBTITLE_STYLE };
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") return { ...DEFAULT_SUBTITLE_STYLE };
    return { ...DEFAULT_SUBTITLE_STYLE, ...parsed };
  } catch (_) {
    return { ...DEFAULT_SUBTITLE_STYLE };
  }
}

let playerSubtitleStyle = _loadSubtitleStyle();

function _hexToRgba(hex, opacityPct) {
  const clean = String(hex || "#000000").replace("#", "").trim();
  const full = clean.length === 3
    ? clean.split("").map(c => c + c).join("")
    : (clean.length === 6 ? clean : "000000");
  const r = parseInt(full.slice(0, 2), 16) || 0;
  const g = parseInt(full.slice(2, 4), 16) || 0;
  const b = parseInt(full.slice(4, 6), 16) || 0;
  const a = Math.max(0, Math.min(1, Number(opacityPct) / 100));
  return `rgba(${r}, ${g}, ${b}, ${a.toFixed(2)})`;
}

function _getSubtitleFontCss(family) {
  if (family === "serif") return "Georgia, Cambria, 'Times New Roman', serif";
  if (family === "mono") return "'JetBrains Mono', 'Fira Code', Consolas, Monaco, monospace";
  if (family === "rounded") return "'Nunito', 'SF Pro Rounded', ui-rounded, 'Segoe UI', system-ui, sans-serif";
  return "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
}

function _getSubtitleEdgeShadow(edgeStyle) {
  if (edgeStyle === "outline") {
    return "-1px -1px 0 #000, 1px -1px 0 #000, -1px 1px 0 #000, 1px 1px 0 #000, 0 2px 4px rgba(0,0,0,0.9)";
  }
  if (edgeStyle === "raised") {
    return "0 2px 0 rgba(0,0,0,0.95), 0 4px 8px rgba(0,0,0,0.75)";
  }
  if (edgeStyle === "none") {
    return "none";
  }
  return "0 2px 6px rgba(0,0,0,0.92), 0 1px 2px rgba(0,0,0,0.95)";
}

function _syncRangeSliderUI(el, val, labelId, suffix) {
  if (el) {
    el.value = String(val);
    el.style.setProperty("--attr-min", el.min || "0");
    el.style.setProperty("--attr-max", el.max || "100");
    el.style.setProperty("--control-value", String(val));
    el.setAttribute("aria-valuetext", `${val}${suffix}`);
  }
  const lbl = document.getElementById(labelId);
  if (lbl) lbl.textContent = `${val}${suffix}`;
}

function applySubtitleStyle(save = true) {
  const s = playerSubtitleStyle;
  if (save) {
    try {
      localStorage.setItem(SUBTITLE_STYLE_STORAGE_KEY, JSON.stringify(s));
    } catch (_) {}
  }

  const fgRgba = _hexToRgba(s.textColor, s.textOpacity);
  const bgRgba = _hexToRgba(s.bgColor, s.bgOpacity);
  const fontCss = _getSubtitleFontCss(s.fontFamily);
  const shadowCss = _getSubtitleEdgeShadow(s.edgeStyle);
  const weight = s.fontBold ? "700" : "500";
  const scaleFactor = Math.max(0.6, Math.min(2.0, Number(s.fontSize || 100) / 100));

  // 1. Live custom subtitle overlay on the video stage
  const overlay = document.getElementById("player-sub-overlay");
  const overlayText = document.getElementById("player-sub-overlay-text");
  if (overlay) {
    overlay.style.bottom = `${Math.max(4, Math.min(35, Number(s.bottomOffset || 10)))}%`;
  }
  if (overlayText) {
    overlayText.style.color = fgRgba;
    overlayText.style.backgroundColor = bgRgba;
    overlayText.style.fontFamily = fontCss;
    overlayText.style.fontWeight = weight;
    overlayText.style.textShadow = shadowCss;
    overlayText.style.fontSize = `clamp(12px, ${(1.12 * scaleFactor).toFixed(3)}rem, ${(2.8 * scaleFactor).toFixed(3)}rem)`;
  }

  // 2. Customize view live preview box
  const previewText = document.getElementById("player-sub-preview-text");
  if (previewText) {
    previewText.style.color = fgRgba;
    previewText.style.backgroundColor = bgRgba;
    previewText.style.fontFamily = fontCss;
    previewText.style.fontWeight = weight;
    previewText.style.textShadow = shadowCss;
    previewText.style.fontSize = `${Math.max(10, Math.min(22, Math.round(13 * scaleFactor)))}px`;
  }

  // 3. Native ::cue fallback for OS/iOS <video> fullscreen (concrete values, no CSS vars inside ::cue)
  let cueStyleEl = document.getElementById("viddor-cue-style");
  if (!cueStyleEl) {
    cueStyleEl = document.createElement("style");
    cueStyleEl.id = "viddor-cue-style";
    document.head.appendChild(cueStyleEl);
  }
  cueStyleEl.textContent = `#player-video::cue { color: ${fgRgba}; background-color: ${bgRgba}; font-family: ${fontCss}; font-weight: ${weight}; text-shadow: ${shadowCss}; font-size: ${Math.round(scaleFactor * 100)}%; }`;

  // 4. Sync control readouts & active states
  _syncRangeSliderUI(document.getElementById("sub-style-size"), s.fontSize, "sub-style-size-val", "%");
  _syncRangeSliderUI(document.getElementById("sub-style-text-opacity"), s.textOpacity, "sub-style-text-opacity-val", "%");
  _syncRangeSliderUI(document.getElementById("sub-style-bg-opacity"), s.bgOpacity, "sub-style-bg-opacity-val", "%");
  _syncRangeSliderUI(document.getElementById("sub-style-bottom"), s.bottomOffset, "sub-style-bottom-val", "%");

  const fontSel = document.getElementById("sub-style-font");
  if (fontSel) fontSel.value = s.fontFamily;
  const boldBtn = document.getElementById("sub-style-bold");
  if (boldBtn) {
    boldBtn.setAttribute("aria-pressed", s.fontBold ? "true" : "false");
    boldBtn.classList.toggle("border-emerald-500", s.fontBold);
    boldBtn.classList.toggle("bg-emerald-500/20", s.fontBold);
    boldBtn.classList.toggle("text-emerald-300", s.fontBold);
  }
  const textPicker = document.getElementById("sub-style-text-color");
  if (textPicker) textPicker.value = s.textColor;
  const bgPicker = document.getElementById("sub-style-bg-color");
  if (bgPicker) bgPicker.value = s.bgColor;

  document.querySelectorAll("[data-sub-text-color]").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.subTextColor.toLowerCase() === String(s.textColor).toLowerCase());
  });
  document.querySelectorAll("[data-sub-bg-color]").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.subBgColor.toLowerCase() === String(s.bgColor).toLowerCase());
  });
  document.querySelectorAll("[data-sub-edge]").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.subEdge === s.edgeStyle);
  });
  document.querySelectorAll("[data-sub-preset]").forEach(btn => {
    const p = SUBTITLE_PRESETS[btn.dataset.subPreset];
    const match = p && Object.keys(DEFAULT_SUBTITLE_STYLE).every(k => String(p[k]).toLowerCase() === String(s[k]).toLowerCase());
    btn.classList.toggle("active", Boolean(match));
  });
}

function updateSubtitleStyleProp(prop, value) {
  playerSubtitleStyle = { ...playerSubtitleStyle, [prop]: value };
  applySubtitleStyle(true);
}

function toggleSubtitleStyleBold() {
  updateSubtitleStyleProp("fontBold", !playerSubtitleStyle.fontBold);
}

function applySubtitlePreset(name) {
  const preset = SUBTITLE_PRESETS[name];
  if (!preset) return;
  playerSubtitleStyle = { ...preset };
  applySubtitleStyle(true);
}

function resetSubtitleStyle() {
  playerSubtitleStyle = { ...DEFAULT_SUBTITLE_STYLE };
  applySubtitleStyle(true);
  showToast("Subtitle appearance reset to default", "info");
}

function _sanitizeCueTextToHtml(rawText) {
  if (!rawText) return "";
  const esc = typeof escapeHtml === "function"
    ? escapeHtml(String(rawText))
    : String(rawText).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  return esc
    .replace(/&lt;(\/?)(i|b|u)&gt;/gi, "<$1$2>")
    .replace(/&lt;br\s*\/?&gt;/gi, "<br>")
    .replace(/\r?\n/g, "<br>");
}

function _isNativeVideoFullscreen(video) {
  return Boolean(video && (document.fullscreenElement === video || document.webkitFullscreenElement === video));
}

function _renderActiveSubtitleCues() {
  const video = document.getElementById("player-video");
  const overlay = document.getElementById("player-sub-overlay");
  const overlayText = document.getElementById("player-sub-overlay-text");
  if (!video || !overlay || !overlayText) return;

  const track = video.textTracks && video.textTracks[0];
  if (!track || !playerSubtitlesActive) {
    overlay.classList.add("hidden");
    overlayText.innerHTML = "";
    if (track) track.mode = "disabled";
    return;
  }

  // Native <video> fullscreen cannot paint HTML overlays on top of the video surface
  if (_isNativeVideoFullscreen(video)) {
    track.mode = "showing";
    overlay.classList.add("hidden");
    overlayText.innerHTML = "";
    return;
  }

  track.mode = "hidden";
  const active = track.activeCues;
  if (!active || active.length === 0) {
    overlay.classList.add("hidden");
    overlayText.innerHTML = "";
    return;
  }

  const parts = [];
  for (let i = 0; i < active.length; i++) {
    const cue = active[i];
    if (cue && typeof cue.text === "string" && cue.text.trim()) {
      parts.push(_sanitizeCueTextToHtml(cue.text.trim()));
    }
  }
  if (!parts.length) {
    overlay.classList.add("hidden");
    overlayText.innerHTML = "";
    return;
  }

  overlayText.innerHTML = parts.join("<br>");
  overlay.classList.remove("hidden");
}

function _positionSubtitlePopoverFallback() {
  if (typeof CSS !== "undefined" && CSS.supports && CSS.supports("position-area: block-end")) return;
  const trigger = document.getElementById("player-sub-menu-trigger");
  const pop = document.getElementById("player-sub-popover");
  if (!trigger || !pop) return;
  const rect = trigger.getBoundingClientRect();
  const popWidth = Math.min(312, window.innerWidth - 24);
  const left = Math.max(12, Math.min(window.innerWidth - popWidth - 12, rect.right - popWidth));
  const top = Math.min(window.innerHeight - 160, Math.max(12, rect.bottom + 6));
  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;
}

function showPlayerSubView(viewName) {
  const mainEl = document.getElementById("player-sub-view-main");
  const customEl = document.getElementById("player-sub-view-customize");
  const uploadEl = document.getElementById("player-sub-view-upload");
  const searchEl = document.getElementById("player-sub-view-search");
  const statusEl = document.getElementById("player-sub-upload-status");
  if (mainEl) mainEl.classList.toggle("hidden", viewName !== "main");
  if (customEl) customEl.classList.toggle("hidden", viewName !== "customize");
  if (uploadEl) uploadEl.classList.toggle("hidden", viewName !== "upload");
  if (searchEl) searchEl.classList.toggle("hidden", viewName !== "search");
  if (statusEl && viewName !== "upload") statusEl.classList.add("hidden");
  if (viewName === "customize") applySubtitleStyle(false);
  if (viewName === "search") {
    const qInp = document.getElementById("player-sub-search-input");
    if (qInp && !qInp.value.trim() && currentPlayerTitle) {
      const cleaned = currentPlayerTitle
        .replace(/\.[^.]+$/, "")
        .replace(/\s*[-–]\s*(?:Cineby|VidFast|VidNest|VidCore).*$/i, "")
        .replace(/[._]+/g, " ")
        .trim();
      qInp.value = cleaned;
    }
    if (qInp) setTimeout(() => qInp.focus(), 40);
  }
  const pop = document.getElementById("player-sub-popover");
  if (pop && window.lucide) lucide.createIcons({ root: pop });
}

function closePlayerSubPopover() {
  const pop = document.getElementById("player-sub-popover");
  if (!pop) return;
  if (typeof pop.hidePopover === "function") {
    try {
      if (pop.matches(":popover-open")) pop.hidePopover();
    } catch (_) {}
  } else {
    pop.removeAttribute("open");
  }
}

function _updatePlayerSubButtonUI(active = playerSubtitlesActive) {
  const btn = document.getElementById("player-sub-menu-trigger");
  const stateEl = document.getElementById("player-sub-toggle-state");
  const syncRow = document.getElementById("player-sub-menu-sync-row");
  const hasTracks = currentPlayerSubTracks.length > 0 || Boolean(currentPlayerSubUrl);

  if (syncRow) syncRow.classList.toggle("hidden", !hasTracks);
  if (!btn || !stateEl) return;

  if (!hasTracks) {
    stateEl.textContent = "Add";
    btn.className = "px-2 sm:px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 text-xs font-medium flex items-center space-x-1 transition whitespace-nowrap flex-shrink-0";
    return;
  }

  if (active) {
    const activeTrack = currentPlayerSubTracks.find(t => t.filename === currentPlayerSubFilename);
    const label = activeTrack ? activeTrack.label : "ON";
    stateEl.textContent = label.length > 10 ? `${label.slice(0, 9)}…` : label;
    btn.className = "px-2 sm:px-2.5 py-1 rounded border border-emerald-500 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 text-xs font-medium flex items-center space-x-1 transition whitespace-nowrap flex-shrink-0";
  } else {
    stateEl.textContent = "OFF";
    btn.className = "px-2 sm:px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-500 dark:text-slate-400 text-xs font-medium flex items-center space-x-1 transition whitespace-nowrap flex-shrink-0";
  }
}

function renderPlayerSubTracksList() {
  const listEl = document.getElementById("player-sub-tracks-list");
  if (!listEl) return;
  const esc = typeof escapeHtml === "function" ? escapeHtml : (s => String(s || ""));
  const offChecked = !playerSubtitlesActive || !currentPlayerSubUrl;

  let html = `
    <div class="player-sub-track-row">
      <button type="button" role="radio" aria-checked="${offChecked ? "true" : "false"}" onclick="selectPlayerSubtitleTrack(null)" class="player-sub-radio-btn">
        <span class="player-sub-radio-dot" aria-hidden="true"></span>
        <span class="truncate">Off</span>
      </button>
    </div>
  `;

  if (currentPlayerSubTracks.length === 0) {
    html += `<p class="px-3 py-2 text-[11px] text-slate-400">No subtitles attached yet. Click <strong>Upload Subtitles</strong> above to add a .srt, .vtt, or .ass file.</p>`;
  } else {
    currentPlayerSubTracks.forEach(track => {
      const checked = playerSubtitlesActive && currentPlayerSubFilename === track.filename;
      const safeFile = encodeURIComponent(track.filename).replace(/'/g, "%27");
      html += `
        <div class="player-sub-track-row">
          <button type="button" role="radio" aria-checked="${checked ? "true" : "false"}" onclick="selectPlayerSubtitleTrack(_decodeSafe('${safeFile}'))" class="player-sub-radio-btn" title="${esc(track.filename)}">
            <span class="player-sub-radio-dot" aria-hidden="true"></span>
            <span class="truncate">${esc(track.label || track.filename)}</span>
          </button>
          <button type="button" onclick="deletePlayerSubtitleTrack(event, '${safeFile}')" aria-label="Remove subtitle ${esc(track.label || track.filename)}" title="Delete subtitle file" class="p-1.5 rounded text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 transition flex-shrink-0">
            <i data-lucide="trash-2" aria-hidden="true" class="w-3.5 h-3.5"></i>
          </button>
        </div>
      `;
    });
  }

  listEl.innerHTML = html;
  if (window.lucide) lucide.createIcons({ root: listEl });
}

function selectPlayerSubtitleTrack(filenameOrNull) {
  const video = document.getElementById("player-video");
  if (!filenameOrNull) {
    playerSubtitlesActive = false;
    currentPlayerSubFilename = null;
    if (video && video.textTracks) {
      for (let i = 0; i < video.textTracks.length; i++) {
        video.textTracks[i].mode = "disabled";
      }
    }
    _renderActiveSubtitleCues();
    _updatePlayerSubButtonUI(false);
    renderPlayerSubTracksList();
    return;
  }

  const chosen = currentPlayerSubTracks.find(t => t.filename === filenameOrNull);
  if (!chosen || !video) return;

  lastSelectedSubFilename = chosen.filename;
  currentPlayerSubFilename = chosen.filename;
  playerSubtitlesActive = true;
  attachSubtitleTrackToPlayer(video, chosen.url, chosen);
  renderPlayerSubTracksList();
  _updatePlayerSubButtonUI(true);
}

async function refreshPlayerSubtitleTracks(rawPath, preferFilename = null) {
  const modal = document.getElementById("player-modal");
  const video = document.getElementById("player-video");
  if (!rawPath) return;

  try {
    const res = await fetch(`/api/files/subtitle?path=${encodeURIComponent(rawPath)}`, { cache: "no-store" });
    if (!res.ok) return;
    const data = await _readJsonSafe(res, null);
    if (!data || !modal?.open || _decodeSafe(currentPlayerPath) !== rawPath) return;

    currentPlayerSubTracks = Array.isArray(data.tracks) ? data.tracks : [];
    const syncToggleBtn = document.getElementById("player-sub-sync-toggle-btn");

    if (currentPlayerSubTracks.length === 0) {
      currentPlayerSubUrl = null;
      currentPlayerSubFilename = null;
      if (syncToggleBtn) syncToggleBtn.classList.add("hidden");
      renderPlayerSubTracksList();
      _updatePlayerSubButtonUI(false);
      _renderActiveSubtitleCues();
      return;
    }

    let picked = null;
    if (preferFilename) {
      picked = currentPlayerSubTracks.find(t => t.filename === preferFilename) || null;
    }
    if (!picked && currentPlayerSubFilename) {
      picked = currentPlayerSubTracks.find(t => t.filename === currentPlayerSubFilename) || null;
    }
    if (!picked && currentPlayerSubUrl) {
      const baseCur = currentPlayerSubUrl.split("?")[0];
      picked = currentPlayerSubTracks.find(t => t.url.split("?")[0] === baseCur) || null;
    }
    if (!picked) {
      picked = currentPlayerSubTracks[0];
    }

    if (picked) {
      const needsAttach = !currentPlayerSubUrl || currentPlayerSubUrl.split("?")[0] !== picked.url.split("?")[0] || preferFilename !== null;
      currentPlayerSubFilename = picked.filename;
      lastSelectedSubFilename = picked.filename;
      if (needsAttach && video && playerSubtitlesActive) {
        attachSubtitleTrackToPlayer(video, picked.url, picked);
      } else {
        currentPlayerSubUrl = picked.url;
        if (syncToggleBtn) {
          syncToggleBtn.classList.remove("hidden");
          if (window.lucide) lucide.createIcons({ root: syncToggleBtn });
        }
      }
    }

    renderPlayerSubTracksList();
    _updatePlayerSubButtonUI(playerSubtitlesActive);
  } catch (_) {}
}

async function uploadPlayerSubtitleFile(file) {
  if (!file || !currentPlayerPath) return;
  const decodedPath = _decodeSafe(currentPlayerPath);
  const labelInput = document.getElementById("player-sub-upload-label");
  const statusEl = document.getElementById("player-sub-upload-status");
  const dropzone = document.getElementById("player-sub-dropzone");
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  if (!["vtt", "srt", "ass", "ssa", "txt"].includes(ext)) {
    const msg = "Please select a .srt, .vtt, .ass, or .ssa subtitle file.";
    if (statusEl) {
      statusEl.textContent = msg;
      statusEl.className = "text-[11px] text-center font-medium text-rose-400";
    }
    showToast(msg, "error");
    return;
  }

  if (statusEl) {
    statusEl.textContent = `Uploading "${file.name}"...`;
    statusEl.className = "text-[11px] text-center font-medium text-emerald-400";
  }
  if (dropzone) dropzone.classList.add("opacity-60", "pointer-events-none");

  const formData = new FormData();
  formData.append("path", decodedPath);
  formData.append("file", file);
  if (labelInput && labelInput.value.trim()) {
    formData.append("label", labelInput.value.trim());
  }

  try {
    const res = await fetch("/api/files/subtitle/upload", {
      method: "POST",
      body: formData,
    });
    const data = await _readJsonSafe(res, {});
    if (res.ok && data.success && data.track) {
      currentPlayerSubTracks = Array.isArray(data.tracks) ? data.tracks : [data.track];
      if (labelInput) labelInput.value = "";
      if (statusEl) statusEl.classList.add("hidden");
      selectPlayerSubtitleTrack(data.track.filename);
      showPlayerSubView("main");
      showToast(`Loaded subtitle: ${data.track.label}`, "success");
      loadLibrary(false, true);
    } else {
      const errMsg = _readApiErr(data, "Failed to upload subtitle file.");
      if (statusEl) {
        statusEl.textContent = errMsg;
        statusEl.className = "text-[11px] text-center font-medium text-rose-400";
      }
      showToast(errMsg, "error");
    }
  } catch (err) {
    const errMsg = "Upload error: " + (err.message || err);
    if (statusEl) {
      statusEl.textContent = errMsg;
      statusEl.className = "text-[11px] text-center font-medium text-rose-400";
    }
    showToast(errMsg, "error");
  } finally {
    if (dropzone) dropzone.classList.remove("opacity-60", "pointer-events-none");
  }
}

function handlePlayerSubtitleFileSelected(event) {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (file) uploadPlayerSubtitleFile(file);
}

function deletePlayerSubtitleTrack(event, encodedFilename) {
  if (event) {
    event.stopPropagation();
    event.preventDefault();
  }
  if (!currentPlayerPath) return;
  const filename = _decodeSafe(encodedFilename);
  const decodedPath = _decodeSafe(currentPlayerPath);

  showConfirm({
    title: "Delete Subtitle Track",
    message: `Remove subtitle file:\n"${filename}"?`,
    okText: "Delete",
    okColor: "rose",
    onConfirm: async () => {
      try {
        const res = await fetch(
          `/api/files/subtitle?path=${encodeURIComponent(decodedPath)}&subtitle_file=${encodeURIComponent(filename)}`,
          { method: "DELETE" }
        );
        const data = await _readJsonSafe(res, {});
        if (res.ok && data.success) {
          currentPlayerSubTracks = Array.isArray(data.tracks) ? data.tracks : [];
          if (currentPlayerSubFilename === filename) {
            const video = document.getElementById("player-video");
            if (currentPlayerSubTracks.length > 0) {
              selectPlayerSubtitleTrack(currentPlayerSubTracks[0].filename);
            } else {
              currentPlayerSubUrl = null;
              currentPlayerSubFilename = null;
              if (video) {
                video.querySelectorAll("track").forEach(t => t.remove());
              }
              const syncToggleBtn = document.getElementById("player-sub-sync-toggle-btn");
              if (syncToggleBtn) syncToggleBtn.classList.add("hidden");
              togglePlayerSubSyncBar(false);
              _renderActiveSubtitleCues();
            }
          }
          renderPlayerSubTracksList();
          _updatePlayerSubButtonUI(playerSubtitlesActive && Boolean(currentPlayerSubUrl));
          showToast("Subtitle track removed", "success");
          loadLibrary(false, true);
        } else {
          showToast(_readApiErr(data, "Could not delete subtitle track."), "error");
        }
      } catch (err) {
        showToast("Delete subtitle error: " + (err.message || err), "error");
      }
    }
  });
}

function togglePlayerSubtitles() {
  if (currentPlayerSubTracks.length === 0 && !currentPlayerSubUrl) {
    const pop = document.getElementById("player-sub-popover");
    showPlayerSubView("upload");
    if (pop && typeof pop.showPopover === "function") {
      try { pop.showPopover(); } catch (_) {}
    }
    return;
  }

  if (playerSubtitlesActive && currentPlayerSubUrl) {
    selectPlayerSubtitleTrack(null);
    showToast("Subtitles disabled", "info");
  } else {
    const nextFile = lastSelectedSubFilename
      && currentPlayerSubTracks.some(t => t.filename === lastSelectedSubFilename)
      ? lastSelectedSubFilename
      : (currentPlayerSubTracks[0]?.filename || null);
    if (nextFile) {
      selectPlayerSubtitleTrack(nextFile);
    } else {
      playerSubtitlesActive = true;
      _renderActiveSubtitleCues();
      _updatePlayerSubButtonUI(true);
    }
    showToast("Subtitles enabled", "info");
  }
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
  _updateFixDriftButtonState(video);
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

const SUBTITLE_FPS_PRESETS = [
  { factor: 1.04270833, value: "1.04270833", label: "Subs Too Fast (25→23.976 fps)" },
  { factor: 0.95904096, value: "0.95904096", label: "Subs Too Slow (23.976→25 fps)" },
  { factor: 1.001, value: "1.001", label: "Tiny Drift Slower (24→23.976)" },
  { factor: 0.999001, value: "0.999001", label: "Tiny Drift Faster (23.976→24)" },
];

function _updateFixDriftButtonState(video = document.getElementById("player-video")) {
  const fixBtn = document.getElementById("player-sub-fix-drift-btn");
  if (!fixBtn) return;
  const anchor = playerSubBaseCues.length ? playerSubBaseCues[0].start : 0;
  const curT = video ? (video.currentTime || 0) : 0;
  const eligible = playerSubBaseCues.length > 0 && Math.abs(playerSubOffsetSec) >= 0.5 && (curT - anchor) >= 120;
  fixBtn.disabled = !eligible;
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
  if (speedSelect) {
    let customOpt = document.getElementById("player-sub-speed-custom");
    if (!speedChanged) {
      if (customOpt) customOpt.remove();
      speedSelect.value = "1";
    } else {
      const matched = SUBTITLE_FPS_PRESETS.find(p => Math.abs(p.factor - playerSubSpeedFactor) < 0.0002);
      if (matched) {
        if (customOpt) customOpt.remove();
        speedSelect.value = matched.value;
      } else {
        if (!customOpt) {
          customOpt = document.createElement("option");
          customOpt.id = "player-sub-speed-custom";
          speedSelect.appendChild(customOpt);
        }
        customOpt.value = playerSubSpeedFactor.toFixed(6);
        customOpt.textContent = `Custom Drift (${playerSubSpeedFactor.toFixed(4)}x)`;
        speedSelect.value = customOpt.value;
      }
    }
  }
  _updateFixDriftButtonState();
}

function applyTwoPointDriftFix() {
  const video = document.getElementById("player-video");
  if (!video || !playerSubBaseCues.length) {
    showToast("Load subtitles first before fixing drift.", "info");
    return;
  }
  const anchor = playerSubBaseCues[0].start;
  const nowT = video.currentTime || 0;
  const offset = playerSubOffsetSec || 0;

  if ((nowT - anchor) < 120) {
    showToast("Seek at least 2 minutes past the first line, nudge +/- until dialogue matches, then click Fix Drift.", "info");
    return;
  }
  if (Math.abs(offset) < 0.5) {
    showToast("Nudge +/- until this scene matches the audio first, then click Fix Drift.", "info");
    return;
  }

  const subT = nowT - offset;
  if (subT <= anchor + 30) {
    showToast("Subtitle offset is too large for this position — align the start line first with Start Sub Here.", "error");
    return;
  }

  const rawRatio = (nowT - anchor) / (subT - anchor);
  if (rawRatio < 0.85 || rawRatio > 1.20) {
    showToast(`Computed speed (${rawRatio.toFixed(4)}x) is outside safe range (0.85x–1.20x). Double-check the nudge and timestamp.`, "error");
    return;
  }

  const snapped = SUBTITLE_FPS_PRESETS.find(p => Math.abs(rawRatio - p.factor) / p.factor <= 0.008);
  const finalFactor = snapped ? snapped.factor : Number(rawRatio.toFixed(6));

  _applyLiveSubOffset(0, finalFactor);
  const label = snapped ? snapped.label : `${finalFactor.toFixed(4)}x`;
  showToast(`Drift corrected (${label}) with Line #1 pinned — click Save to File to keep!`, "success");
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
  _renderActiveSubtitleCues();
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
    const subParam = currentPlayerSubFilename ? `&subtitle_file=${encodeURIComponent(currentPlayerSubFilename)}` : "";
    const res = await fetch(`/api/files/subtitle/autosync?path=${encodeURIComponent(decodedPath)}${subParam}`, {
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
    const subParam = currentPlayerSubFilename ? `&subtitle_file=${encodeURIComponent(currentPlayerSubFilename)}` : "";
    const qs = `path=${encodeURIComponent(decodedPath)}&offset_seconds=${encodeURIComponent(offsetToSave)}&speed_factor=${encodeURIComponent(speedToSave)}&anchor_seconds=${encodeURIComponent(anchorToSave)}${subParam}`;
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
        const activeMeta = currentPlayerSubTracks.find(t => t.filename === (data.subtitle_file || currentPlayerSubFilename)) || null;
        if (activeMeta) activeMeta.url = data.subtitle_url;
        attachSubtitleTrackToPlayer(video, data.subtitle_url, activeMeta);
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

let _subAttachTimer = null;

function attachSubtitleTrackToPlayer(video, subUrl, trackMeta = null) {
  if (!video || !subUrl) return;
  if (_subAttachTimer) {
    clearTimeout(_subAttachTimer);
    _subAttachTimer = null;
  }
  const syncToggleBtn = document.getElementById("player-sub-sync-toggle-btn");
  const existingTracks = video.querySelectorAll("track");
  existingTracks.forEach(t => t.remove());

  currentPlayerSubUrl = subUrl;
  if (trackMeta && trackMeta.filename) {
    currentPlayerSubFilename = trackMeta.filename;
    lastSelectedSubFilename = trackMeta.filename;
  }
  playerSubBaseCues = [];
  playerSubOffsetSec = 0;
  playerSubSpeedFactor = 1.0;
  _updateSubSyncUI();

  const track = document.createElement("track");
  track.kind = "subtitles";
  track.label = (trackMeta && trackMeta.label) || "English";
  track.srclang = (trackMeta && trackMeta.lang && trackMeta.lang !== "und") ? trackMeta.lang : "en";
  track.src = subUrl;
  track.default = true;
  track.addEventListener("load", () => {
    _captureBaseCuesIfReady(video);
    if (video.textTracks && video.textTracks[0]) {
      video.textTracks[0].oncuechange = _renderActiveSubtitleCues;
    }
    if (Math.abs(playerSubOffsetSec) >= 0.05) {
      _applyLiveSubOffset(playerSubOffsetSec);
    }
    _renderActiveSubtitleCues();
  });
  video.appendChild(track);

  playerSubtitlesActive = true;
  _updatePlayerSubButtonUI(true);
  if (syncToggleBtn) {
    syncToggleBtn.classList.remove("hidden");
    if (window.lucide) lucide.createIcons({ root: syncToggleBtn });
  }

  _subAttachTimer = setTimeout(() => {
    _subAttachTimer = null;
    if (currentPlayerSubUrl !== subUrl) return;
    if (video.textTracks && video.textTracks[0]) {
      video.textTracks[0].oncuechange = _renderActiveSubtitleCues;
      _captureBaseCuesIfReady(video);
      _renderActiveSubtitleCues();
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
  const speedBtn = document.getElementById("player-speed-btn");
  const pipBtn = document.getElementById("player-pip-btn");
  const audioNotice = document.getElementById("player-audio-only-notice");

  if (!modal || !video) return;

  applySubtitleStyle(false);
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
  currentPlayerSubTracks = [];
  currentPlayerSubFilename = null;
  lastSelectedSubFilename = null;
  currentPlayerSubUrl = null;
  playerSubtitlesActive = true;

  const matchedFile = Array.isArray(libraryFiles) ? libraryFiles.find(f => f.relative_path === rawPath) : null;
  const fileVersion = matchedFile && (matchedFile.modified || matchedFile.modified_at);
  const cacheKey = fileVersion ? `?v=${encodeURIComponent(fileVersion)}` : `?t=${Date.now()}`;
  const streamUrl = `/api/files/stream/${encodedPath}${cacheKey}`;
  const downloadUrl = `/api/files/download/${encodedPath}`;

  if (titleEl) titleEl.textContent = title;
  if (dlBtn) dlBtn.href = downloadUrl;
  if (errDlBtn) errDlBtn.href = downloadUrl;
  if (errBanner) errBanner.classList.add("hidden");
  if (audioNotice) audioNotice.classList.add("hidden");

  // Clean previous tracks & attach primary subtitle immediately if known, then load full track list
  const existingTracks = video.querySelectorAll("track");
  existingTracks.forEach(t => t.remove());

  const resolvedSubUrl = encodedSubUrl
    ? _decodeSafe(encodedSubUrl)
    : (matchedFile && matchedFile.subtitle_url ? matchedFile.subtitle_url : null);

  if (resolvedSubUrl) {
    attachSubtitleTrackToPlayer(video, resolvedSubUrl);
  } else {
    _updatePlayerSubButtonUI(false);
    renderPlayerSubTracksList();
    _renderActiveSubtitleCues();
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
  video.onpause = () => {
    updatePlayerTransportUI();
    if (currentPlayerPath) _savePlaybackPosition(_decodeSafe(currentPlayerPath), video.currentTime || 0, video.duration || 0);
  };
  video.onvolumechange = updatePlayerTransportUI;
  video.ontimeupdate = () => {
    updatePlayerTransportUI();
    _renderActiveSubtitleCues();
    const now = Date.now();
    if (currentPlayerPath && now - _lastPosSaveAt > 3000) {
      _lastPosSaveAt = now;
      _savePlaybackPosition(_decodeSafe(currentPlayerPath), video.currentTime || 0, video.duration || 0);
    }
  };
  video.onended = () => {
    if (currentPlayerPath) _savePlaybackPosition(_decodeSafe(currentPlayerPath), video.duration || 0, video.duration || 0);
    _playNextVideoInLibrary();
  };

  video.onloadedmetadata = () => {
    updatePlayerTransportUI();
    if (currentPlayerPath) {
      const saved = _getSavedPosition(_decodeSafe(currentPlayerPath));
      if (saved && isFinite(video.duration) && saved.t < video.duration - 15) {
        video.currentTime = saved.t;
        showToast(`Resumed at ${formatPlayerClock(saved.t)}`, "info");
      }
    }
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
  refreshPlayerSubtitleTracks(rawPath);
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
  const syncToggleBtn = document.getElementById("player-sub-sync-toggle-btn");
  const speedBtn = document.getElementById("player-speed-btn");
  const pipBtn = document.getElementById("player-pip-btn");
  const audioNotice = document.getElementById("player-audio-only-notice");
  const subOverlay = document.getElementById("player-sub-overlay");
  const subOverlayText = document.getElementById("player-sub-overlay-text");
  const dropHint = document.getElementById("player-sub-drop-hint");

  closePlayerSubPopover();
  showPlayerSubView("main");
  if (errBanner) errBanner.classList.add("hidden");
  if (subOverlay) subOverlay.classList.add("hidden");
  if (subOverlayText) subOverlayText.innerHTML = "";
  if (dropHint) dropHint.classList.add("hidden");
  setPlayerBuffering(false);
  togglePlayerTheaterMode(false);
  togglePlayerSubSyncBar(false);
  if (syncToggleBtn) syncToggleBtn.classList.add("hidden");
  if (pipBtn) pipBtn.classList.add("hidden");
  if (speedBtn) speedBtn.textContent = "1x";
  if (audioNotice) audioNotice.classList.add("hidden");
  currentPlayerPath = null;
  currentPlayerTitle = null;
  currentPlayerSubUrl = null;
  currentPlayerSubTracks = [];
  currentPlayerSubFilename = null;
  lastSelectedSubFilename = null;
  playerSubtitlesActive = true;
  playerSubBaseCues = [];
  playerSubOffsetSec = 0;
  playerSubSpeedFactor = 1.0;
  _updateSubSyncUI();
  _updatePlayerSubButtonUI(false);
  renderPlayerSubTracksList();

  if (_subAttachTimer) {
    clearTimeout(_subAttachTimer);
    _subAttachTimer = null;
  }
  if (video) {
    if (currentPlayerPath) {
      _savePlaybackPosition(_decodeSafe(currentPlayerPath), video.currentTime || 0, video.duration || 0);
    }
    if (document.pictureInPictureElement === video) {
      document.exitPictureInPicture().catch(() => {});
    }
    video.onerror = null;
    video.onloadstart = null;
    video.onwaiting = null;
    video.oncanplay = null;
    video.onplaying = null;
    video.onplay = null;
    video.onpause = null;
    video.onvolumechange = null;
    video.ontimeupdate = null;
    video.onended = null;
    video.onloadedmetadata = null;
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
      if (e.target.closest("#player-sub-popover, #player-sub-menu-trigger")) return;
      if (e.target === playerModal || (!video.contains(e.target) && !e.target.closest("button, a, input, select, #player-error-banner"))) {
        dismissNativeVideoMenu();
      }
    });
  }

  // Subtitle popover toggle sync (aria-expanded + JS positioning fallback when Anchor Positioning is unavailable)
  const subPopover = document.getElementById("player-sub-popover");
  const subTrigger = document.getElementById("player-sub-menu-trigger");
  if (subPopover && subTrigger) {
    subPopover.addEventListener("toggle", (e) => {
      const isOpen = e.newState === "open";
      subTrigger.setAttribute("aria-expanded", isOpen ? "true" : "false");
      if (isOpen) {
        _positionSubtitlePopoverFallback();
        renderPlayerSubTracksList();
        applySubtitleStyle(false);
        if (window.lucide) lucide.createIcons({ root: subPopover });
      } else {
        showPlayerSubView("main");
      }
    });
  }

  // Drag-and-drop subtitle upload inside popover dropzone AND directly on the video stage
  const subDropzone = document.getElementById("player-sub-dropzone");
  if (subDropzone) {
    ["dragenter", "dragover"].forEach(evt => {
      subDropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        subDropzone.classList.add("border-emerald-400", "bg-emerald-950/30");
      });
    });
    ["dragleave", "drop"].forEach(evt => {
      subDropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        subDropzone.classList.remove("border-emerald-400", "bg-emerald-950/30");
      });
    });
    subDropzone.addEventListener("drop", (e) => {
      const file = e.dataTransfer?.files?.[0];
      if (file) uploadPlayerSubtitleFile(file);
    });
  }

  const videoStage = document.getElementById("player-video-stage");
  const dropHint = document.getElementById("player-sub-drop-hint");
  if (videoStage) {
    let dragDepth = 0;
    videoStage.addEventListener("dragenter", (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      e.preventDefault();
      dragDepth++;
      if (dropHint) dropHint.classList.remove("hidden");
    });
    videoStage.addEventListener("dragover", (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      e.preventDefault();
    });
    videoStage.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0 && dropHint) dropHint.classList.add("hidden");
    });
    videoStage.addEventListener("drop", (e) => {
      dragDepth = 0;
      if (dropHint) dropHint.classList.add("hidden");
      const file = e.dataTransfer?.files?.[0];
      if (file && currentPlayerPath) {
        e.preventDefault();
        uploadPlayerSubtitleFile(file);
      }
    });
  }

  // Hybrid fullscreen subtitle mode (HTML overlay on stage/theater fullscreen, native ::cue on <video> fullscreen)
  document.addEventListener("fullscreenchange", _renderActiveSubtitleCues);
  document.addEventListener("webkitfullscreenchange", _renderActiveSubtitleCues);
  const playerVideoEl = document.getElementById("player-video");
  if (playerVideoEl) {
    playerVideoEl.addEventListener("webkitbeginfullscreen", _renderActiveSubtitleCues);
    playerVideoEl.addEventListener("webkitendfullscreen", _renderActiveSubtitleCues);
  }
  applySubtitleStyle(false);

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
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;
      togglePlayerSubtitles();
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
      const stage = document.getElementById("player-video-stage") || video;
      if (document.fullscreenElement) {
        document.exitFullscreen().catch(() => {});
      } else if (stage.requestFullscreen) {
        stage.requestFullscreen().catch(() => {});
      } else if (video.requestFullscreen) {
        video.requestFullscreen().catch(() => {});
      }
    }
  }, true);
});
