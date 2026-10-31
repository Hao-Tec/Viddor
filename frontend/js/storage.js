// Viddor Storage Analytics & System Info

async function loadStorage(manual = false) {
  const icon = document.getElementById("storage-refresh-icon");
  if (manual && icon) icon.classList.add("animate-spin");

  try {
    const res = await fetch('/api/storage');
    const data = await res.json();
    renderStorage(data);
  } catch (e) {
    console.error("Failed to load storage info:", e);
  } finally {
    if (manual && icon) {
      setTimeout(() => icon.classList.remove("animate-spin"), 500);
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
  if (elFileCount) elFileCount.textContent = `${info.total_files} ${info.total_files === 1 ? 'downloaded file' : 'downloaded files'}`;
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

function promptCleanTrash() {
  showConfirm({
    title: 'Clean Trash Files',
    message: 'Remove all broken downloads (.part), leftover subtitles (.vtt), and orphaned thumbnail files from the downloads folder?',
    okText: 'Clean Trash',
    okColor: 'rose',
    onConfirm: async () => {
      const icon = document.getElementById("trash-clean-icon");
      if (icon) icon.classList.add("animate-spin");

      try {
        const res = await fetch('/api/storage/cleanup', { method: 'POST' });
        const data = await res.json();
        const fileWord = data.deleted_count === 1 ? 'file' : 'files';
        showToast(`Cleaned ${data.deleted_count} trash ${fileWord} (${data.deleted_size_str} freed)`, "success");
        await loadStorage();
        if (typeof loadLibrary === "function") loadLibrary();
      } catch (err) {
        showToast("Trash cleanup failed: " + err.message, "error");
      } finally {
        if (icon) {
          setTimeout(() => icon.classList.remove("animate-spin"), 600);
        }
      }
    }
  });
}
