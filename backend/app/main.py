import asyncio
import os
import sys
import mimetypes
from datetime import datetime
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, Response, UploadFile, File, Form, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import DOWNLOAD_DIR, PORT, HOST, COOKIES_FILE
from .models import DownloadRequest, InspectRequest, InspectResponse, MediaFormatInfo
from .downloader import manager, sanitize_media_container, extract_embedded_media_url
from .storage import get_storage_info, list_downloaded_files, delete_downloaded_file, cleanup_trash_files, format_bytes
from .cookies import get_cookies_status, save_cookies_text, delete_cookies

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    await manager.start()
    yield
    # Shutdown
    await manager.stop()

app = FastAPI(
    title="Viddor - Universal Video Downloader",
    description="Advanced Dockerized Video Downloader with Real-time Terminal, Queue Management, and In-browser Playback",
    version="2.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------- API: Downloader & Queue ----------------

def _inspect_sync(url: str, cookies_enabled: bool, player_client: str = "default") -> dict:
    if url.startswith("magnet:?"):
        from urllib.parse import parse_qs, urlparse, unquote
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        dn_list = qs.get("dn", [])
        title = unquote(dn_list[0]).replace("+", " ") if dn_list else "BitTorrent Magnet Stream"
        xt_list = qs.get("xt", ["urn:btih:unknown"])
        xt = xt_list[0].replace("urn:btih:", "")
        return {
            "id": xt,
            "title": title,
            "uploader": "BitTorrent Swarm",
            "channel": "P2P Network",
            "extractor_key": "BitTorrent",
            "description": f"BitTorrent magnet stream: {xt}",
            "formats": [{
                "format_id": "torrent",
                "ext": "media",
                "format_note": "P2P Torrent Swarm via aria2c",
                "vcodec": "source",
                "acodec": "source"
            }]
        }

    import yt_dlp
    ydl_opts = {
        'skip_download': True,
        'quiet': True,
        'no_warnings': True,
        'extract_flat': False,
        'socket_timeout': 15,
        'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36',
    }
    if cookies_enabled and COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0:
        ydl_opts['cookiefile'] = str(COOKIES_FILE)
    
    if player_client and player_client != "default":
        clients = [c.strip() for c in player_client.split(",") if c.strip()]
        ydl_opts['extractor_args'] = {'youtube': {'player_client': clients}}
    else:
        ydl_opts['extractor_args'] = {'youtube': {'player_client': ['android', 'web']}}

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(url, download=False)

@app.post("/api/download")
async def start_download(req: DownloadRequest):
    if not req.urls:
        raise HTTPException(status_code=400, detail="No URLs provided")
    job_ids = await manager.add_jobs(req)
    return {"success": True, "job_ids": job_ids, "count": len(job_ids)}

@app.post("/api/inspect", response_model=InspectResponse)
async def inspect_url(req: InspectRequest):
    target_url = req.url.strip() if req.url else ""
    if not target_url:
        raise HTTPException(status_code=400, detail="No URL provided for inspection")
    
    info = None
    try:
        info = await asyncio.to_thread(_inspect_sync, target_url, req.cookies_enabled, req.player_client or "default")
    except Exception as e:
        err_msg = str(e)
        # Attempt embed scraping if yt-dlp reports unsupported URL
        if "Unsupported URL" in err_msg:
            scraped = await extract_embedded_media_url(target_url)
            if scraped and scraped.get("url"):
                try:
                    info = await asyncio.to_thread(_inspect_sync, scraped["url"], req.cookies_enabled, req.player_client or "default")
                except Exception:
                    pass
            if not info:
                err_msg = (
                    "Unsupported web page. For client-side embedded video players (like Vidcore or Streamflix), "
                    "open browser DevTools -> Network, filter by '.m3u8' or '.mp4', and paste that direct stream URL "
                    "with this page as the Custom Referer."
                )

        if not info:
            if "HTTP Error 429" in err_msg:
                err_msg = "Platform rate limit reached (HTTP 429). Please wait or update cookies."
            elif "Sign in to confirm" in err_msg:
                err_msg = "Site authentication required. Please save active session cookies in the Cookies tab."
            raise HTTPException(status_code=400, detail=f"Inspection failed: {err_msg}")
    
    if not info:
        raise HTTPException(status_code=404, detail="No stream or metadata could be extracted")

    duration = info.get("duration")
    duration_str = info.get("duration_string")
    if not duration_str and duration:
        m, s = divmod(int(duration), 60)
        h, m = divmod(m, 60)
        duration_str = f"{h:d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"

    raw_formats = info.get("formats", []) or []
    clean_formats = []
    seen_res = set()

    for f in reversed(raw_formats):
        fid = str(f.get("format_id", ""))
        ext = f.get("ext", "mp4")
        height = f.get("height")
        width = f.get("width")
        res = f"{width}x{height}" if width and height else (f"{height}p" if height else f.get("format_note", "audio"))
        vcodec = f.get("vcodec", "none")
        acodec = f.get("acodec", "none")
        fps = f.get("fps")
        tbr = f.get("tbr")
        note = f.get("format_note") or f.get("resolution") or ""

        fsize = f.get("filesize") or f.get("filesize_approx")
        fsize_str = format_bytes(fsize) if fsize else None

        key = (height, ext) if height else (ext, acodec)
        if key not in seen_res:
            seen_res.add(key)
            clean_formats.append(MediaFormatInfo(
                format_id=fid,
                ext=ext,
                resolution=str(res),
                vcodec=str(vcodec) if vcodec != "none" else None,
                acodec=str(acodec) if acodec != "none" else None,
                filesize_str=fsize_str,
                fps=float(fps) if fps else None,
                tbr=float(tbr) if tbr else None,
                note=str(note) if note else None
            ))

    return InspectResponse(
        id=str(info.get("id", "")),
        url=req.url.strip(),
        title=str(info.get("title", "Unknown Title")),
        uploader=info.get("uploader") or info.get("creator") or info.get("channel"),
        channel=info.get("channel"),
        duration=duration,
        duration_str=duration_str,
        thumbnail=info.get("thumbnail"),
        description=(info.get("description") or "")[:280],
        extractor=info.get("extractor_key") or info.get("extractor"),
        is_playlist=info.get("_type") == "playlist",
        playlist_count=len(info.get("entries", [])) if info.get("_type") == "playlist" else None,
        formats=clean_formats[:20]
    )

@app.get("/api/queue")
async def get_queue():
    jobs = [job.model_dump() for job in manager.jobs.values()]
    return {"jobs": jobs}

@app.post("/api/queue/cancel/{job_id}")
async def cancel_job(job_id: str):
    success = await manager.cancel_job(job_id)
    return {"success": success}

@app.post("/api/queue/pause/{job_id}")
async def pause_job(job_id: str):
    success = await manager.pause_job(job_id)
    return {"success": success}

@app.post("/api/queue/resume/{job_id}")
async def resume_job(job_id: str):
    success = await manager.resume_job(job_id)
    return {"success": success}

@app.post("/api/queue/retry/{job_id}")
async def retry_job(job_id: str):
    success = await manager.retry_job(job_id)
    return {"success": success}

@app.post("/api/queue/clear")
async def clear_queue():
    await manager.clear_completed()
    return {"success": True}

@app.post("/api/terminal/clear")
async def clear_terminal():
    manager.clear_logs()
    return {"success": True}

# ---------------- API: Storage & Files ----------------

@app.get("/api/storage")
async def get_storage():
    return get_storage_info()

@app.post("/api/storage/cleanup")
async def cleanup_storage():
    result = cleanup_trash_files()
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Storage] Cleaned up {result['deleted_count']} trash file(s), freed {result['deleted_size_str']}.")
    return result

