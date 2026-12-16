// Viddor Storage Analytics & System Info

let latestStorageInfo = null;

async function loadStorage(manual = false) {
  const icon = document.getElementById("storage-refresh-icon");
  if (manual && icon) icon.classList.add("animate-spin");

  try {
    const [storageRes, catsRes] = await Promise.all([
      fetch('/api/storage'),
      manual || !Array.isArray(window.cachedCategoriesDetails) || window.cachedCategoriesDetails.length === 0
        ? fetch('/api/categories', { cache: 'no-store' }).catch(() => null)
        : Promise.resolve(null)
    ]);

    if (!storageRes.ok) {
      throw new Error(`HTTP ${storageRes.status}`);
    }
    const data = typeof safeJson === 'function' ? await safeJson(storageRes, null) : await storageRes.json();
    if (!data || typeof data !== 'object') {
      throw new Error("Invalid storage payload");
    }
    latestStorageInfo = data;

    if (catsRes && catsRes.ok) {
      const catData = await catsRes.json().catch(() => null);
      if (catData && Array.isArray(catData.details)) {
        window.cachedCategoriesDetails = catData.details;
      }
    }

    renderStorage(data);
    renderStorageCollections(window.cachedCategoriesDetails || [], data.downloads_bytes || 0);
  } catch (e) {
    console.error("Failed to load storage info:", e);
  } finally {
    if (manual) {
      setTimeout(() => {
        const liveIcon = document.getElementById("storage-refresh-icon");
        if (liveIcon) liveIcon.classList.remove("animate-spin");
      }, 500);
    }
  }
}

function renderStorage(info) {
  const elTotal = document.getElementById("storage-total");
  const elViddor = document.getElementById("storage-viddor");
  const elFree = document.getElementById("storage-free");
  const elUsed = document.getElementById("storage-used");
  const elFileCount = document.getElementById("storage-file-count");
  const elUsedPercent = document.getElementById("storage-used-percent");
  const elBarLabel = document.getElementById("storage-bar-label");
  const barViddor = document.getElementById("bar-viddor");
  const barOther = document.getElementById("bar-other");

  if (elTotal) elTotal.textContent = info.total_disk_str;
  if (elViddor) elViddor.textContent = info.downloads_size_str;
  if (elFree) elFree.textContent = info.free_disk_str;
  if (elUsed) elUsed.textContent = info.used_disk_str;
  if (elFileCount) {
    if (info.all_files_count && info.all_files_count > info.total_files) {
      elFileCount.textContent = `${info.total_files} media files (${info.all_files_count} total items)`;
    } else {
      elFileCount.textContent = `${info.total_files} ${info.total_files === 1 ? 'media file' : 'media files'}`;
    }
  }
  if (elUsedPercent) elUsedPercent.textContent = `${info.percent_used}% disk used`;
  if (elBarLabel) elBarLabel.textContent = `${info.percent_used}% used (${info.percent_downloads}% Viddor)`;

  if (barViddor) {
    barViddor.style.width = `${info.percent_downloads}%`;
  }
  if (barOther) {
    const otherPercent = Math.max(0, info.percent_used - info.percent_downloads);
    barOther.style.width = `${otherPercent}%`;
  }
}

