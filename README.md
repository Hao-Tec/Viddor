# Viddor

[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](LICENSE)
[![CI](https://github.com/Hao-Tec/Viddor/actions/workflows/ci.yml/badge.svg?style=flat-square)](https://github.com/Hao-Tec/Viddor/actions/workflows/ci.yml)
[![Docker Publish](https://github.com/Hao-Tec/Viddor/actions/workflows/docker-publish.yml/badge.svg?style=flat-square)](https://github.com/Hao-Tec/Viddor/actions/workflows/docker-publish.yml)
[![Release](https://img.shields.io/github/v/release/Hao-Tec/Viddor?style=flat-square&color=10b981)](https://github.com/Hao-Tec/Viddor/releases)
[![Stars](https://img.shields.io/github/stars/Hao-Tec/Viddor?style=flat-square&color=10b981)](https://github.com/Hao-Tec/Viddor/stargazers)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776ab?style=flat-square)](https://www.python.org/)
[![Docker](https://img.shields.io/badge/Docker-amd64%20%7C%20arm64-2496ed?style=flat-square)](https://github.com/Hao-Tec/Viddor/pkgs/container/viddor)

Self-hosted video & audio downloader, HLS/m3u8 stream fixer, and built-in web media player in one Docker container — powered by **FastAPI**, **yt-dlp**, **aria2c**, and **FFmpeg**.

Paste a link (YouTube, TikTok, Instagram, course platforms, raw `.m3u8`/`.mp4`, or `magnet:` torrent), get a browser-playable file with subtitles and clean English audio — no cloud apps, no ads, no external CDNs.

![Viddor Universal Downloader](docs/screenshots/downloader.png)

---

## Why Viddor?

Most `yt-dlp` web UIs are thin subprocess wrappers that fail the moment a real stream gets messy. Viddor fixes the problems people actually run into:

| Real-World Problem | Ordinary `yt-dlp` Wrapper | Viddor |
| :--- | :--- | :--- |
| **Slow single-stream downloads** | 1 HTTP connection | 16-connection `aria2c` Turbo Mode + live speed/ETA parsing |
| **Embedded iframe players & HLS `.m3u8` + `.vtt`** | "Unsupported URL" | Cross-origin userscript sniffer (`v1.3.6`) captures master playlists & real subtitles in 1 click (ignores `thumbs.vtt`) |
| **Disguised PNG-prefixed MPEG-TS / fragmented MP4s** | Won't play or seek in browsers | Automatic container sanitization, fMP4 detection, and MP4 `+faststart` remuxing |
| **Wrong default audio / silent AC3/DTS in Chrome** | Manual FFmpeg commands | Auto-promotes English to Track 0 Default and transcodes non-web audio to AAC (`-c:v copy`) |
| **HEVC / H.265 black screen on desktop browsers** | Broken playback | Prefers H.264 on download + 1-click **Repair for Web** transcoder in the player |
| **Uploading new cookies wipes old logins** | Overwrites `cookies.txt` | Smart RFC 6265 `(domain, path, name)` Cookie Vault merger for 20+ platforms |
| **Container restart mid-download** | Lost queue & corrupt files | Atomic `queue.json` persistence with `.part` resume and live HTTP 206 preview playback |
| **External CDN scripts / tracking** | Breaks offline / phones home | 100% self-contained UI (`frontend/vendor/`), zero external requests |

---

## Quick Start (60 Seconds)

Run Viddor using the prebuilt multi-arch image (`linux/amd64` and `linux/arm64`) — no cloning or building required:

```bash
docker run -d \
  --name viddor \
  --restart unless-stopped \
  -p 8080:8080 \
  -v $(pwd)/downloads:/downloads \
  -v $(pwd)/data:/app/data \
  ghcr.io/hao-tec/viddor:latest
```

Or use `docker-compose.yml`:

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

```bash
docker compose up -d
```

Open **[http://localhost:8080](http://localhost:8080)**.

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

## Core Features

### Downloading & Extraction
- **1,000+ supported sites** via `yt-dlp` (with Deno EJS challenge solver and `curl_cffi` TLS impersonation).
- **16-connection Turbo Mode** via `aria2c` for direct HTTP/HTTPS downloads and BitTorrent/magnet links (`magnet:?xt=urn:btih:...`).
- **Pre-download Stream Inspector (`POST /api/inspect`)**: Preview title, duration, thumbnail, and available formats before queueing.
- **Batch Mode & Playlist Control**: Paste multiple URLs at once; playlist downloads are opt-in so `&list=` parameters don't accidentally grab 200 videos.
- **Timestamp Clip Slicer**: Download exact segments (`HH:MM:SS`–`HH:MM:SS`) without pulling the entire file.
- **SponsorBlock & Chapters**: Optional sponsor/intro removal and embedded chapter markers.
- **Companion Subtitles**: Auto-fetch external `.vtt`/`.srt` tracks alongside direct HLS/MP4 streams.
- **Browser Sniffer Userscript (`viddor-sniffer.user.js` v1.3.6)**: Detects master `.m3u8`/`.mpd`/`.mkv`/`.mp4` streams and real subtitles inside nested cross-origin iframes (Tampermonkey / Violentmonkey). Also includes a zero-extension bookmarklet.
- **Smart Cookie Vault**: Import or paste Netscape cookies; merges by `(domain, path, name)` so updating one site never wipes another.

### Queue, Playback & Storage
- **Real-time WebSocket UI**: Live progress bars, speeds, ETAs (`/ws/status`), and raw worker console output (`/ws/terminal`).
- **Fast Pause / Cancel**: Process-group termination (`killpg`) frees bandwidth immediately while preserving `.part` files for resume.
- **In-Browser HTML5 Player**: HTTP 206 byte-range seeking (works on live `.part` files while downloading), WebVTT/SRT CC toggle, speed controls, PiP, theater mode, keyboard shortcuts, and audio-only detection.
- **Auto-Repair for Web**: 1-click container sanitization, `+faststart`, English audio prioritization, and HEVC→H.264/AAC conversion.
- **Action-Frame Thumbnail Regenerator**: Click the camera icon to cycle to crisp video frames (golden-ratio Weyl sequence with fast keyframe seeking).
- **Collections & Disk Telemetry**: Route downloads into folders, move files cleanly, and sweep orphaned `.part`/`.ytdl`/thumbnail artifacts in one click.
- **In-App `yt-dlp` Updater**: Upgrade `yt-dlp` from the navbar button with live terminal output.

---

## Build from Source & Bare-Metal Setup

### Docker Compose (Build Locally)

**Windows:** `start.bat` · **Linux / macOS:** `chmod +x start.sh && ./start.sh`

Or manually:
```bash
git clone https://github.com/Hao-Tec/Viddor.git
cd Viddor
docker compose up -d --build
```

### Bare-Metal (Python 3.11+, FFmpeg, optional `aria2c`)
```bash
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --host 0.0.0.0 --port 8080 --reload
```

---

## Configuration

| Variable | Docker Default | Local Default | Description |
| :--- | :--- | :--- | :--- |
| `PORT` | `8080` | `8080` | HTTP and WebSocket bind port |
| `HOST` | `0.0.0.0` | `0.0.0.0` | Network interface address |
| `MAX_CONCURRENT` | `3` | `3` | Maximum simultaneous download workers |
| `DOWNLOAD_DIR` | `/downloads` | `./downloads` | Storage path for downloaded media |
| `DATA_DIR` | `/app/data` | `./data` | Persistent path for `queue.json` and `cookies.txt` |

---

## Architecture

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

### Project Layout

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
├── .github/
│   ├── ISSUE_TEMPLATE/
│   ├── PULL_REQUEST_TEMPLATE.md
│   └── workflows/           # CI syntax/build checks & GHCR multi-arch publishing
├── docs/screenshots/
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
