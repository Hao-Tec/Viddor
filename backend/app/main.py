import asyncio
import os
import sys
import shutil
import mimetypes
import ssl
import urllib.request
from datetime import datetime
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse, unquote, quote

from fastapi import FastAPI, HTTPException, Request, Response, UploadFile, File, Form, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import DOWNLOAD_DIR, PORT, HOST, COOKIES_FILE
from .models import (
    DownloadRequest, InspectRequest, InspectResponse, MediaFormatInfo, DetectedStream,
    CategoryCreateRequest, DuplicateCheckRequest, DuplicateCheckResponse, ExistingFileInfo,
    MoveFileRequest
)
from .downloader import (
    manager, sanitize_media_container, optimize_audio_and_language_priority, extract_embedded_media_url,
    extract_page_media_streams, extract_clean_error_message, is_valid_media_target, _origin_from_url,
    inspect_mp4_integrity
)
from .storage import (
    get_storage_info, list_downloaded_files, delete_downloaded_file,
    move_downloaded_file, cleanup_trash_files, format_bytes,
    ensure_video_thumbnail, regenerate_video_thumbnail_frame, format_seconds,
    invalidate_files_cache, find_existing_web_subtitles
)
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

def _inspect_sync(
    url: str,
    cookies_enabled: bool,
    player_client: str = "default",
    custom_referer: Optional[str] = None,
    impersonate_target: Optional[str] = "chrome",
) -> dict:
    if url.startswith("magnet:?"):
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        dn_list = qs.get("dn", [])
        title = unquote(dn_list[0]).replace("+", " ") if dn_list else "BitTorrent Magnet Stream"
        xt_list = qs.get("xt", ["urn:btih:unknown"])
        xt = xt_list[0].replace("urn:btih:", "")
        return {
            "id": xt,
            "url": url,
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

    # Fast path for direct media files (.mkv, .mp4, .webm, .mov, .avi, .flv, .ts, .mp3, .m4a, etc.)
    parsed_check = urlparse(url)
    effective_ref = (custom_referer.strip() if custom_referer and custom_referer.strip() else "") or _origin_from_url(url)
    effective_origin = _origin_from_url(effective_ref) or _origin_from_url(url)

    direct_ext = Path(parsed_check.path).suffix.lower()
    media_file_exts = {'.mkv', '.mp4', '.webm', '.mov', '.avi', '.flv', '.ts', '.mp3', '.m4a', '.aac', '.flac', '.wav', '.opus', '.ogg'}
    if direct_ext in media_file_exts:
        try:
            head_headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36',
                'Accept': '*/*'
            }
            if effective_ref:
                head_headers['Referer'] = effective_ref
            if effective_origin:
                head_headers['Origin'] = effective_origin

            cl_header = None
            ctype = ""
            final_url = url
            resolved_head = False

            try:
                from curl_cffi import requests as cffi_requests
                h_resp = cffi_requests.head(
                    url,
                    headers=head_headers,
                    impersonate=impersonate_target or "chrome",
                    timeout=6,
                    verify=False,
                    allow_redirects=True,
                )
                if 200 <= h_resp.status_code < 400:
                    cl_header = h_resp.headers.get('Content-Length')
                    ctype = (h_resp.headers.get('Content-Type') or "").split(";")[0].strip().lower()
                    final_url = str(h_resp.url or url)
                    resolved_head = True
            except Exception:
                resolved_head = False

            if not resolved_head:
                head_req = urllib.request.Request(url, headers=head_headers, method='HEAD')
                head_ctx = ssl.create_default_context()
                head_ctx.check_hostname = False
                head_ctx.verify_mode = ssl.CERT_NONE
                with urllib.request.urlopen(head_req, timeout=6, context=head_ctx) as head_resp:
                    cl_header = head_resp.headers.get('Content-Length')
                    ctype = (head_resp.headers.get_content_type() or "").lower()
                    final_url = head_resp.geturl() or url

            filesize = int(cl_header) if cl_header and cl_header.isdigit() else None
            
            # Pick the cleanest readable title from original URL or redirected filename
            orig_stem = unquote(Path(parsed_check.path).stem)
            final_stem = unquote(Path(urlparse(final_url).path).stem)
            chosen_title = orig_stem if orig_stem and len(orig_stem) < 40 and not orig_stem.isalnum() else (orig_stem or final_stem or "Direct Media Stream")
            clean_ext = direct_ext.lstrip('.')

            return {
                'id': chosen_title,
                'title': chosen_title,
                'url': url,
                'ext': clean_ext,
                'filesize': filesize,
                'filesize_approx': filesize,
                'extractor': 'generic:direct',
                'extractor_key': 'DirectStream',
                'formats': [{
                    'format_id': 'direct',
                    'ext': clean_ext,
                    'filesize': filesize,
                    'format_note': f"Direct {clean_ext.upper()} file ({format_bytes(filesize) if filesize else 'Stream'})",
                    'vcodec': 'video' if not ctype.startswith('audio') else 'none',
                    'acodec': 'audio'
                }]
            }
        except Exception:
            pass  # Fallback to yt-dlp if HEAD fails

    # If YouTube URL contains both v= and &list=, strip list= so single video inspection doesn't fail on private playlist items
    clean_url = url
    if ("youtube.com" in url or "youtu.be" in url) and ("v=" in url or "youtu.be/" in url) and "&list=" in url:
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        if "v" in qs:
            qs.pop("list", None)
            qs.pop("index", None)
            clean_url = urlunparse(parsed._replace(query=urlencode(qs, doseq=True)))

    import yt_dlp
    import yt_dlp.utils._utils
    yt_dlp.utils._utils._UnsafeExtensionError.ALLOWED_EXTENSIONS = (
        yt_dlp.utils._utils._UnsafeExtensionError.ALLOWED_EXTENSIONS | {'img'}
    )
    ydl_opts = {
        'skip_download': True,
        'quiet': True,
        'no_warnings': True,
        'extract_flat': False,
        'noplaylist': True,
        'socket_timeout': 15,
        'remote_components': {'ejs:github'},
    }
    if impersonate_target:
        try:
            from yt_dlp.networking.impersonate import ImpersonateTarget
            ydl_opts['impersonate'] = ImpersonateTarget.from_str(impersonate_target)
        except Exception:
            ydl_opts['user_agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36'
    else:
        ydl_opts['user_agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36'

    if custom_referer and custom_referer.strip():
        ref = custom_referer.strip()
        origin = _origin_from_url(ref) or ref
        ydl_opts['http_headers'] = {'Referer': ref, 'Origin': origin}

    using_cookies = bool(cookies_enabled and COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0)
    if using_cookies:
        ydl_opts['cookiefile'] = str(COOKIES_FILE)
    
    if using_cookies and (not player_client or player_client in ("default", "android,web,ios")):
        # Let yt-dlp use its native cookie-compatible default clients instead of forcing android/ios
        pass
    elif player_client and player_client != "default":
        clients = [c.strip() for c in player_client.split(",") if c.strip()]
        ydl_opts['extractor_args'] = {'youtube': {'player_client': clients}}
    else:
        ydl_opts['extractor_args'] = {'youtube': {'player_client': ['android', 'web', 'ios']}}

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(clean_url, download=False)

@app.post("/api/download")
@app.post("/api/queue")
async def start_download(req: DownloadRequest):
    if not req.urls:
        raise HTTPException(status_code=400, detail="No URLs provided")
    valid_urls = [u.strip() for u in req.urls if is_valid_media_target(u)]
    if not valid_urls:
        raise HTTPException(
            status_code=400,
            detail="No valid media links provided. Please enter a valid HTTP/HTTPS streaming link or BitTorrent magnet URI."
        )
    req.urls = valid_urls
    job_ids = await manager.add_jobs(req)
    return {"success": True, "job_ids": job_ids, "count": len(job_ids)}

@app.post("/api/check-duplicate", response_model=DuplicateCheckResponse)
async def check_duplicate_download(req: DuplicateCheckRequest):
    if not req.urls:
        return DuplicateCheckResponse(has_duplicates=False, duplicates=[])
    
    valid_urls = [u.strip() for u in req.urls if is_valid_media_target(u)]
    if not valid_urls:
        return DuplicateCheckResponse(has_duplicates=False, duplicates=[])

    current_files = list_downloaded_files()
    duplicates: List[ExistingFileInfo] = []

    for target_url in valid_urls:
        
        # 1. Check if URL matches any completed job where file still exists on disk
        for job in manager.jobs.values():
            if job.url == target_url and job.status == "completed" and job.filepath:
                fp = Path(job.filepath)
                if fp.exists() and fp.is_file():
                    stat = fp.stat()
                    try:
                        rel = fp.relative_to(DOWNLOAD_DIR).as_posix()
                    except ValueError:
                        rel = fp.name
                    cat = fp.parent.name if fp.parent != DOWNLOAD_DIR else None
                    if not any(d.filepath == str(fp) for d in duplicates):
                        duplicates.append(ExistingFileInfo(
                            filename=fp.name,
                            filepath=str(fp),
                            relative_path=rel,
                            size_str=format_bytes(stat.st_size),
                            modified=datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                            category=cat,
                            original_url=target_url
                        ))
                    break

        # 2. Check if YouTube video ID is contained in existing file stems on disk
        if ("youtube.com" in target_url or "youtu.be" in target_url):
            v_id = None
            if "youtu.be/" in target_url:
                v_id = target_url.split("youtu.be/")[1].split("?")[0].split("&")[0]
            elif "v=" in target_url:
                qs = parse_qs(urlparse(target_url).query)
                v_id = qs.get("v", [None])[0]
            
            if v_id and len(v_id) >= 6:
                for file_item in current_files:
                    if f"[{v_id}]" in file_item.name or v_id in file_item.name:
                        full_p = DOWNLOAD_DIR / file_item.relative_path
                        if full_p.exists() and full_p.is_file():
                            if not any(d.filename == file_item.name for d in duplicates):
                                duplicates.append(ExistingFileInfo(
                                    filename=file_item.name,
                                    filepath=str(full_p),
                                    relative_path=file_item.relative_path,
                                    size_str=file_item.size_str,
                                    modified=file_item.modified,
                                    category=file_item.category,
                                    original_url=target_url
                                ))

    return DuplicateCheckResponse(
        has_duplicates=len(duplicates) > 0,
        duplicates=duplicates
    )

@app.post("/api/inspect", response_model=InspectResponse)
async def inspect_url(req: InspectRequest):
    target_url = req.url.strip() if req.url else ""
    if not target_url:
        raise HTTPException(status_code=400, detail="No URL provided for inspection")
    
    if not is_valid_media_target(target_url):
        raise HTTPException(
            status_code=400,
            detail="Invalid media link. Please enter a valid HTTP/HTTPS URL or BitTorrent magnet URI."
        )
    
    info = None
    detected_page_streams = []

    eff_referer = req.custom_referer.strip() if req.custom_referer and req.custom_referer.strip() else None

    # Check for multiple embedded media streams on generic web pages
    # Skip scraping if target_url is already a direct streaming manifest or media file (.m3u8, .mpd, .mp4, etc.)
    is_direct_stream = any(target_url.lower().endswith(ext) or f"{ext}?" in target_url.lower() for ext in [".m3u8", ".mpd", ".mp4", ".mkv", ".webm", ".ts"])
    if not target_url.startswith("magnet:?") and not is_direct_stream and not any(k in target_url for k in ["youtube.com", "youtu.be", "tiktok.com", "instagram.com"]):
        try:
            detected_page_streams = await extract_page_media_streams(target_url, referer=eff_referer, cookies_enabled=req.cookies_enabled)
        except Exception:
            pass

    try:
        info = await asyncio.to_thread(_inspect_sync, target_url, req.cookies_enabled, req.player_client or "default", eff_referer, "chrome")
    except Exception as e:
        raw_err = str(e)
        err_lower = raw_err.lower()

        # Self-Heal 1: Stale/rotated cookies blocking a public video -> retry without cookies & Firefox TLS profile
        has_cookies = bool(req.cookies_enabled and COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0)
        if has_cookies and "private video" not in err_lower and "members-only" not in err_lower and any(
            k in err_lower for k in ("requested format is not available", "n challenge", "only images are available", "sign in to confirm", "cookies", "403", "forbidden")
        ):
            try:
                info = await asyncio.to_thread(_inspect_sync, target_url, False, req.player_client or "default", eff_referer, "firefox")
            except Exception as e2:
                raw_err = str(e2)
                err_lower = raw_err.lower()

        # Self-Heal 2: WAF / Cloudflare / Hotlink block -> retry with Firefox TLS profile & origin Referer
        if not info and "unsupported url" not in err_lower and any(
            k in err_lower for k in ("403", "forbidden", "cloudflare", "just a moment", "captcha", "429", "too many requests", "unable to download webpage", "timed out")
        ):
            try:
                info = await asyncio.to_thread(
                    _inspect_sync,
                    target_url,
                    req.cookies_enabled,
                    req.player_client or "default",
                    eff_referer or _origin_from_url(target_url),
                    "firefox",
                )
            except Exception as e3:
                raw_err = str(e3)

        # Attempt embed scraping if yt-dlp reports unsupported URL or no video formats on generic site
        if not info and ("unsupported url" in raw_err.lower() or "no video formats" in raw_err.lower()) and detected_page_streams:
            first_stream = detected_page_streams[0]
            try:
                info = await asyncio.to_thread(
                    _inspect_sync,
                    first_stream["url"],
                    req.cookies_enabled,
                    req.player_client or "default",
                    first_stream.get("referer") or eff_referer or target_url,
                    "chrome",
                )
                if info and first_stream.get("preserve_title") and first_stream.get("title"):
                    info["title"] = first_stream["title"]
            except Exception:
                pass

        if not info and detected_page_streams:
            # Build synthetic inspection metadata from extracted page/iframe streams
            from urllib.parse import urlparse
            first_stream = detected_page_streams[0]
            stream_url = first_stream.get("url", target_url)
            ext = Path(urlparse(stream_url).path).suffix.lstrip(".").lower() or "mp4"
            info = {
                "id": "direct_stream",
                "title": first_stream.get("title") or "Direct Web Media Stream",
                "webpage_url": target_url,
                "extractor": "DirectStream",
                "extractor_key": "DirectStream",
                "duration": None,
                "duration_string": None,
                "thumbnail": None,
                "formats": [{
                    "format_id": "direct",
                    "ext": ext,
                    "format_note": f"Direct Stream ({ext.upper()})",
                    "filesize": None
                }]
            }

        if not info:
            clean_diag = extract_clean_error_message([raw_err], exit_code=1, target_url=target_url)
            raise HTTPException(status_code=400, detail={"message": clean_diag, "raw_error": raw_err})
    
    if not info:
        raise HTTPException(status_code=404, detail="No stream or metadata could be extracted")

    raw_duration = info.get("duration")
    duration = int(round(raw_duration)) if isinstance(raw_duration, (int, float)) else None
    duration_str = info.get("duration_string")
    if not duration_str and duration is not None:
        m, s = divmod(duration, 60)
        h, m = divmod(m, 60)
        duration_str = f"{h:d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"

    raw_formats = info.get("formats", []) or []
    clean_formats = []
    seen_res = set()

    for f in reversed(raw_formats):
        fid = str(f.get("format_id", ""))
        ext = str(f.get("ext", "mp4")).lower()
        height = f.get("height")
        width = f.get("width")
        vcodec = f.get("vcodec", "none")
        acodec = f.get("acodec", "none")
        note = f.get("format_note") or f.get("resolution") or ""

        # Filter out MHTML storyboards and non-media formats
        if ext in ["mhtml", "json", "none"] or "storyboard" in str(note).lower() or fid.startswith("sb"):
            continue
        if vcodec == "none" and acodec == "none":
            continue

        h_val = int(height) if height and str(height).isdigit() else (int(height) if isinstance(height, (int, float)) else None)
        res = f"{h_val}p" if h_val else (f"{width}x{height}" if width and height else f.get("format_note", "audio"))
        fps = f.get("fps")
        tbr = f.get("tbr")

        fsize = f.get("filesize") or f.get("filesize_approx")
        fsize_str = format_bytes(fsize) if fsize else None

        key = (h_val, ext) if h_val else (ext, acodec)
        if key not in seen_res:
            seen_res.add(key)
            clean_formats.append(MediaFormatInfo(
                format_id=fid,
                ext=ext,
                resolution=str(res),
                height=h_val,
                vcodec=str(vcodec) if vcodec != "none" else None,
                acodec=str(acodec) if acodec != "none" else None,
                filesize_str=fsize_str,
                fps=float(fps) if fps else None,
                tbr=float(tbr) if tbr else None,
                note=str(note) if note else None
            ))

    detected_items = []
    if len(detected_page_streams) > 1:
        for idx, s in enumerate(detected_page_streams):
            detected_items.append(DetectedStream(
                index=idx + 1,
                url=s["url"],
                title=s.get("title", f"Video {idx + 1}"),
                media_type=s.get("media_type", "video"),
                note=s.get("media_type", "").upper()
            ))

    return InspectResponse(
        id=str(info.get("id", "")),
        url=target_url,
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
        formats=clean_formats[:20],
        has_multiple_streams=len(detected_items) > 1,
        detected_streams=detected_items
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
    return await asyncio.to_thread(get_storage_info)

@app.post("/api/storage/cleanup")
async def cleanup_storage():
    # Gather active downloading / queued file paths to safeguard against accidental deletion
    active_paths = set()
    for job in manager.jobs.values():
        if job.status in ("queued", "downloading", "merging", "paused"):
            if job.filepath:
                active_paths.add(Path(job.filepath).resolve())
            if job.filename:
                active_paths.add((DOWNLOAD_DIR / job.filename).resolve())
    result = await asyncio.to_thread(cleanup_trash_files, active_paths)
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Storage] Cleaned up {result['deleted_count']} trash file(s), freed {result['deleted_size_str']}.")
    return result

@app.get("/api/files")
async def get_files():
    files = await asyncio.to_thread(list_downloaded_files)
    merging_rel_paths = {j.relative_path for j in manager.jobs.values() if j.status == "merging" and j.relative_path}
    if merging_rel_paths:
        files = [f for f in files if f.relative_path not in merging_rel_paths]
    cat_files = {}
    for f in files:
        if f.category:
            cat_files.setdefault(f.category, []).append(f)
    
    details = []
    try:
        for item in sorted(DOWNLOAD_DIR.iterdir(), key=lambda p: p.name.lower()):
            if item.is_dir() and not item.name.startswith("."):
                c_files = cat_files.get(item.name, [])
                total_size = sum(f.size for f in c_files)
                details.append({
                    "name": item.name,
                    "file_count": len(c_files),
                    "total_size": total_size,
                    "total_size_str": format_bytes(total_size)
                })
    except Exception:
        pass

    return JSONResponse(
        content={
            "files": [f.model_dump() for f in files],
            "categories": details
        },
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )

@app.get("/api/categories")
async def get_categories():
    files = await asyncio.to_thread(list_downloaded_files)
    cat_files = {}
    for f in files:
        if f.category:
            cat_files.setdefault(f.category, []).append(f)
    
    details = []
    # Discover all subdirectories in DOWNLOAD_DIR
    for item in sorted(DOWNLOAD_DIR.iterdir(), key=lambda p: p.name.lower()):
        if item.is_dir() and not item.name.startswith("."):
            c_files = cat_files.get(item.name, [])
            total_size = sum(f.size for f in c_files)
            details.append({
                "name": item.name,
                "file_count": len(c_files),
                "total_size": total_size,
                "total_size_str": format_bytes(total_size) if total_size > 0 else "0 B",
                "files": [{
                    "name": f.name,
                    "size_str": f.size_str,
                    "modified": f.modified
                } for f in c_files]
            })

    return JSONResponse(
        content={
            "categories": [d["name"] for d in details],
            "details": details
        },
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )

@app.get("/api/categories/{category_name}")
async def get_category_contents(category_name: str):
    safe_name = category_name.strip()
    try:
        cat_dir = (DOWNLOAD_DIR / safe_name).resolve()
        cat_dir.relative_to(DOWNLOAD_DIR.resolve())
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=403, detail="Access denied")

    if not cat_dir.exists() or not cat_dir.is_dir():
        raise HTTPException(status_code=404, detail="Category folder not found")
    
    files = []
    for item in cat_dir.iterdir():
        if item.is_file() and not item.name.startswith("."):
            stat = item.stat()
            files.append({
                "name": item.name,
                "size_str": format_bytes(stat.st_size),
                "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            })
    files.sort(key=lambda x: x["name"].lower())
    return {
        "category": safe_name,
        "file_count": len(files),
        "files": files
    }

@app.post("/api/categories")
async def create_category(req: CategoryCreateRequest):
    raw_name = req.name.strip()
    if not raw_name:
        raise HTTPException(status_code=400, detail="Folder name cannot be empty")
    if len(raw_name) > 32:
        raise HTTPException(status_code=400, detail="Folder name cannot exceed 32 characters")
    safe_name = "".join(c for c in raw_name if c.isalnum() or c in (' ', '_', '-')).strip()
    if not safe_name:
        raise HTTPException(status_code=400, detail="Invalid folder name. Use alphanumeric characters, spaces, dashes or underscores.")
    
    # Check if folder already exists (case-insensitive check against disk)
    for item in DOWNLOAD_DIR.iterdir():
        if item.is_dir() and item.name.lower() == safe_name.lower():
            raise HTTPException(status_code=409, detail=f"Collection folder '{item.name}' already exists.")

    cat_dir = DOWNLOAD_DIR / safe_name
    cat_dir.mkdir(parents=True, exist_ok=True)
    return {"success": True, "category": safe_name}

@app.delete("/api/categories/{category_name}")
async def delete_category(category_name: str, force: bool = False):
    safe_name = category_name.strip()
    try:
        cat_dir = (DOWNLOAD_DIR / safe_name).resolve()
        cat_dir.relative_to(DOWNLOAD_DIR.resolve())
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=403, detail="Access denied")

    if not cat_dir.exists() or not cat_dir.is_dir():
        raise HTTPException(status_code=404, detail="Category folder not found")
    if cat_dir == DOWNLOAD_DIR.resolve():
        raise HTTPException(status_code=400, detail="Cannot delete root downloads folder")
    
    existing_items = [p for p in cat_dir.iterdir() if not p.name.startswith(".")]
    if existing_items and not force:
        files_info = []
        for item in existing_items:
            if item.is_file():
                stat = item.stat()
                files_info.append({
                    "name": item.name,
                    "size_str": format_bytes(stat.st_size),
                    "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                })
        return JSONResponse(
            status_code=400,
            content={
                "has_files": True,
                "message": f"Folder '{safe_name}' contains {len(existing_items)} file(s).",
                "file_count": len(files_info),
                "files": files_info
            }
        )
    
    deleted_count = len(existing_items)
    await asyncio.to_thread(shutil.rmtree, cat_dir)
    invalidate_files_cache()
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Storage] Deleted collection folder '{safe_name}' ({deleted_count} files removed).")
    return {"success": True, "category": safe_name, "deleted_count": deleted_count}

@app.delete("/api/files")
async def delete_file(path: str):
    success = await asyncio.to_thread(delete_downloaded_file, path)
    if not success:
        raise HTTPException(status_code=404, detail="File could not be found or deleted")
    return {"success": True}

@app.post("/api/files/move")
async def move_file(req: MoveFileRequest):
    success = await asyncio.to_thread(move_downloaded_file, req.relative_path, req.target_category)
    if not success:
        raise HTTPException(status_code=400, detail="Failed to move file. Source file may not exist.")
    target_name = req.target_category if req.target_category else "Downloads Root"
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Storage] Moved '{Path(req.relative_path).name}' to '{target_name}'.")
    return {"success": True, "target_category": req.target_category}

def _resolve_download_target(file_path: str, allow_part_fallback: bool = False) -> Path:
    """Resolves a relative download path safely and normalizes stale .part-Frag* references."""
    import re as _re
    clean_path = unquote(file_path).lstrip("/\\")
    try:
        target = (DOWNLOAD_DIR / clean_path).resolve()
        target.relative_to(DOWNLOAD_DIR.resolve())
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=403, detail="Access denied")

    if target.exists() and target.is_file():
        return target

    stripped_target = Path(_re.sub(r'\.part(?:-Frag\d+)?(?:\.part)?$', '', str(target), flags=_re.IGNORECASE))
    if stripped_target.exists() and stripped_target.is_file():
        return stripped_target

    if allow_part_fallback:
        part_target = Path(str(stripped_target) + ".part")
        if part_target.exists() and part_target.is_file():
            return part_target

    raise HTTPException(status_code=404, detail="Media file not found")


@app.get("/api/files/subtitle")
async def get_file_subtitle(path: str):
    target = _resolve_download_target(path, allow_part_fallback=False)
    sub_path = await asyncio.to_thread(find_existing_web_subtitles, target)
    if sub_path and sub_path.exists():
        try:
            rel_sub = sub_path.resolve().relative_to(DOWNLOAD_DIR.resolve()).as_posix()
            return {"subtitle_url": f"/api/files/raw/{quote(rel_sub, safe='/')}"}
        except Exception:
            pass
    return {"subtitle_url": None}


@app.post("/api/files/thumbnail/regenerate")
async def regenerate_file_thumbnail(path: str, cycle: int = 1):
    target = _resolve_download_target(path, allow_part_fallback=False)
    
    thumb, seek_pos = await asyncio.to_thread(regenerate_video_thumbnail_frame, target, cycle)
    if not thumb or not thumb.exists():
        raise HTTPException(status_code=500, detail="Could not capture video frame for thumbnail")
    
    invalidate_files_cache()
    return {
        "success": True,
        "thumbnail": thumb.name,
        "cycle": cycle,
        "seek_pos": round(seek_pos, 2),
        "timestamp_str": format_seconds(seek_pos)
    }

# Range-supporting video streaming endpoint for instant HTML5 scrubbing & live preview
@app.api_route("/api/files/stream/{file_path:path}", methods=["GET", "HEAD"])
async def stream_file(file_path: str, request: Request):
    target = _resolve_download_target(file_path, allow_part_fallback=True)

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
    target = _resolve_download_target(path, allow_part_fallback=False)
    
    repaired = await asyncio.to_thread(sanitize_media_container, target)
    opt_res = await asyncio.to_thread(optimize_audio_and_language_priority, target)
    integrity = await asyncio.to_thread(inspect_mp4_integrity, target)

    gap_note = None
    if integrity.get("has_gaps"):
        gap_note = (
            f"Note: {integrity['video_gaps']} missing source segment gaps (~{round(integrity['video_gap_sec'])}s) "
            "exist in this file from the upstream CDN — re-download from another server/mirror for an intact copy."
        )

    if repaired or opt_res.get("modified"):
        invalidate_files_cache()
        details = []
        if repaired:
            details.append("Fixed streaming headers & applied FastStart")
        if opt_res.get("english_prioritized"):
            details.append("English prioritized as primary audio track")
        if opt_res.get("transcoded"):
            details.append("Audio converted to web-compatible AAC")
        if opt_res.get("video_transcoded"):
            details.append("Transcoded HEVC video to web-compatible H.264")
        msg = "; ".join(details) if details else "Media file optimized"
        if gap_note:
            msg = f"{msg}. {gap_note}"
        await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Media] Repaired and optimized '{target.name}': {msg}.")
        return {"success": True, "message": msg}
    if gap_note:
        return {"success": False, "message": f"Container is already web-ready, but {gap_note}"}
    return {"success": False, "message": "File is already optimal for web and desktop playback"}