@app.get("/api/files")
async def get_files():
    files = list_downloaded_files()
    return {"files": [f.model_dump() for f in files]}

@app.get("/api/categories")
async def get_categories():
    files = list_downloaded_files()
    cats = sorted(list({f.category for f in files if f.category}))
    return {"categories": cats}

@app.delete("/api/files")
async def delete_file(path: str):
    success = delete_downloaded_file(path)
    if not success:
        raise HTTPException(status_code=404, detail="File could not be found or deleted")
    return {"success": True}

# Range-supporting video streaming endpoint for instant HTML5 scrubbing & live preview
@app.api_route("/api/files/stream/{file_path:path}", methods=["GET", "HEAD"])
async def stream_file(file_path: str, request: Request):
    target = (DOWNLOAD_DIR / file_path).resolve()
    
    # If the target file doesn't exist, check if an in-progress .part file exists for live preview
    if not target.exists() or not target.is_file():
        part_target = Path(str(target) + ".part")
        if part_target.exists() and part_target.is_file():
            target = part_target
        else:
            raise HTTPException(status_code=404, detail="Media file not found")

    if not str(target).startswith(str(DOWNLOAD_DIR.resolve())):
        raise HTTPException(status_code=403, detail="Access denied")

    file_size = target.stat().st_size
    range_header = request.headers.get("range")
    
    # Guess mime type based on actual extension or base video format
    base_name = target.name[:-5] if target.name.endswith(".part") else target.name
    content_type, _ = mimetypes.guess_type(base_name)
    if not content_type:
        content_type = "video/mp4"

    if request.method == "HEAD":
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
            "Content-Type": content_type,
        }
        return Response(status_code=200, headers=headers)

    if range_header:
        # Format: bytes=start-end
        range_match = range_header.replace("bytes=", "").split("-")
        start = int(range_match[0]) if range_match[0] else 0
        end = int(range_match[1]) if len(range_match) > 1 and range_match[1] else file_size - 1
        end = min(end, file_size - 1)
        content_length = end - start + 1

        def iterfile():
            with open(target, mode="rb") as f:
                f.seek(start)
                remaining = content_length
                chunk_size = 1024 * 512  # 512 KB chunk
                while remaining > 0:
                    read_bytes = min(remaining, chunk_size)
                    data = f.read(read_bytes)
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Type": content_type,
        }
        return StreamingResponse(iterfile(), status_code=206, headers=headers)

    return FileResponse(target, media_type=content_type, headers={"Accept-Ranges": "bytes"})

