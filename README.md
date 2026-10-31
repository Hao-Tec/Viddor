# Viddor - Universal Video Downloader

Viddor is a high-performance, containerized universal media downloader built with **FastAPI**, **yt-dlp**, **FFmpeg**, and a clean SaaS dashboard. It lets you download high-quality videos and audio from YouTube, TikTok, Instagram, Twitter/X, Vimeo, Twitch, and over 1,000 other websites without corruption or quality loss.

---

## Features

- **Universal Single & Batch Downloader**: Download individual links or toggle **Batch Mode** to enqueue multiple links simultaneously.
- **Playlist Control**: Toggle **Download Entire Playlist**. When unchecked, only the specific video will be downloaded even if the URL contains a playlist ID (`&list=...`).
- **Dynamic Format Validation**: Automatically adapts container formats based on selected quality:
  - Video qualities (Best, 4K, 1440p, 1080p, 720p, 480p) adapt to MP4, MKV, WebM.
  - Audio presets (MP3, M4A) adapt to MP3, M4A, FLAC, WAV, OPUS without mismatched stream merger flags.
- **YouTube Anti-Bot & Private Video Support**:
  - Full **Netscape Cookies** integration (paste directly or upload `cookies.txt`) to download **private videos, member-only videos, and age-restricted content**.
  - Configurable extractor clients (`android`, `ios`, `web`) to bypass Google/YouTube human verification, bot blocks, and JS challenges.
- **Live Terminal in Green Text**:
  - Console window at the bottom of the main page displaying live real-time yt-dlp output in neon green text.
  - Supports auto-scroll lock, copy logs, and clear output.
- **Modern UI & Theme Toggle**:
  - Theme toggle supporting both Dark Mode and Light Mode with instant persistence.
  - Clean solid surfaces (no excessive glassmorphism blur) and crisp SVG icons.
  - Custom in-app confirmation dialogs and toast notifications replacing browser `alert()` and `confirm()` popups.
- **Downloads / Media Library**:
  - View all your downloaded media with thumbnail cards, file sizes, format badges, and dates.
  - **In-Browser Video Player**: Click any video to play and scrub instantly with HTTP Range streaming support.
  - **Direct Browser Download Button**: Download files straight onto your device from the browser without having to dig through your computer's folders.
- **Real-Time Queue & Progress**:
  - Live progress bars, transfer speeds (MB/s), ETA timers, and stage badges (*Queued, Downloading, Merging, Completed*).
  - Cancel, Retry, and Clear controls.
- **Storage & System Analytics**:
  - Visual disk storage gauge displaying total capacity, space consumed by Viddor media, and free space left.
- **One-Click Core Engine Updater**:
  - Update `yt-dlp` directly from the dashboard to instantly counter any new algorithm changes by video platforms.

---

## Quick Start with Docker

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows / macOS / Linux)

### 1. Launch with One Command
On Windows, simply run:
```bat
start.bat
```

Or run using Docker Compose in your terminal:
```bash
docker compose up -d --build
```

### 2. Access the Application
Open your web browser and navigate to:
```
http://localhost:8080
```

All downloaded videos and audio will be saved to your local `./downloads` folder and will also appear immediately in the web UI.

---

## How to Import YouTube Cookies (For Private & Member Videos)

To download private videos, channel memberships, or age-restricted content:
1. Install a browser extension such as **"Get cookies.txt LOCALLY"** on Chrome or Firefox.
2. Go to **YouTube.com** and make sure you are logged in.
3. Open the extension and export/copy your cookies in **Netscape** format.
4. In the Viddor top navigation bar, click **"YouTube Cookies"**.
5. Paste the text into the box (or upload your `cookies.txt` file) and click **"Save Cookies"**.
6. The indicator will turn green (`YouTube Ready`), and Viddor will now download all restricted or private videos automatically.

---

## Configuration & Environment Variables

You can adjust these in `docker-compose.yml`:
| Variable | Default | Description |
|---|---|---|
| `PORT` | `8080` | Web server port |
| `MAX_CONCURRENT` | `3` | Max concurrent active video downloads |
| `DOWNLOAD_DIR` | `/downloads` | Container target directory |
| `DATA_DIR` | `/app/data` | Container data directory (cookies, etc.) |

---

## Local Development (Without Docker)

If you have Python 3.10+ and `ffmpeg` installed locally:
```bash
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --host 0.0.0.0 --port 8080 --reload
```