# Direct browser download endpoint
@app.get("/api/files/download/{file_path:path}")
async def download_file_browser(file_path: str):
    target = _resolve_download_target(file_path, allow_part_fallback=False)
    
    return FileResponse(
        path=target,
        filename=target.name,
        media_type="application/octet-stream"
    )

# Raw files endpoint (thumbnails, etc.)
@app.get("/api/files/raw/{file_path:path}")
async def get_raw_file(file_path: str):
    clean_path = unquote(file_path).lstrip("/\\")
    try:
        target = (DOWNLOAD_DIR / clean_path).resolve()
        target.relative_to(DOWNLOAD_DIR.resolve())
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=403, detail="Access denied")

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(
        target,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache"
        }
    )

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
            sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp[default]",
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

@app.get("/viddor-sniffer.user.js")
async def get_viddor_sniffer_userscript(request: Request):
    script_path = FRONTEND_DIR / "viddor-sniffer.user.js"
    if script_path.exists():
        content = script_path.read_text(encoding="utf-8")
        req_host = (request.headers.get("host") or "").strip()
        scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
        if req_host and not req_host.startswith(("localhost", "127.0.0.1")):
            origin_url = f"{scheme}://{req_host}"
            host_only = req_host.split(":")[0]
            content = content.replace("http://localhost:8080/viddor-sniffer.user.js", f"{origin_url}/viddor-sniffer.user.js")
            content = content.replace("const VIDDOR_HOST = 'http://localhost:8080';", f"const VIDDOR_HOST = '{origin_url}';")
            content = content.replace("// @connect      localhost:8080", f"// @connect      localhost:8080\n// @connect      {req_host}\n// @connect      {host_only}")
        return Response(
            content=content,
            media_type="text/javascript; charset=utf-8",
            headers={
                "Content-Disposition": "inline; filename=viddor-sniffer.user.js",
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    raise HTTPException(status_code=404, detail="Userscript not found")

if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
