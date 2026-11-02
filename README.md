# Viddor

Self-hosted media acquisition, stream sanitization, and playback server built on **FastAPI**, **yt-dlp**, and **FFmpeg**.

Viddor provides a self-contained web control plane for downloading, remuxing, inspecting, and streaming video and audio from over 1,000 platforms — including YouTube, Bilibili, Instagram, TikTok, Twitter/X, Twitch, Vimeo, Crunchyroll, and custom HLS/MPEG-TS distribution networks. Unlike thin command-line wrappers, Viddor is engineered around the failure modes that break ordinary downloaders in practice: hotlink-protected `.m3u8` manifests, disguised MPEG-TS segments with fake image headers, multi-domain session management, and live playback of incomplete transfers.

---

## Engineering Highlights

Most web frontends for `yt-dlp` spawn a subprocess and hope the resulting file plays. Viddor addresses the underlying transport, container, and session problems directly:

- **Binary Container Sanitization & FastStart Remuxing**
  Streaming CDNs frequently prepend counterfeit `1x1` PNG headers (`\x89PNG...IEND`) ahead of raw `0x47` MPEG-TS sync bytes to defeat browser inspection and naive grabbers, yielding files that fail in HTML5 video players. Viddor inspects binary headers post-download, strips disguised preambles at the exact byte offset, remuxes streams via FFmpeg, and relocates the MP4 `moov` atom (`+faststart`) so large files scrub immediately over HTTP. An on-demand **Repair for Web** action is also exposed directly in the player toolbar.

- **Live In-Progress `.part` Streaming (HTTP 206)**
  Downloads use MPEG-TS fragment assembly (`--hls-use-mpegts`) paired with a custom `512 KB` chunked byte-range streamer (`GET`/`HEAD`, `206 Partial Content`). When a transfer is still active or paused, the streaming layer transparently resolves the underlying `.part` file, allowing users to watch and scrub media before the download finishes.

- **Anti-Hotlink & Embedded Stream Fallback**
  Protected streams behind OpenResty or Cloudflare rules that return `403 Forbidden` without a matching origin can be unlocked via per-job `Referer` and `Origin` header injection. When `yt-dlp` encounters an unsupported embed portal, Viddor automatically falls back to an asynchronous HTML media extractor that inspects `<video>`, `<source>`, and inline script manifests for direct `.m3u8`, `.mp4`, or `.mkv` URLs and requeues the job with the originating page as its referer.

- **RFC-Keyed Multi-Platform Cookie Vault**
  Browser extensions typically export cookies one tab at a time, causing naive overwrite implementations to wipe YouTube credentials the moment Bilibili or Instagram cookies are uploaded. Viddor parses Netscape cookie files (including `#HttpOnly_` directives), identifies 20+ platforms and custom domains automatically, and merges entries by RFC 6265 identity `(domain, path, name)` — refreshing expired session tokens in place while keeping all previously authenticated platforms intact.

- **Zero-CDN, Air-Gapped Interface**
  All frontend assets — including the styling engine and SVG icon set — are vendored locally inside `frontend/vendor/`. Viddor makes zero external CDN or telemetry requests, operates on isolated local networks, and executes synchronous, transition-locked dark/light theme switches without staggered repaint lag.

---

## Core Capabilities

