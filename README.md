# Viddor

[![License: MIT](https://img.shields.io/badge/License-MIT-emerald.svg)](LICENSE)
[![CI](https://github.com/Hao-Tec/Viddor/actions/workflows/ci.yml/badge.svg)](https://github.com/Hao-Tec/Viddor/actions/workflows/ci.yml)
[![Docker Publish](https://github.com/Hao-Tec/Viddor/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/Hao-Tec/Viddor/actions/workflows/docker-publish.yml)
[![Release](https://img.shields.io/github/v/release/Hao-Tec/Viddor?color=10b981)](https://github.com/Hao-Tec/Viddor/releases)
[![Stars](https://img.shields.io/github/stars/Hao-Tec/Viddor?style=flat&color=10b981)](https://github.com/Hao-Tec/Viddor/stargazers)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776ab.svg)](https://www.python.org/)
[![Docker](https://img.shields.io/badge/Docker-amd64%20%7C%20arm64-2496ed.svg)](https://github.com/Hao-Tec/Viddor/pkgs/container/viddor)

Autonomous personal media acquisition, stream sanitization, and playback engine built on **FastAPI**, **yt-dlp**, **aria2**, and **FFmpeg**.

![Viddor Universal Downloader](docs/screenshots/downloader.png)

## Quick Start (Prebuilt Docker Image)

Run Viddor in seconds using the prebuilt multi-arch image (`linux/amd64` and `linux/arm64`) from GitHub Container Registry — no cloning or building required:

```bash
docker run -d \
  --name viddor \
  --restart unless-stopped \
  -p 8080:8080 \
  -v $(pwd)/downloads:/downloads \
  -v $(pwd)/data:/app/data \
  ghcr.io/hao-tec/viddor:latest
```

Or drop this into a `docker-compose.yml` file and run `docker compose up -d`:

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

Open **[http://localhost:8080](http://localhost:8080)** in your browser.

---

## Screenshots

| Downloaded Media Library | In-Browser HTML5 Player |
| :---: | :---: |
| ![Downloaded Media Library](docs/screenshots/library.png) | ![In-Browser HTML5 Player](docs/screenshots/player.png) |

| Queue & Live Transfers | Browser Stream Sniffer & Bookmarklet |
| :---: | :---: |
| ![Queue & Live Transfers](docs/screenshots/queue.png) | ![Browser Stream Sniffer & Bookmarklet](docs/screenshots/sniffer.png) |

| Storage Analytics |
| :---: |
| ![Storage Analytics](docs/screenshots/storage.png) |

---

> *"I don't wait for third-party cloud tools to get fixed, and I don't pay subscription fees for fragile web wrappers that harvest data and choke on the first encrypted manifest. I build what I need, engineered for my own convenience, maximum performance, and complete self-reliance."*  
> — **THE TECHMASTER**

Viddor is a self-contained, air-gapped web control plane engineered for high-throughput media extraction, format remuxing, deep-stream inspection, and local network streaming across 1,000+ sources — including YouTube, Bilibili, Instagram, TikTok, Twitter/X, Twitch, Vimeo, educational LMS platforms, and custom HLS/MPEG-TS distribution networks.

Unlike shallow command-line wrappers or disposable ad-ridden download sites, Viddor was constructed from the ground up to solve the real transport, container, and session hurdles that break ordinary tools: bot challenges, disguised MPEG-TS packets, hotlink-protected manifests, multi-domain cookie isolation, interrupted transfers, and unplayable in-browser containers.

---

## The Philosophy: Sovereign Media Infrastructure

Modern media consumption is designed around artificial friction: platform rate limits, paywalled download utilities, tracking pixels, expiring tokens, and web services that break the moment a streaming site updates its frontend player.

Viddor rejects that ecosystem in favor of absolute personal sovereignty:

- **Zero Cloud Reliance**: Runs 100% on your own hardware (Docker or bare-metal). No remote API keys, no external CDN dependencies, no telemetry, no third-party downtime.
- **Built for Convenience**: From a 1-click browser bookmarklet to multi-line batch queuing, keyframe-accurate segment clipping, and instant in-browser playback while a file is still downloading.
- **Engineered Without Shortcuts**: Direct binary header inspection, multi-socket transport acceleration, atomic queue persistence, and RFC 6265 cookie merging. If something breaks or a CDN tries to disguise its stream, Viddor fixes it automatically at the byte level.

---

## Engineering Highlights

Most web frontends for `yt-dlp` spawn a subprocess and hope the resulting file plays. Viddor actively manages the underlying transport, container, and session pipeline:

- **16-Connection Parallel Socket Acceleration (`aria2c`)**  
  Direct HTTP/HTTPS video and audio streams are accelerated via multi-socket segmented transport (`-x 16 -s 16 -k 1M -j 16`), multiplying transfer speeds up to 10x while maintaining dedicated native pipeline handling for dynamic HLS manifests (`.m3u8`). Custom regex engines parse raw `aria2` socket output in real time to feed live transfer rates and ETAs to the WebSocket dashboard.

- **Pre-Download Stream Inspector (`POST /api/inspect`)**  
  Eliminates the guesswork of blind downloads. The integrated stream inspector extracts verified titles, duration, uploader credentials, thumbnails, and available audio/video codecs on demand without downloading the media, providing one-click format preselection directly from the UI.

- **Lossless Timestamp Clip Slicer**  
  Extracts precise video segments (`--download-sections "*HH:MM:SS-HH:MM:SS"` with `--force-keyframes-at-cuts`) directly during ingestion. You can extract a 45-second code snippet or a 2-minute conference highlight without downloading or buffering an entire 4-hour video.

- **Crash-Resilient Atomic Queue (`data/queue.json`)**  
  Every job, parameter, custom header, and progress metric is persisted to disk atomically via temporary file writes and replacement. If the container or host server restarts mid-transfer, Viddor automatically recovers interrupted jobs into a paused state on boot, inspecting disk fragments to resume without byte corruption.

- **Binary Container Sanitization & FastStart Remuxing**  
  Streaming CDNs often prepend counterfeit `1x1` PNG headers (`\x89PNG...IEND`) ahead of raw `0x47` MPEG-TS sync bytes, or deliver raw MPEG Transport Streams saved with `.mp4` extensions. HTML5 `<video>` demuxers cannot decode raw MPEG-TS containers. Viddor inspects binary headers post-download, strips disguised preambles at the exact byte offset, detects raw MPEG-TS streams, remuxes them cleanly into standard web-native MP4 containers via FFmpeg, and relocates the MP4 `moov` atom (`+faststart`) to the front of the file so multi-gigabyte files scrub immediately in web players. An on-demand **Auto-Repair for Web** action is also accessible directly inside the player modal and library cards.

- **Intelligent Dual-Audio & English Language Prioritization**  
  Many scene releases and streaming portal rips package multiple audio tracks where non-English dubs (Hindi, Russian, Spanish) are flagged as `forced` or `default` by original uploaders. Furthermore, Chromium-based browsers (Chrome, Edge, Brave) drop MP3 and AC3/DTS audio streams inside Matroska (`.mkv`) containers, resulting in unplayable silence in web players. Viddor automatically inspects audio stream metadata post-download, detects English audio tracks (`eng`, `en`), moves English to **Track 0 (Default)**, demotes foreign dubs, and converts incompatible codecs to web-standard AAC (192 kbps) using lossless video stream-copying (`-c:v copy`). Both web browsers and desktop players (VLC) play crisp English audio out of the box with zero quality loss.

- **Universal Web H.264 Prioritization & HEVC/H.265 Auto-Transcoder**  
  Standard Windows installations lack native hardware HEVC (H.265) video decoders out of the box, causing raw HEVC streams to fail or render black playback screens inside modern browsers. Viddor solves this at both the ingestion and repair stages:
  - **AVC/H.264 Preference**: During format selection, Viddor prioritizes web-standard H.264 streams (`bestvideo[vcodec^=avc1]+bestaudio`) whenever MP4 container format is requested, ensuring universally compatible playback across all desktop and mobile browsers.
  - **On-Demand HEVC Transcoding (`POST /api/files/repair`)**: The **Auto-Repair for Web** engine detects raw HEVC/H.265 video streams inside media files and transcodes them directly into universal H.264 (`-c:v libx264 -preset veryfast -crf 21 -pix_fmt yuv420p`) with `+faststart` metadata relocation, giving files 100% smooth browser playback with instant seeking.

- **Universal Stream Sniffer & Cross-Origin Frame Grabber (`viddor-sniffer.user.js` v1.3.6)**  
  Modern streaming portals (Cineby, Vidnest, Fmovies, Lookmovie, etc.) isolate their video players inside deeply nested, cross-origin iframes that standard bookmarklets cannot inspect due to browser Same-Origin Policy. Viddor includes a dedicated, zero-config Userscript for Tampermonkey and Violentmonkey (`@allFrames true`).
  - **Multi-Variant HLS Filtering**: Automatically ignores child audio manifests (`/a1.m3u8`, `/a2.m3u8`, `/a3.m3u8`) requested by player instances and prioritizes multivariant master playlists (`master.m3u8`, `playlist.m3u8`) and direct `.mkv`/`.mp4` media, guaranteeing you always download the full 1080p video with audio instead of an isolated audio track.
  - **Companion Subtitle Auto-Relay**: Automatically sniffs external `.vtt` and `.srt` caption tracks in real-time, synchronizing them across iframe boundaries to the top-level HUD via asynchronous `postMessage` relays.
  - **Tampermonkey Cross-Origin Confirmation (`@connect`)**: The first time you click "1-Click Send to Viddor", Tampermonkey displays a standard security prompt asking to access cross-origin destination `http://localhost:8080/api/download`. This is Tampermonkey's built-in sandbox safeguarding you from untrusted network requests. Simply click **"Always allow"** — Viddor only communicates with your local self-hosted instance (`localhost:8080`), transmits zero telemetry, and never accesses any external domain.

- **Sub-Millisecond In-Memory Library Caching & Zero-Lag Filtering**  
  Eliminates disk I/O bottlenecks across multi-gigabyte collections. File system walks (`os.walk`) are backed by an ultra-fast in-memory cache with immediate programmatic invalidation (`invalidate_files_cache()`) upon transfer completion, deletion, file moves, or repair. Switching tabs or reloading the Downloads view renders category folders and media cards in 0 milliseconds with real-time accuracy and zero blank-screen lag.

- **Sub-50ms Process Tree Termination (`start_new_session=True` & `killpg`)**  
  Pausing or cancelling multi-connection transfers (e.g. `aria2c` multi-socket streams) previously suffered from chunk-drain lag. Viddor spawns worker subprocesses into isolated process groups, dispatching OS-level `SIGTERM` signals directly across the entire process hierarchy. Pauses and cancellations execute in approximately 50ms, instantly freeing CPU and bandwidth.

- **In-Browser Audio-Only Track Detector**  
  When an audio-only file or standalone soundtrack is loaded in the player modal, Viddor automatically detects the absence of video frames (`videoWidth === 0 && videoHeight === 0`), dynamically displaying an animated audio player card with duration metrics and sniffer guidance instead of a confusing black box.

- **Companion Subtitle Ingestion & Cross-Frame Synchronization**  
  Direct media streams (`.m3u8`, `.mkv`, `.mp4`) frequently deliver subtitles as separate external `.vtt` or `.srt` files rather than embedded tracks. Viddor provides first-class companion subtitle ingestion: inputting or auto-sniffing subtitle URLs automatically downloads and synchronizes captions alongside the video, rendering instant CC toggles in both the in-browser web player and desktop players like VLC.

- **Multi-Scene Action-Frame Thumbnail Regenerator (Infinite Weyl Sequence)**  
  Generic thumbnail extractors often capture monotone black frames or opening distributor logos (such as studio splash bumpers). Viddor features an intelligent action-frame regenerator (accessible via the camera icon <kbd>📷</kbd>) powered by the low-discrepancy golden ratio Weyl sequence (`fraction = (cycle * 0.6180339887498949) % 1.0`). Every click cycles to a distinct action scene across the movie (focusing on high-octane 90s–1200s opening sequences) with fast keyframe seeking (`-noaccurate_seek`), producing crisp preview images in 1–3 seconds with zero disk lag.

- **Persistent Zero-Flicker Media Library & Instant Shimmer Loading**  
  The Downloaded Media Library leverages persistent client-side caching (`localStorage`) and single-flight API payloads (`GET /api/files`). When you reload or switch to the Downloads tab, existing media cards and folder category pills render in 0 milliseconds with real file counts, completely eliminating blank screen delays, zero-count flickering (`(0)`), and false "No media" empty states. Backed by smooth skeleton placeholder cards during background sync.

- **Live In-Progress `.part` Streaming (HTTP 206)**  
  Media downloads utilize MPEG-TS fragment assembly (`--hls-use-mpegts`) combined with a custom `512 KB` chunked byte-range streamer (`GET`/`HEAD`, `206 Partial Content`). When a transfer is downloading or paused, the streaming layer transparently resolves the underlying `.part` file, enabling instant in-browser scrubbing before the download concludes.

- **RFC-Keyed Multi-Platform Cookie Vault**  
  Browser extensions export cookies tab-by-tab, causing naive implementations to wipe YouTube authentication the moment Bilibili or Instagram cookies are uploaded. Viddor parses Netscape cookie databases (including `#HttpOnly_` lines), identifies 20+ platforms automatically, and merges entries by RFC 6265 identity `(domain, path, name)` — refreshing expired session tokens while preserving all other authenticated services.

- **BitTorrent & Magnet Swarm Ingestion (`aria2c`)**  
  Bridges client-server web streaming and decentralized peer-to-peer distribution. Paste magnet links (`magnet:?xt=urn:btih:...`) or `.torrent` URLs directly into the ingestion bar. Viddor parses the torrent display name (`dn`) and info hash automatically, activates DHT peer discovery (`--enable-dht=true`), streams real-time swarm telemetry, and deposits complete media files directly into your structured library.

- **Collection Routing & Library Category Pills**  
  Route downloads into dedicated subfolders (`Courses`, `Music`, `Lectures`, `Podcasts`, `Movies`) at queue time. The media library scans subdirectories recursively, automatically generating dynamic category filter pills for rapid collection management.

- **Zero-CDN, Air-Gapped Interface**  
  All frontend dependencies — including Tailwind styling, fonts, and Lucide SVG icons — are bundled locally inside `frontend/vendor/`. Viddor makes zero external requests, functions flawlessly on air-gapped local area networks, and executes synchronous, repaint-locked dark/light theme switching.

---

## Core Capabilities

### Extraction & Transport Acceleration
- **Turbo Multi-Connection Engine**: Built-in `aria2c` multi-socket acceleration with real-time throughput metrics.
- **Pre-Download Inspection**: Interrogate any media URL for metadata, duration, thumbnails, and available format resolutions before downloading.
- **Timestamp Clip Trimmer**: Keyframe-snapped segment extraction (`HH:MM:SS` or seconds).
- **SponsorBlock Integration**: Automatically remove sponsor segments, self-promos, interactions, intros, and outros via the SponsorBlock API.
- **Chapter Embedding**: Embeds original video chapter markers directly into MP4 and MKV containers.
- **Single & Batch Mode**: Ingest single links or batch paste hundreds of URLs with comment (`#`) support.
- **Strict Playlist Scoping**: Ignores accidental `&list=` URL parameters unless whole-playlist extraction is explicitly checked.
- **Dynamic Format Matrix**: Intelligently couples resolutions (`Best`, `4K`, `2K`, `1080p`, `720p`, `480p`) with target containers (`MP4`, `MKV`, `WebM`) or audio extraction (`MP3 320kbps`, `M4A`, `FLAC`, `WAV`, `OPUS`).
- **Bot Mitigation Engine**: Selectable extractor client profiles (`android`, `ios`, `web`, `android,web`) paired with exponential retry backoff (`exp=1:20`), 30 socket/fragment retries, and 4x concurrent HLS fetching.
- **Anti-Throttling Subtitles**: Scopes subtitle downloads (`en,en-US,en-GB`) to prevent platform `HTTP 429` rate limiting.
- **Companion Subtitle Ingestion**: Supports external `.vtt` and `.srt` caption links for direct `.m3u8` and `.mkv` streams.
- **Custom Title & Referer Overrides**: Overrides generic filenames (like `master` or `video`) and bypasses 403 anti-hotlink protections.
- **BitTorrent & Magnet Swarm Transport**: Direct P2P media acquisition via `aria2c` with DHT peer discovery, seed-time shutdown, and live swarm progress parsing.
- **Universal Stream Sniffer (`viddor-sniffer.user.js`)**: Real-time iframe sniffer for Tampermonkey/Violentmonkey with 1-click video + subtitle capture across all streaming platforms.
- **1-Click Browser Bookmarklet & Deep-Linking**: Send any video link directly to Viddor via `/?url=...` from any desktop or mobile browser.

### Queue Management & Diagnostics
- **Atomic Disk Recovery**: Crash-proof queue persistence via `data/queue.json`.
- **Intelligent Error Diagnostician**: Translates raw subprocess exit codes into clear, actionable advice (e.g., distinguishing between rate-limiting, network offline, 403 anti-hotlink, bot challenges, or missing cookies).
- **Non-Destructive Pause & Resume**: Terminate jobs cleanly without losing `.part` progress, resuming from the exact byte mark.
- **Dual WebSocket Streams**:
  - `/ws/status`: High-efficiency (400ms throttled) JSON broadcast feeding real-time progress bars, speeds, ETAs, and status pills.
  - `/ws/terminal`: ANSI-stripped raw `stdout`/`stderr` console output with scroll-lock and one-click log export.

### Media Library & Local Storage
- **Automated Dual-Audio & Language Prioritization**: Post-download engine automatically detects English tracks, promotes them to Track 0 Default, strips foreign default flags, and converts MP3/AC3 inside MKV to web-standard AAC without video re-encoding.
- **On-Demand Wrench (Repair & Optimize)**: 1-click repair tool in library cards that fixes unplayable video containers, fixes audio codecs, and sets English priority.
- **Camera Action-Frame Regenerator**: Captures representative video preview frames using FFmpeg's variance thumbnail filter (`thumbnail=30`), skipping intro bumper cards.
- **Collection Routing & Folders**: Organize files into folders, move files between categories, and filter via Library Category Pills.
- **Native Range Player**: In-browser HTML5 player with byte-range seeking, closed captioning, and web codec repair.
- **Stem-Aware Artifact Deletion**: Deleting a video purges companion `.jpg`, `.webp`, `.vtt`, `.srt`, and `.part` files in one click.
- **Disk Telemetry & Trash Sweeper**: Visual volume metrics with one-click cleanup of orphaned thumbnails and incomplete artifacts.
- **In-App Core Updater**: Update `yt-dlp` directly from the UI with real-time pip output in the terminal.

---

## Real-World Use Cases

| Workflow | How Viddor Solves It |
| :--- | :--- |
| **Iframe-Heavy Streaming Sites (Cineby, Vidnest, Fmovies, Lookmovie)** | Uses the built-in Universal Stream Sniffer (`viddor-sniffer.user.js`) to bypass cross-origin iframe isolation, catching hidden `.m3u8` / `.mkv` streams and companion English `.vtt` captions in 1 click. |
| **Dual-Audio & Foreign Dub Releases** | Automatically prioritizes English as Track 0 Default, strips forced Hindi/foreign dub flags, and converts non-web audio codecs to AAC so browser playback never stays silent. |
| **Offline Educational Courses** | Submits course videos into a `Courses` subfolder, embeds subtitles, skips intros, and streams lessons on mobile or laptop via local IP. |
| **Protected Streaming Portals** | Ingests `.m3u8` manifests with custom `Referer` and `Origin` headers, bypassing 403 blocks and stripping counterfeit PNG headers. |
| **High-Quality Audio Archiving** | Extracts lossless audio (`FLAC`, `WAV`) or 320kbps `MP3` with embedded metadata and artwork from YouTube, SoundCloud, or Bilibili. |
| **Long-Form Conference Slicing** | Extracts only relevant 5-minute technical demonstrations using timestamp clipping without downloading multi-gigabyte source streams. |
| **Private & Member Streams** | Imports and merges Netscape session cookies so subscriber-only, unlisted, and age-restricted videos download seamlessly. |
| **BitTorrent & Magnet Swarms** | Ingests `magnet:?xt=urn:btih:...` links and `.torrent` URLs directly via `aria2c` peer-to-peer transport with real-time swarm telemetry. |
| **Instant 1-Click Ingestion** | Click the browser bookmarklet or sniffer badge while browsing YouTube, TikTok, or streaming portals to immediately queue the stream in Viddor. |

---

## System Architecture

```mermaid
flowchart LR
    UI["Web Control Plane (Local Assets, Zero CDN)"]
    API["FastAPI Backend (REST, Range Streamer & Inspector)"]
    WS["WebSocket Hub (/ws/status & /ws/terminal)"]
    MGR["Async Download Manager (Atomic Queue Engine)"]
    ACCEL["aria2c (16x Multi-Socket Acceleration)"]
    CORE["yt-dlp (Extraction & Manifest Assembly)"]
    FFMPEG["FFmpeg Pipeline (Header Sanitizer + FastStart)"]
    STORE["Persistent Storage (/downloads & /app/data)"]

    UI <-->|"REST, Range Stream & Bookmarklet"| API
    UI <-->|"Live Telemetry & Logs"| WS
    API --> MGR
    MGR --> WS
    MGR --> ACCEL
    MGR --> CORE
    ACCEL --> CORE
    CORE --> FFMPEG
    FFMPEG --> STORE
    API -->|"Chunked Byte-Range Read (HTTP 206)"| STORE
```

### Directory Structure

```text
Viddor/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI routes, HTTP 206 streamer, inspection, WebSocket hub
│   │   ├── downloader.py    # Async worker pool, aria2 integration, queue persistence, sanitizer
│   │   ├── ytdlp_runner.py  # yt-dlp wrapper for CDN extensions, TTML safety, disguised TS prefix stripping
│   │   ├── cookies.py       # Netscape parser, platform detector, RFC (domain, path, name) merger
│   │   ├── storage.py       # Disk telemetry, category subfolder discovery, stem-aware deletion
│   │   ├── models.py        # Pydantic v2 schemas for requests, inspection, queue, and storage
│   │   └── config.py        # Path resolution (Docker vs. bare-metal environment detection)
│   └── requirements.txt     # Python backend dependencies
├── frontend/
│   ├── index.html           # Single-page control plane markup and modular modal views
│   ├── css/styles.css       # Clean solid dashboard styling and synchronized theme engine
│   ├── js/
│   │   ├── app.js           # Main coordinator, inspection drawer, bookmarklet, and theme logic
│   │   ├── queue.js         # WebSocket queue consumer, pause/resume/cancel controls
│   │   ├── library.js       # Media grid, category filter pills, HTML5 player, and web repair
│   │   ├── storage.js       # Volume telemetry rendering and trash sweeper controls
│   │   └── terminal.js      # Real-time WebSocket terminal console
│   └── vendor/              # Bundled Tailwind & Lucide icon engines (100% offline)
├── .github/
│   ├── ISSUE_TEMPLATE/      # Bug report & feature request forms
│   ├── PULL_REQUEST_TEMPLATE.md
│   └── workflows/           # CI syntax/build checks & GHCR multi-arch publishing
├── docs/
│   └── screenshots/         # README UI showcase screenshots
├── Dockerfile               # Python 3.11 Bookworm image with FFmpeg, aria2, and healthcheck
├── docker-compose.yml       # Production service configuration and persistent volume mounts
├── start.bat                # Windows launcher with Docker daemon preflight check
├── start.sh                 # Linux / macOS launcher script
├── CONTRIBUTING.md          # Contributor setup, conventions, and PR checklist
├── SECURITY.md              # Vulnerability reporting & self-hosting security guide
└── LICENSE                  # MIT License
```

---

## Deployment

### Option 1: Docker Compose (Recommended)

Requires [Docker](https://docs.docker.com/get-docker/) with Compose v2. FFmpeg, `aria2c`, and all dependencies are bundled inside the container.

**Windows:**
```bat
start.bat
```

**Linux / macOS:**
```bash
chmod +x start.sh && ./start.sh
```

**Manual Docker invocation:**
```bash
docker compose up -d --build
```

Access the dashboard at [http://localhost:8080](http://localhost:8080).
- Downloaded media is stored directly in `./downloads` on your host machine.
- Persistent cookie vaults and queue state reside in `./data`.

### Option 2: Bare-Metal / Local Development

Requires **Python 3.11+**, **`ffmpeg`**, and optionally **`aria2`** on your system `PATH`.

```bash
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --host 0.0.0.0 --port 8080 --reload
```

---

## Configuration

Environment variables can be customized in `docker-compose.yml` or exported in your shell:

| Variable | Default (Docker) | Default (Local) | Description |
| :--- | :--- | :--- | :--- |
| `PORT` | `8080` | `8080` | HTTP and WebSocket bind port |
| `HOST` | `0.0.0.0` | `0.0.0.0` | Network interface address |
| `MAX_CONCURRENT` | `3` | `3` | Maximum simultaneous download workers |
| `DOWNLOAD_DIR` | `/downloads` | `./downloads` | Storage path for downloaded media |
| `DATA_DIR` | `/app/data` | `./data` | Persistent path for `queue.json` and `cookies.txt` |

---

## API Surface

Viddor provides a comprehensive REST and WebSocket interface for programmatic automation, custom scripts, and external dashboards:

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/download` | Enqueue URLs with quality, container, turbo, clip, category, and referer settings |
| `POST` | `/api/inspect` | Extract stream metadata, duration, thumbnails, and available format profiles |
| `GET` | `/api/queue` | Snapshot of all active, queued, paused, and completed jobs |
| `POST` | `/api/queue/pause/{job_id}` | Pause an active download while preserving partial `.part` progress |
| `POST` | `/api/queue/resume/{job_id}` | Requeue and resume a paused transfer from its saved byte offset |
| `POST` | `/api/queue/cancel/{job_id}` | Terminate and cancel an active or queued job |
| `POST` | `/api/queue/retry/{job_id}` | Reset and requeue a failed or cancelled job |
| `POST` | `/api/queue/clear` | Clear completed, failed, and cancelled transfers from queue memory and disk |
| `GET` | `/api/files` | List all downloaded media with category, size, and companion metadata |
| `GET` | `/api/categories` | List all distinct collection categories discovered across subfolders |
| `GET` / `HEAD` | `/api/files/stream/{path}` | HTTP 206 range-supporting video stream (works on completed & live `.part` files) |
| `GET` | `/api/files/download/{path}` | Direct `application/octet-stream` browser download |
| `POST` | `/api/files/repair` | Strip disguised CDN image headers and apply MP4 `+faststart` remuxing |
| `DELETE` | `/api/files` | Delete a file along with all stem-matched companion thumbnails and subtitles |
| `GET` | `/api/cookies` | Inspect cookie vault status, domain counts, and detected platforms |
| `POST` | `/api/cookies/text` | Save or smart-merge raw Netscape cookie text (`merge: true/false`) |
| `POST` | `/api/cookies/upload` | Upload and merge/overwrite a Netscape `cookies.txt` file |
| `DELETE` | `/api/cookies` | Wipe stored session cookies |
| `GET` | `/api/storage` | Disk capacity, system used space, and Viddor media usage metrics |
| `POST` | `/api/storage/cleanup` | Purge incomplete `.part` fragments, leftover subtitles, and orphaned thumbnails |
| `POST` | `/api/system/update-ytdlp` | Upgrade `yt-dlp` in place and stream upgrade output to the terminal |
| `GET` | `/api/health` | Lightweight container health check endpoint |
| `WS` | `/ws/status` | Real-time queue telemetry and transfer progress stream |
| `WS` | `/ws/terminal` | Real-time raw worker console and `yt-dlp` log stream |

---

## Contributing & Security

- Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, coding conventions, and PR checks.
- Found a security issue or need guidance on exposing Viddor safely? See [SECURITY.md](SECURITY.md).

## License

Viddor is open-source software licensed under the [MIT License](LICENSE).

## Author

Designed and engineered by **[THE TECHMASTER](https://github.com/Hao-Tec)**.  
*Building autonomous, high-performance software for personal convenience, independence, and complete control.*