# Repair endpoint to strip disguised CDN headers and fix browser playback
@app.post("/api/files/repair")
async def repair_file(path: str):
    target = (DOWNLOAD_DIR / path).resolve()
    if not str(target).startswith(str(DOWNLOAD_DIR.resolve())) or not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    
    repaired = sanitize_media_container(target)
    if repaired:
        await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Media] Repaired and optimized '{target.name}' for browser playback.")
        return {"success": True, "message": "File repaired and optimized for web playback"}
    return {"success": False, "message": "No repairs needed or file could not be remuxed"}

# Direct browser download endpoint
@app.get("/api/files/download/{file_path:path}")
async def download_file_browser(file_path: str):
    target = (DOWNLOAD_DIR / file_path).resolve()
    if not str(target).startswith(str(DOWNLOAD_DIR.resolve())) or not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    
    return FileResponse(
        path=target,
        filename=target.name,
        media_type="application/octet-stream"
    )

# Raw files endpoint (thumbnails, etc.)
@app.get("/api/files/raw/{file_path:path}")
async def get_raw_file(file_path: str):
    target = (DOWNLOAD_DIR / file_path).resolve()
    if not str(target).startswith(str(DOWNLOAD_DIR.resolve())) or not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target)

# ---------------- API: Cookies Management ----------------

@app.get("/api/cookies")
async def get_cookies():
    return get_cookies_status()

@app.post("/api/cookies/text")
async def save_cookies_from_text(payload: dict):
    text = payload.get("text", "")
    merge = bool(payload.get("merge", True))
    status = save_cookies_text(text, merge=merge)
    action_word = "Merged" if merge else "Updated"
    domain_str = f"{status.domains_count} {'domain' if status.domains_count == 1 else 'domains'}"
    services_str = ", ".join(status.detected_services) if status.detected_services else domain_str
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Cookies] {action_word} cookies ({services_str}, {status.size_bytes} bytes)")
    return status

@app.post("/api/cookies/upload")
async def upload_cookies_file(file: UploadFile = File(...), merge: bool = Form(True)):
    content = await file.read()
    text = content.decode("utf-8", errors="ignore")
    status = save_cookies_text(text, merge=merge)
    action_word = "Merged" if merge else "Uploaded"
    domain_str = f"{status.domains_count} {'domain' if status.domains_count == 1 else 'domains'}"
    services_str = ", ".join(status.detected_services) if status.detected_services else domain_str
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Cookies] {action_word} cookies: {file.filename} ({services_str}, {status.size_bytes} bytes)")
    return status

@app.delete("/api/cookies")
async def remove_cookies():
    success = delete_cookies()
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Cookies] Cookies cleared.")
    return {"success": success}

# ---------------- API: System / yt-dlp Update ----------------

@app.post("/api/system/update-ytdlp")
async def update_ytdlp():
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [System] Checking and updating yt-dlp to latest version...")
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT
        )
        stdout, _ = await proc.communicate()
        log_output = stdout.decode('utf-8', errors='replace')
        for line in log_output.splitlines():
            await manager.broadcast_log(f"[Pip] {line}")
        return {"success": proc.returncode == 0, "output": log_output}
    except Exception as e:
        await manager.broadcast_log(f"[System Error] {str(e)}")
        return {"success": False, "error": str(e)}

# ---------------- WebSockets ----------------

@app.websocket("/ws/terminal")
async def websocket_terminal(websocket: WebSocket):
    await websocket.accept()
    q = manager.subscribe_terminal()
    try:
        # On reload/reconnect, send clean active status rather than replaying ancient dead job logs
        active_jobs = [j for j in manager.jobs.values() if j.status in ("downloading", "merging")]
        if active_jobs:
            for aj in active_jobs:
                await websocket.send_text(f"[Viddor Active Task] Job #{aj.id}: {aj.progress:.1f}% of {aj.total_bytes_str} at {aj.speed} (ETA: {aj.eta})")
        # Only send recent active logs (last 10 lines)
        for line in manager.recent_logs[-10:]:
            await websocket.send_text(line)
        
        while True:
            line = await q.get()
            await websocket.send_text(line)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        manager.unsubscribe_terminal(q)

@app.websocket("/ws/status")
async def websocket_status(websocket: WebSocket):
    await websocket.accept()
    q = manager.subscribe_status()
    try:
        # Send initial state
        jobs_data = [job.model_dump() for job in manager.jobs.values()]
        import json
        await websocket.send_text(json.dumps({"type": "queue_update", "jobs": jobs_data}))
        
        while True:
            msg = await q.get()
            await websocket.send_text(msg)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        manager.unsubscribe_status(q)

# ---------------- Static Frontend Mount ----------------

FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