### Extraction & Network Resiliency
- **Pre-Download Stream Inspector**: Interrogate any media URL prior to downloading (`POST /api/inspect`) to retrieve verified metadata, title, duration, uploader, channel, thumbnail, and an interactive list of available video/audio format profiles with one-click profile preselection.
- **Turbo Multi-Connection Acceleration (`aria2c`)**: Activate 16 parallel socket streams (`-x 16 -s 16 -k 1M -j 16`) for HTTP/HTTPS file transport, paired with custom real-time regex parsing for aria2 transfer speeds and progress bars.
- **Timestamp Clip Trimmer**: Extract targeted video segments (`--download-sections "*HH:MM:SS-HH:MM:SS"` with `--force-keyframes-at-cuts`) directly during ingestion, eliminating the need to download multi-gigabyte source files when only a short excerpt is needed.
- **SponsorBlock & Chapter Integration**: Strip promotional and sponsor segments automatically via the SponsorBlock API (`sponsor,selfpromo,interaction,intro,outro`) and embed original video chapters into the media container.
- **Single & Batch Ingestion**: Submit individual URLs or switch to multi-line batch mode with live URL counting and `#` comment filtering.
- **Strict Playlist Isolation**: Explicitly scopes URLs containing `&list=` parameters to the single target video unless full-playlist extraction is enabled.
- **Dynamic Quality-to-Container Matrix**: Couples resolution targets (`Best`, `2160p`, `1440p`, `1080p`, `720p`, `480p` -> `MP4`, `MKV`, `WebM`) and audio extraction (`MP3 320kbps`, `M4A`, `FLAC`, `WAV`, `OPUS`) so incompatible stream-merger flags are never emitted.
- **Bot-Challenge Mitigation**: Configurable YouTube extractor client profiles (`android`, `ios`, `web`, or hybrid `android,web`) alongside exponential retry backoff (`exp=1:20`), 30 socket/fragment retries, and 4x concurrent HLS fragment fetching.
- **Scoped Subtitle & Metadata Embedding**: Embeds English subtitles (`en,en-US,en-GB`) without triggering `HTTP 429` multi-locale rate limits, converts companion thumbnails to JPEG, and excludes live-chat replay bloat.
- **1-Click Browser Bookmarklet & Deep-Link Dispatch**: Ingest and inspect any web video from Chrome, Firefox, Edge, or Safari with a single bookmarklet click via query parameter dispatch (`/?url=...`).

### Queue Lifecycle & Live Telemetry
- **Crash-Resilient State Persistence (`data/queue.json`)**: All queue states, progress, metadata, and custom request parameters persist to disk atomically via temporary file replacement; interrupted jobs gracefully recover into a paused state on restart without losing partial `.part` bytes.
- **Bounded Async Worker Pool**: Configurable `asyncio` worker concurrency (`MAX_CONCURRENT`) managing subprocess lifecycles cleanly across container restarts.
- **Non-Destructive Pause & Resume**: Terminates active transfers cleanly on pause while preserving `.part` state on disk, resuming from the exact byte offset via `--continue`.
- **Contextual Error Diagnostics**: Replaces raw subprocess exit codes with actionable diagnosis — automatically distinguishing network offline/DNS failures, platform bot challenges, 403 anti-hotlink blocks, private video restrictions, and missing session cookies.
- **Dual WebSocket Channels**:
  - `/ws/status`: Throttled (`400ms`) JSON state broadcasts driving progress bars, transfer speeds, ETAs, and job stage badges (`queued`, `downloading`, `merging`, `paused`, `completed`, `failed`).
  - `/ws/terminal`: Unbuffered, ANSI-stripped real-time `stdout`/`stderr` stream with scroll-lock, clipboard export, and buffer clearing.

### Media Library & Storage Hygiene
- **Subfolder / Collection Routing**: Route downloads into custom collections (e.g., `Courses`, `Music`, `Lectures`, `Movies`) directly at download time, with recursive disk discovery and instant category filter pills in the Library.
- **Built-In Range Player & Direct Export**: Instant in-browser HTML5 playback with byte-range seeking, web-playback repair controls, and one-click local file download.
- **Stem-Aware Deletion**: Deleting a media file from the library automatically purges companion thumbnails, subtitle sidecars, and leftover partial fragments sharing its filename stem across root and subfolder paths.
- **Disk Telemetry & Trash Sweeper**: Real-time volume capacity breakdown (system used, Viddor media footprint, free space) paired with a one-click cleanup pass that removes orphaned thumbnails, standalone `.vtt`/`.srt` files, and incomplete `.part`/`.ytdl`/`.aria2` artifacts.
- **In-App Core Updater**: Upgrades `yt-dlp` inside the running environment directly from the UI, streaming `pip` output to the live terminal.

