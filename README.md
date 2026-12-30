# Viddor

[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](LICENSE)
[![CI](https://github.com/Hao-Tec/Viddor/actions/workflows/ci.yml/badge.svg?style=flat-square)](https://github.com/Hao-Tec/Viddor/actions/workflows/ci.yml)
[![Docker Publish](https://github.com/Hao-Tec/Viddor/actions/workflows/docker-publish.yml/badge.svg?style=flat-square)](https://github.com/Hao-Tec/Viddor/actions/workflows/docker-publish.yml)
[![Release](https://img.shields.io/github/v/release/Hao-Tec/Viddor?style=flat-square&color=10b981)](https://github.com/Hao-Tec/Viddor/releases)
[![Stars](https://img.shields.io/github/stars/Hao-Tec/Viddor?style=flat-square&color=10b981)](https://github.com/Hao-Tec/Viddor/stargazers)
[![Docker](https://img.shields.io/badge/Docker-amd64%20%7C%20arm64-2496ed?style=flat-square)](https://github.com/Hao-Tec/Viddor/pkgs/container/viddor)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776ab?style=flat-square)](https://www.python.org/)

**Save videos, movies, online courses, and music from 1,000+ sites — with zero pop-up ads, fake download buttons, or shady redirects.**

Tired of clicking a "Download" button only to get thrown onto spam or adult sites? Viddor runs privately on your own computer or home server. Paste a link from **YouTube, Bilibili, TikTok, Instagram, Vimeo, online course platforms, or magnet/torrent links** — and even on streaming pages with **no download button**, the built-in 1-click Browser Grabber catches the video and subtitles straight from the player.

Everything downloads cleanly with **subtitles included**, **English audio set first**, and a **built-in player** so you can watch on your laptop or phone — even while a file is still downloading.

![Viddor Universal Downloader](docs/screenshots/downloader.png)

---

## How to Install (Pick Your Setup)

> **Direct Prebuilt Package:** [`ghcr.io/hao-tec/viddor:latest`](https://github.com/Hao-Tec/Viddor/pkgs/container/viddor) (public, multi-arch `linux/amd64` and `linux/arm64` — no account or login needed).

### 1. Fastest — 1-Command Docker Run

```bash
docker run -d \
  --name viddor \
  --restart unless-stopped \
  -p 8080:8080 \
  -v $(pwd)/downloads:/downloads \
  -v $(pwd)/data:/app/data \
  ghcr.io/hao-tec/viddor:latest
```

Then open **[http://localhost:8080](http://localhost:8080)** in your browser.

### 2. Docker Compose (Copy & Paste)

Save this as `docker-compose.yml` and run `docker compose up -d`:

```yaml
services:
  viddor:
    image: ghcr.io/hao-tec/viddor:latest
    container_name: viddor
    restart: unless-stopped
    ports:
      - "8080:8080"
    volumes:
      - ./downloads:/downloads
      - ./data:/app/data
```

### 3. One-Click Homelab Templates

Ready-made templates for popular home servers using `ghcr.io/hao-tec/viddor:latest` and the official [app icon](docs/icon.png):

| Platform | Template | How to Install |
| :--- | :--- | :--- |
| **CasaOS** | [deploy/casaos/docker-compose.yml](deploy/casaos/docker-compose.yml) | App Store → **Custom Install** → **Import** → paste the raw YAML |
| **Dockge / Portainer** | [deploy/dockge/compose.yaml](deploy/dockge/compose.yaml) | Create new stack → paste the compose file → click **Deploy** |
| **Unraid** | [deploy/unraid/viddor.xml](deploy/unraid/viddor.xml) | Drop XML into `/boot/config/plugins/dockerMan/templates-user/` → **Docker → Add Container** |
| **TrueNAS SCALE** | [deploy/truenas/docker-compose.yml](deploy/truenas/docker-compose.yml) | **Apps → Discover Apps → Install via YAML** (update pool paths) |

### 4. Windows / Mac / Linux Launcher (No Command Line)

Download or clone this repository, make sure Docker Desktop is running, and double-click:
- **Windows:** `start.bat`
- **Mac / Linux:** `chmod +x start.sh && ./start.sh`

---

## Why People Switch to Viddor

| Frustration on Normal Sites & Tools | How Viddor Handles It |
| :--- | :--- |
| **Pop-up ads, fake buttons & redirects to adult sites** | Zero ads, zero trackers, zero third-party download websites — runs 100% locally |
| **No download button on embedded video players** | 1-click **Browser Grabber** userscript (`v1.4.0`) and bookmarklet (`v3.1`) find hidden video and subtitle links inside embedded players automatically |
| **Downloads stop, fail, or power cuts wipe your queue** | Multi-connection **Turbo Mode** (`aria2c`), automatic retries, resume clock-mismatch protection (no fake "9-hour" files), 15s progress checkpoints, and crash-safe `fsync` + `queue.json.bak` auto-recovery |
| **File downloads, but plays with no sound, wrong length, or a black screen** | Automatically fixes tricky formats, repairs mid-file timestamp jumps, picks **English audio first**, converts audio/video for browsers, and includes a 1-click **Repair for Web** button |
| **Subtitles missing, wrong format, hard to read, or drifting out of sync** | Auto-detects `.vtt`/`.srt` and JSON subtitle catalogs (Wyzie/Vidcore/Vidfast), lets you **upload** `.srt`/`.vtt`/`.ass`/`.ssa` straight into the player, **customize** colors/size/position/presets live, and fix drift in 1 click with **Start Sub Here**, **Fix Drift**, **Auto-Sync**, and **Save to File** |
| **Logging into one site wipes your other logins** | Built-in **Cookie Vault** merges logins safely across 20+ sites (YouTube, Bilibili, Instagram, course portals, and more) |
| **Having to wait for a huge movie to finish** | Built-in web player lets you **watch while downloading**, on desktop or your phone over home Wi-Fi |

---

## Screenshots

| Downloaded Media Library | In-Browser Player & Captions |
| :---: | :---: |
| ![Downloaded Media Library](docs/screenshots/library.png) | ![In-Browser Player & Captions](docs/screenshots/player.png) |

| Queue & Live Transfers | Browser Stream Sniffer & Bookmarklet |
| :---: | :---: |
| ![Queue & Live Transfers](docs/screenshots/queue.png) | ![Browser Stream Sniffer & Bookmarklet](docs/screenshots/sniffer.png) |

| Storage Analytics |
| :---: |
| ![Storage Analytics](docs/screenshots/storage.png) |

---

## What You Can Do With Viddor

### Downloading & Saving
- **1,000+ sites supported** (YouTube, Bilibili, TikTok, Instagram, Vimeo, educational course sites, and direct `.m3u8`/`.mp4`/`.mkv` links).
- **1-Click Browser Grabber (`viddor-sniffer.user.js` v1.4.0)**: Install via Tampermonkey or Violentmonkey (or use the zero-extension bookmarklet) to grab videos, `.vtt`/`.srt` files, extensionless `text/plain` subtitles, and JSON subtitle catalogs (`/wyzie?id=...`) right off pages that hide their links inside embedded players.
- **Fast Turbo Downloads & Torrents**: 16-connection acceleration for direct files plus built-in support for `magnet:` torrent links.
- **Preview Before Downloading**: Click **Inspect** to check the title, duration, and available quality options before starting.
- **Batch Mode & Playlist Control**: Paste multiple links at once; full playlists only download when you explicitly check the box.
- **Clip Trimmer**: Save only a specific moment with auto-formatted `HH:MM:SS` inputs (no need to type colons). For HLS streams, Viddor slices the playlist so it downloads *only* those exact scenes with a real progress bar — never an empty or broken clip.
- **Clean Subtitles & Audio**: Optional SponsorBlock ad/intro skipping, embedded chapters, smart companion subtitle detection (`.vtt`/`.srt`, extensionless `text/plain`, Wyzie/JSON catalogs, automatic SRT → WebVTT conversion, parallel `/vd/<id>/subs/` probing), and automatic English audio priority.
- **Multi-Site Cookie Vault**: Paste or upload exported cookies to download from your logged-in accounts without wiping older site sessions (stored with crash-safe `fsync` writes).

### Watching, Organizing & Repairing
- **Built-In Player**: Watch in any desktop or mobile browser with captions, speed control, picture-in-picture, theater mode, keyboard shortcuts, and live playback of in-progress downloads.
- **In-Player Subtitle Manager (`CC` Menu)**: Upload `.srt`, `.vtt`, `.ass`, or `.ssa` files right inside the player (click to browse or drag-and-drop directly onto the video), switch between multiple tracks, or delete extras. Auto-converts to browser-ready WebVTT.
- **Live Subtitle Styling**: Open **CC → Customize** to preview and adjust font size, font style, bold, text & background colors/opacity, edge style (*Shadow*, *Outline*, *Raised*, *None*), and vertical position — or pick one of 4 built-in presets (*Default*, *Cinema Yellow*, *High Contrast*, *Clean Outline*). Settings are saved automatically.
- **Smart Subtitle Sync & 1-Click `Fix Drift`**: Fix early, late, or drifting captions live using **`-2s` / `-0.5s` / `+0.5s` / `+2s`** (or **`G` / `H`**, **`[` / `]`**), **`Start Sub Here`** (pins Line #1 to the current playback time), plain-English speed options (**`Subs Too Fast (25→23.976 fps)`**, **`Subs Too Slow (23.976→25 fps)`**, **`Tiny Drift Slower/Faster`**), 1-click **`Fix Drift`** (jump >2 min ahead, nudge to match, and Viddor fixes the speed for the whole movie while keeping Line #1 pinned), FFmpeg **`Auto-Sync`**, and **`Save to File`** to permanently rewrite the `.vtt` track.
- **Crash-Safe Queue & Seamless Resume**: Active transfers checkpoint every 15 seconds using `fsync` writes and a rolling `queue.json.bak` backup so sudden power loss never wipes your queue. Resuming HLS streams automatically prevents duplicate headers and rescales mismatched mirror clocks so movies never end up with a wrong duration.
- **1-Click Repair for Web**: Fixes disguised streaming headers, repairs mid-file timestamp jumps (losslessly, no re-download), adds instant seeking (`+faststart`), puts English audio first, and converts stubborn H.265/HEVC or AC3 files so they actually play.
- **Instant Pause & Cancel**: Frees up your internet immediately and saves progress so you can resume later.
- **Action-Frame Thumbnail Picker**: Click the camera button to jump past black intros to a crisp preview frame.
- **Folders & Storage Cleanup**: Sort downloads into folders (`Movies`, `Courses`, `Music`, etc.) and clean up leftover temporary files in one click.
- **Built-In Engine Updater**: Keep `yt-dlp` up to date straight from the top navbar button.
- **100% Offline UI**: Zero external CDNs or tracking scripts — works even on an isolated home network.

---

## Build from Source & Bare-Metal Setup

### Build Locally with Docker Compose
```bash
git clone https://github.com/Hao-Tec/Viddor.git
cd Viddor
docker compose up -d --build
```

### Run Without Docker (Python 3.11+, FFmpeg, optional `aria2c`)
```bash
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --host 0.0.0.0 --port 8080 --reload
```

---

## Configuration

| Variable | Docker Default | Local Default | Description |
| :--- | :--- | :--- | :--- |
| `PORT` | `8080` | `8080` | Web dashboard and API port |
| `HOST` | `0.0.0.0` | `0.0.0.0` | Network interface address |
| `MAX_CONCURRENT` | `3` | `3` | Maximum simultaneous downloads |
| `DOWNLOAD_DIR` | `/downloads` | `./downloads` | Where downloaded media is saved |
| `DATA_DIR` | `/app/data` | `./data` | Where `queue.json`, `queue.json.bak`, `config.json`, and `cookies.txt` live |
| `VIDDOR_AUTH` | *(unset / off)* | *(unset / off)* | Optional password lock (`username:password` or `password`/PIN only) |
| `ALLOWED_ORIGINS` | *(same-origin)* | *(same-origin)* | Optional comma-separated extra browser origins allowed to call `/api/*` |
| `ALLOW_PRIVATE_URLS` | `false` | `false` | Set `true` to allow downloading from LAN/localhost IP addresses |

### Optional Password / PIN Lock (`VIDDOR_AUTH`)

Viddor is unlocked by default for easy local use. To protect the dashboard and API on a shared LAN or VPS, set `VIDDOR_AUTH` in `docker-compose.yml` (or pass `-e VIDDOR_AUTH=...` to `docker run`) using **either** method:

1. **Username & Password (recommended):**
   ```yaml
   environment:
     - VIDDOR_AUTH=admin:your-strong-password
   ```
   Both the username and password must match.

2. **Password / PIN Only:**
   ```yaml
   environment:
     - VIDDOR_AUTH=your-password-or-pin
   ```
   Any username works — only the password/PIN is checked.

Apply changes with `docker compose up -d`. Leaving `VIDDOR_AUTH` unset or empty disables authentication. `/api/health` stays open so Docker healthchecks continue passing.

---

## Under the Hood (For Developers)

```mermaid
flowchart LR
    UI["Web UI (Zero-CDN Local Assets)"]
    API["FastAPI Backend (REST, Range Streamer & Inspector)"]
    WS["WebSocket Hub (/ws/status & /ws/terminal)"]
    MGR["Async Download Manager (Atomic Queue)"]
    CORE["yt-dlp + aria2c (16x Acceleration)"]
    FFMPEG["FFmpeg (Sanitizer, Sync Remux & FastStart)"]
    STORE["Volumes (/downloads & /app/data)"]

    UI <-->|"REST & HTTP 206 Range"| API
    UI <-->|"Live Telemetry & Logs"| WS
    API --> MGR
    MGR --> WS
    MGR --> CORE
    CORE --> FFMPEG
    FFMPEG --> STORE
    API -->|"Chunked Read"| STORE
```

```text
Viddor/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI routes, HTTP 206 streamer, WebSocket hub
│   │   ├── downloader.py    # Worker pool, aria2c/yt-dlp orchestration, sanitizer, queue
│   │   ├── ytdlp_runner.py  # yt-dlp wrapper (CDN extensions, TTML safety, prefix stripping)
│   │   ├── cookies.py       # Netscape parser & RFC 6265 cookie merger
│   │   ├── storage.py       # Disk telemetry, library cache, thumbnails, subtitles
│   │   ├── models.py        # Pydantic v2 schemas
│   │   └── config.py        # Environment path resolution
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   ├── css/styles.css
│   ├── js/                  # app.js, queue.js, library.js, storage.js, terminal.js
│   ├── vendor/              # Bundled Tailwind & Lucide icons (100% offline)
│   └── viddor-sniffer.user.js
├── deploy/                  # CasaOS, Dockge/Portainer, Unraid & TrueNAS SCALE templates
├── tests/
│   └── test_viddor_regression.py  # Automated regression test suite (26 tests, zero extra deps)
├── .github/
│   ├── ISSUE_TEMPLATE/
│   ├── PULL_REQUEST_TEMPLATE.md
│   └── workflows/           # CI syntax/regression/build checks & GHCR multi-arch publishing
├── docs/
│   ├── icon.svg / icon.png  # Official app icon for homelab templates
│   └── screenshots/
├── Dockerfile
├── docker-compose.yml
├── start.bat / start.sh
├── CONTRIBUTING.md
├── SECURITY.md
└── LICENSE
```

<details>
<summary><b>API Surface (REST & WebSocket Endpoints)</b></summary>

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/download` | Enqueue URLs with quality, container, turbo, clip, category, and referer settings |
| `POST` | `/api/inspect` | Extract stream metadata, duration, thumbnails, and available format profiles |
| `GET` | `/api/queue` | Snapshot of all active, queued, paused, failed, and completed jobs |
| `POST` | `/api/queue/pause/{job_id}` | Pause an active download while preserving partial `.part` progress |
| `POST` | `/api/queue/resume/{job_id}` | Requeue and resume a paused transfer |
| `POST` | `/api/queue/cancel/{job_id}` | Terminate and cancel an active or queued job |
| `POST` | `/api/queue/retry/{job_id}` | Reset and requeue a failed or cancelled job |
| `POST` | `/api/queue/clear` | Clear finished transfers from queue memory and disk |
| `GET` | `/api/files` | List downloaded media with category, size, and companion metadata |
| `GET` | `/api/categories` | List collection categories discovered across subfolders |
| `GET` / `HEAD` | `/api/files/stream/{path}` | HTTP 206 byte-range stream (supports live `.part` files) |
| `GET` | `/api/files/download/{path}` | Direct file download |
| `GET` | `/api/files/subtitle` | List all companion `.vtt` subtitle tracks and primary `subtitle_url` |
| `POST` | `/api/files/subtitle/upload` | Upload `.srt`/`.vtt`/`.ass`/`.ssa` (auto-converted to WebVTT) with optional label |
| `DELETE` | `/api/files/subtitle` | Delete a specific companion subtitle track (`subtitle_file`) |
| `POST` | `/api/files/subtitle/shift` | Permanently shift and/or FPS-scale a `.vtt` track atomically (optional `subtitle_file`) |
| `POST` | `/api/files/subtitle/autosync` | Analyze audio speech onsets with FFmpeg to suggest a subtitle timing offset (optional `subtitle_file`) |
| `POST` | `/api/files/repair` | Strip disguised headers, fix codecs/audio priority, and apply `+faststart` |
| `DELETE` | `/api/files` | Delete a file with stem-matched companion thumbnails and subtitles |
| `GET` | `/api/cookies` | Inspect cookie vault status, domain counts, and detected platforms |
| `POST` | `/api/cookies/text` | Save or smart-merge raw Netscape cookie text |
| `POST` | `/api/cookies/upload` | Upload and merge/overwrite a Netscape `cookies.txt` file |
| `DELETE` | `/api/cookies` | Wipe stored session cookies |
| `GET` | `/api/storage` | Disk capacity and Viddor storage breakdown |
| `POST` | `/api/storage/cleanup` | Purge incomplete fragments and orphaned thumbnails |
| `POST` | `/api/system/update-ytdlp` | Upgrade `yt-dlp` in place with terminal output |
| `GET` | `/api/health` | Lightweight health check endpoint |
| `WS` | `/ws/status` | Real-time queue telemetry stream |
| `WS` | `/ws/terminal` | Real-time raw worker console stream |

</details>

---

## Contributing & Security

- Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, conventions, and PR checks.
- For vulnerability reporting and safe self-hosting guidelines (do not expose port `8080` unauthenticated to the public internet), see [SECURITY.md](SECURITY.md).

## License

Licensed under the [MIT License](LICENSE). Built by [Hao-Tec](https://github.com/Hao-Tec).