function renderStorageCollections(categories, totalViddorBytes) {
  const listEl = document.getElementById("storage-collections-list");
  const summaryEl = document.getElementById("storage-collections-summary");
  if (!listEl) return;

  if (!Array.isArray(categories) || categories.length === 0) {
    if (summaryEl) summaryEl.textContent = "";
    listEl.innerHTML = `
      <div class="col-span-full py-6 text-center text-xs text-slate-500 dark:text-slate-400 border border-dashed border-slate-200 dark:border-slate-800 rounded-lg">
        No collection subfolders created yet. Use "+ Folder" on the Downloader tab to organize media.
      </div>
    `;
    return;
  }

  const esc = typeof escapeHtml === 'function' ? escapeHtml : (s => String(s || ''));
  const sorted = [...categories].sort((a, b) => (b.total_size || 0) - (a.total_size || 0));
  if (summaryEl) {
    summaryEl.textContent = `${sorted.length} ${sorted.length === 1 ? 'folder' : 'folders'}`;
  }

  listEl.innerHTML = sorted.map(cat => {
    const bytes = cat.total_size || 0;
    const pct = totalViddorBytes > 0 ? Math.min(100, Math.round((bytes / totalViddorBytes) * 100)) : 0;
    const count = cat.file_count || 0;
    const safeCat = encodeURIComponent(cat.name).replace(/'/g, "%27");
    const displayName = esc(cat.name);

    return `
      <button type="button" onclick="openLibraryCategory(safeDecode('${safeCat}'))" class="text-left p-3.5 rounded-lg bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 hover:border-emerald-500/60 transition flex flex-col gap-2">
        <div class="flex items-center justify-between gap-2 w-full">
          <span class="flex items-center space-x-2 min-w-0">
            <i data-lucide="folder" aria-hidden="true" class="w-4 h-4 text-emerald-600 dark:text-emerald-400 flex-shrink-0"></i>
            <span class="text-xs font-semibold text-slate-900 dark:text-white truncate">${displayName}</span>
          </span>
          <span class="text-xs font-mono font-semibold text-slate-700 dark:text-slate-300 flex-shrink-0">${esc(cat.total_size_str || '0 B')}</span>
        </div>
        <div class="w-full h-1.5 bg-slate-200 dark:bg-slate-700 rounded-full overflow-hidden">
          <div class="h-full bg-emerald-600 dark:bg-emerald-500 rounded-full transition-all duration-300" style="width: ${pct}%"></div>
        </div>
        <div class="flex items-center justify-between text-[11px] text-slate-500 dark:text-slate-400 font-mono w-full">
          <span>${count} ${count === 1 ? 'file' : 'files'}</span>
          <span>${pct}% of library</span>
        </div>
      </button>
    `;
  }).join('');

  if (window.lucide) lucide.createIcons({ root: listEl });
}

function openLibraryCategory(categoryName) {
  if (typeof selectCategoryFilter === 'function') {
    selectCategoryFilter(categoryName);
  }
  if (typeof switchTab === 'function') {
    switchTab('library');
  }
}

function promptCleanTrash() {
  showConfirm({
    title: 'Clean Trash Files',
    message: 'Remove all broken downloads (.part), leftover subtitles (.vtt), and orphaned thumbnail files from the downloads folder?',
    okText: 'Clean Trash',
    okColor: 'rose',
    onConfirm: async () => {
      const btn = document.getElementById("trash-clean-btn");
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = `<i data-lucide="loader-2" aria-hidden="true" class="w-3.5 h-3.5 animate-spin"></i><span>Cleaning...</span>`;
        if (window.lucide) lucide.createIcons({ root: btn });
      }

      try {
        const res = await fetch('/api/storage/cleanup', { method: 'POST' });
        const data = typeof safeJson === 'function' ? await safeJson(res, {}) : await res.json().catch(() => ({}));
        if (!res.ok) {
          const msg = typeof extractApiError === 'function' ? extractApiError(data, `HTTP ${res.status}`) : `HTTP ${res.status}`;
          showToast("Trash cleanup failed: " + msg, "error");
        } else if (data.deleted_count === 0) {
          showToast("Storage is already clean — no trash files found", "info");
        } else {
          const fileWord = data.deleted_count === 1 ? 'file' : 'files';
          showToast(`Cleaned ${data.deleted_count} trash ${fileWord} (${data.deleted_size_str} freed)`, "success");
        }
      } catch (err) {
        showToast("Trash cleanup failed: " + err.message, "error");
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = `<i data-lucide="trash-2" id="trash-clean-icon" aria-hidden="true" class="w-3.5 h-3.5"></i><span>Clean Trash Files</span>`;
          if (window.lucide) lucide.createIcons({ root: btn });
        }
        await loadStorage();
        if (typeof loadLibrary === "function") await loadLibrary();
      }
    }
  });
}