---

## System Architecture

```mermaid
flowchart LR
    UI["Web Control Plane (Local Assets, No CDN)"]
    API["FastAPI Application (REST + Range Streamer)"]
    WS["WebSocket Hub (/ws/status & /ws/terminal)"]
    MGR["Async Worker Pool (DownloadManager)"]
    YTDLP["yt-dlp + aria2 (Fragment & Extractor Engine)"]
    FFMPEG["FFmpeg Pipeline (Header Sanitizer + FastStart)"]
    STORE["Persistent Volumes (/downloads & /app/data)"]

    UI <-->|"REST & HTTP 206"| API
    UI <-->|"Live Telemetry"| WS
    API --> MGR
    MGR --> WS
    MGR --> YTDLP
    YTDLP --> FFMPEG
    FFMPEG --> STORE
    API -->|"Zero-Copy / Chunked Read"| STORE
```

### Repository Layout

```text
Viddor/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI routes, HTTP 206 range streamer, WebSocket endpoints
│   │   ├── downloader.py    # Async worker pool, yt-dlp builder, embed scraper, PNG/TS sanitizer
│   │   ├── cookies.py       # Netscape parser, platform detector, RFC (domain, path, name) merger
│   │   ├── storage.py       # Disk usage analytics, stem-aware file deletion, orphan cleanup
│   │   ├── models.py        # Pydantic v2 schemas for jobs, cookies, storage, and files
│   │   └── config.py        # Environment-aware path resolution (Docker vs. bare-metal)
│   └── requirements.txt     # Python runtime dependencies
├── frontend/
│   ├── index.html           # Single-page dashboard markup and modals
│   ├── css/styles.css       # Custom solid-surface theme variables and synchronous theme lock
│   ├── js/
│   │   ├── app.js           # Core controller, cookie vault UI, theme & modal orchestration
│   │   ├── queue.js         # WebSocket job state consumer and pause/resume/cancel actions
│   │   ├── library.js       # Media grid, search filter, range player, and web repair client
│   │   ├── storage.js       # Volume capacity telemetry and trash cleanup triggers
│   │   └── terminal.js      # Live WebSocket console renderer
│   └── vendor/              # Locally bundled Tailwind & Lucide engines (100% offline)
├── Dockerfile               # Python 3.11 Bookworm image with FFmpeg, aria2, and healthcheck
├── docker-compose.yml       # Production service definition and host volume mounts
├── start.bat                # One-step Windows launcher with Docker daemon verification
└── start.sh                 # One-step Linux/macOS launcher
```

---

## Deployment

### Option 1: Docker Compose (Recommended)

Requires [Docker](https://docs.docker.com/get-docker/) with Compose v2. FFmpeg, `aria2`, and all Python dependencies are pre-installed inside the container image.

**Windows:**
```bat
start.bat
```

**Linux / macOS:**
```bash
chmod +x start.sh && ./start.sh
```

**Manual Compose invocation:**
```bash
docker compose up -d --build
```

Once running, open [http://localhost:8080](http://localhost:8080) in your browser.
- Completed media files are written directly to `./downloads` on the host.
- Persistent cookie vaults and state live in `./data`.

### Option 2: Bare-Metal / Local Development

Requires **Python 3.11+** and **`ffmpeg`** available on your system `PATH` (`aria2` optional).

```bash
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --host 0.0.0.0 --port 8080 --reload
```

When executed outside Docker, Viddor automatically detects the host environment and resolves storage paths to `./downloads` and `./data` relative to the project root.

---

## Configuration

Environment variables can be customized in `docker-compose.yml` or exported in your shell:

| Variable | Default (Docker) | Default (Local) | Description |
| :--- | :--- | :--- | :--- |
| `PORT` | `8080` | `8080` | HTTP and WebSocket listening port |
| `HOST` | `0.0.0.0` | `0.0.0.0` | Network interface bind address |
| `MAX_CONCURRENT` | `3` | `3` | Maximum simultaneous active download workers |
| `DOWNLOAD_DIR` | `/downloads` | `./downloads` | Target directory for downloaded media |
| `DATA_DIR` | `/app/data` | `./data` | Persistent directory for `cookies.txt` and app state |

---

## Working with Protected & Authenticated Streams

### 1. Multi-Platform Session Cookies
To access private videos, subscriber-only streams, or age-gated content:
1. Log into the target site (YouTube, Bilibili, Instagram, TikTok, X, Twitch, etc.) in your browser.
2. Export cookies in **Netscape** format using a local exporter extension (e.g., *Get cookies.txt LOCALLY*).
3. Open the **Cookies** modal in the Viddor header, paste the contents or upload `cookies.txt`, and save.
4. Leave **Merge with existing cookies** enabled to accumulate sessions across multiple platforms without overwriting previously saved sites. Uncheck it (or use **Delete Cookies**) when you want a clean replacement.

### 2. Bypassing `403 Forbidden` CDN Streams
Many third-party streaming hosts serve HLS `.m3u8` manifests through OpenResty or Cloudflare edge rules that reject requests lacking the originating embed domain:
1. If pasting the webpage URL directly cannot resolve a client-side JavaScript player, open your browser's **DevTools -> Network** tab, filter by `.m3u8`, and copy the master or variant stream URL.
2. Paste the `.m3u8` URL into Viddor and set **Custom Referer** (under Advanced Options) to the embed or player origin (for example, `https://player-domain.example/`).
3. Viddor injects matching `Referer` and `Origin` headers across manifest and segment requests and automatically strips disguised binary headers upon completion.

---

## API Surface

Viddor exposes a clean JSON and WebSocket interface suitable for automation, browser userscripts, or external dashboards:

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/download` | Enqueue single or batch URLs with quality, container, client, and referer options |
| `GET` | `/api/queue` | Snapshot of all active, queued, paused, and completed jobs |
| `POST` | `/api/queue/pause/{job_id}` | Gracefully pause an active transfer while retaining `.part` progress |
| `POST` | `/api/queue/resume/{job_id}` | Requeue and resume a paused transfer from its saved byte offset |
| `POST` | `/api/queue/cancel/{job_id}` | Terminate an active or queued job |
| `POST` | `/api/queue/retry/{job_id}` | Reset and requeue a failed or cancelled job |
| `POST` | `/api/queue/clear` | Prune finished, failed, and cancelled jobs from queue state |
| `GET` | `/api/files` | List downloaded media items with size, MIME type, and thumbnail metadata |
| `GET` / `HEAD` | `/api/files/stream/{path}` | HTTP `206` byte-range stream (supports completed files and live `.part` files) |
| `GET` | `/api/files/download/{path}` | Direct `application/octet-stream` browser file download |
| `POST` | `/api/files/repair` | Strip disguised CDN headers and apply MP4 `+faststart` remuxing |
| `DELETE` | `/api/files` | Delete media file along with all stem-matched companion artifacts |
| `GET` | `/api/cookies` | Inspect active cookie vault size, domain count, and detected platforms |
| `POST` | `/api/cookies/text` | Save or smart-merge raw Netscape cookie text (`merge: true/false`) |
| `POST` | `/api/cookies/upload` | Upload and merge/overwrite a `cookies.txt` file |
| `DELETE` | `/api/cookies` | Wipe stored authentication cookies |
| `GET` | `/api/storage` | Volume capacity, used space, and Viddor media footprint metrics |
| `POST` | `/api/storage/cleanup` | Purge incomplete fragments, leftover subtitles, and orphaned thumbnails |
| `POST` | `/api/system/update-ytdlp` | Upgrade `yt-dlp` in place and stream upgrade logs |
| `WS` | `/ws/status` | Real-time queue and progress event stream |
| `WS` | `/ws/terminal` | Real-time worker and `yt-dlp` console output stream |

---

## Author

Designed and engineered by **[THE TECHMASTER](https://github.com/Hao-Tec)**.
