import asyncio
import base64
import hmac
import json
import math
import os
import re
import subprocess
import sys
import shutil
import mimetypes
import ssl
import urllib.request
from datetime import datetime
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse, unquote, quote

from fastapi import FastAPI, HTTPException, Request, Response, UploadFile, File, Form, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import DOWNLOAD_DIR, PORT, HOST, COOKIES_FILE, ALLOWED_ORIGINS, VIDDOR_AUTH
from .settings import AppSettings, load_settings, save_settings
from .models import (
    DownloadRequest, InspectRequest, InspectResponse, MediaFormatInfo, DetectedStream,
    CategoryCreateRequest, DuplicateCheckRequest, DuplicateCheckResponse, ExistingFileInfo,
    MoveFileRequest, CookiesTextRequest, JobRefreshLinkRequest, RenameFileRequest,
    OnlineSubtitleDownloadRequest
)
from .downloader import (
    manager, sanitize_media_container, optimize_audio_and_language_priority, extract_embedded_media_url,
    extract_page_media_streams, extract_clean_error_message, is_valid_media_target, _origin_from_url,
    inspect_mp4_integrity
)
from .storage import (
    get_storage_info, list_downloaded_files, delete_downloaded_file,
    move_downloaded_file, rename_downloaded_file, cleanup_trash_files, format_bytes,
    ensure_video_thumbnail, regenerate_video_thumbnail_frame, format_seconds,
    invalidate_files_cache, find_existing_web_subtitles, VIDEO_EXTENSIONS,
    shift_webvtt_subtitles, detect_subtitle_audio_offset,
    list_web_subtitles, save_uploaded_subtitle, delete_web_subtitle
)
from .cookies import get_cookies_status, save_cookies_text, delete_cookies

_ytdlp_update_lock = asyncio.Lock()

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

if ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD"],
        allow_headers=["*"],
    )


def _is_origin_allowed(origin: str, request: Request) -> bool:
    """Allows same-origin browser requests and explicitly configured ALLOWED_ORIGINS."""
    norm = origin.strip().rstrip("/").lower()
    if not norm:
        return True
    if norm == "null":
        return False
    allowed_set = {o.lower() for o in ALLOWED_ORIGINS}
    if norm in allowed_set:
        return True
    parsed_o = urlparse(norm)
    req_host = (request.headers.get("host") or "").strip().lower()
    if parsed_o.scheme in ("http", "https") and parsed_o.netloc and req_host and parsed_o.netloc == req_host:
        return True
    return False


def _check_basic_auth(auth_header: Optional[str]) -> bool:
    """Constant-time HTTP Basic Auth verifier when VIDDOR_AUTH is configured."""
    if not VIDDOR_AUTH:
        return True
    if not auth_header or not auth_header.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
        if ":" not in decoded:
            return False
        user, pwd = decoded.split(":", 1)
    except Exception:
        return False
    if ":" in VIDDOR_AUTH:
        exp_user, exp_pwd = VIDDOR_AUTH.split(":", 1)
        return hmac.compare_digest(user, exp_user) and hmac.compare_digest(pwd, exp_pwd)
    return hmac.compare_digest(pwd, VIDDOR_AUTH)


@app.middleware("http")
async def same_origin_api_guard(request: Request, call_next):
    """
    1. Optional Basic Auth gate when VIDDOR_AUTH env var is set (keeps /api/health open for Docker).
    2. Blocks cross-origin browser XHR/fetch requests to /api/* from untrusted websites.
    """
    if VIDDOR_AUTH and request.url.path not in ("/api/health", "/favicon.ico"):
        if not _check_basic_auth(request.headers.get("authorization")):
            return Response(
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="Viddor"'},
                content="Authentication required.",
            )
    if request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if origin and not _is_origin_allowed(origin, request):
            return JSONResponse(
                status_code=403,
                content={"detail": "Cross-origin request blocked by Viddor security policy."},
            )
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    parts = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in err.get("loc", []) if x != "body")
        msg = err.get("msg", "Invalid input")
        parts.append(f"{loc}: {msg}" if loc else msg)
    detail_msg = "; ".join(parts) if parts else "Invalid request parameters"
    return JSONResponse(status_code=422, content={"detail": detail_msg, "errors": jsonable_encoder(exc.errors())})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    print(f"[Viddor Error] Unhandled exception on {request.method} {request.url.path}: {exc!r}", file=sys.stderr)
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected internal error occurred. Check Viddor logs for details."}
    )


@app.get("/api/health")
async def health_check():
    return {"status": "ok"}


@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)


def _safe_int(val) -> Optional[int]:
    try:
        if val is None or isinstance(val, bool):
            return None
        if isinstance(val, (int, float)) and not math.isfinite(val):
            return None
        return int(val)
    except (ValueError, TypeError, OverflowError):
        return None


def _safe_float(val) -> Optional[float]:
    try:
        if val is None or isinstance(val, bool):
            return None
        f = float(val)
        return f if math.isfinite(f) else None
    except (ValueError, TypeError, OverflowError):
        return None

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

    jobs_snapshot = list(manager.jobs.values())

    def _check_dups_sync():
        current_files = list_downloaded_files()
        duplicates: List[ExistingFileInfo] = []

        for target_url in valid_urls:
            # 1. Check if URL matches any completed job where file still exists on disk
            for job in jobs_snapshot:
                if job.url == target_url and job.status == "completed" and job.filepath:
                    fp = Path(job.filepath)
                    try:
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
                    except OSError:
                        continue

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
                            try:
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
                            except OSError:
                                continue

        return duplicates

    duplicates = await asyncio.to_thread(_check_dups_sync)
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
    duration = _safe_int(round(raw_duration)) if (
        isinstance(raw_duration, (int, float))
        and not isinstance(raw_duration, bool)
        and math.isfinite(raw_duration)
        and raw_duration >= 0
    ) else None
    duration_str = info.get("duration_string")
    if not duration_str and duration is not None:
        m, s = divmod(duration, 60)
        h, m = divmod(m, 60)
        duration_str = f"{h:d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"

    raw_formats = info.get("formats", []) or []
    clean_formats = []
    seen_res = set()

    for f in reversed(raw_formats):
        if not isinstance(f, dict):
            continue
        fid = str(f.get("format_id") or "")
        ext = str(f.get("ext") or "mp4").lower()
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

        h_val = _safe_int(height)
        res = f"{h_val}p" if h_val else (f"{width}x{height}" if width and height else f.get("format_note", "audio"))
        fps = _safe_float(f.get("fps"))
        tbr = _safe_float(f.get("tbr"))

        fsize = _safe_int(f.get("filesize") or f.get("filesize_approx"))
        fsize_str = format_bytes(fsize) if fsize is not None and fsize >= 0 else None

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
                fps=fps,
                tbr=tbr,
                note=str(note) if note else None
            ))

    # Fallback: decode quality variants embedded inside Cloudflare worker /hls/<base64>/ URLs
    if not clean_formats and "/hls/" in target_url:
        try:
            import base64, json as _json
            m_b64 = re.search(r'/hls/([A-Za-z0-9_-]+)/', target_url)
            if m_b64:
                b64_raw = m_b64.group(1)
                padded = b64_raw + "=" * (-len(b64_raw) % 4)
                decoded_cfg = _json.loads(base64.urlsafe_b64decode(padded).decode("utf-8", errors="ignore"))
                variants = decoded_cfg.get("v") if isinstance(decoded_cfg, dict) else None
                if isinstance(variants, list):
                    for var in variants:
                        if not isinstance(var, dict):
                            continue
                        q_label = str(var.get("q") or "").strip()
                        hm = re.search(r'(\d{3,4})', q_label)
                        h_val = int(hm.group(1)) if hm else None
                        if not q_label or (h_val, "mp4") in seen_res:
                            continue
                        seen_res.add((h_val, "mp4"))
                        clean_formats.append(MediaFormatInfo(
                            format_id=f"hls-{h_val}" if h_val else "hls",
                            ext="mp4",
                            resolution=q_label,
                            height=h_val,
                            vcodec="h264",
                            acodec="aac",
                            note="HLS Variant",
                        ))
        except Exception:
            pass

    detected_items = []
    if len(detected_page_streams) > 1:
        for idx, s in enumerate(detected_page_streams):
            if not isinstance(s, dict) or not s.get("url"):
                continue
            detected_items.append(DetectedStream(
                index=len(detected_items) + 1,
                url=s["url"],
                title=s.get("title", f"Video {len(detected_items) + 1}"),
                media_type=s.get("media_type", "video"),
                note=s.get("media_type", "").upper()
            ))

    playlist_count = None
    if info.get("_type") == "playlist":
        raw_pc = info.get("playlist_count")
        if isinstance(raw_pc, int) and not isinstance(raw_pc, bool):
            playlist_count = raw_pc
        else:
            entries = info.get("entries")
            if isinstance(entries, (list, tuple)):
                playlist_count = len(entries)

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
        playlist_count=playlist_count,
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


@app.post("/api/queue/{job_id}/refresh-link")
async def refresh_job_link(job_id: str, req: JobRefreshLinkRequest):
    clean_url = (req.url or "").strip()
    if not is_valid_media_target(clean_url):
        raise HTTPException(
            status_code=400,
            detail="Please provide a valid HTTP/HTTPS stream URL or BitTorrent magnet link."
        )
    if job_id not in manager.jobs:
        raise HTTPException(status_code=404, detail="Queue job not found.")
    updated = await manager.update_job_url(
        job_id,
        clean_url,
        new_referer=req.custom_referer,
        new_subtitle_urls=req.subtitle_urls,
    )
    if not updated:
        raise HTTPException(
            status_code=409,
            detail="Only paused, failed, or cancelled jobs can have their link refreshed."
        )
    return {"success": True, "job": updated.model_dump()}

@app.delete("/api/queue/{job_id}")
async def delete_queue_job(job_id: str):
    if job_id not in manager.jobs:
        raise HTTPException(status_code=404, detail="Queue job not found.")
    deleted = await manager.delete_job(job_id)
    if not deleted:
        raise HTTPException(
            status_code=409,
            detail="Cannot delete an active download. Pause or cancel it first."
        )
    return {"success": True}


@app.post("/api/queue/clear")
async def clear_queue():
    await manager.clear_completed()
    return {"success": True}


@app.get("/api/settings")
async def get_app_settings():
    settings = await asyncio.to_thread(load_settings)
    ytdlp_version = "unknown"
    try:
        import yt_dlp.version
        ytdlp_version = str(yt_dlp.version.__version__)
    except Exception:
        pass
    return {
        "settings": settings.model_dump(),
        "ytdlp_version": ytdlp_version,
        "auth_enabled": bool(VIDDOR_AUTH),
    }


@app.post("/api/settings")
async def update_app_settings(new_settings: AppSettings):
    saved = await asyncio.to_thread(save_settings, new_settings)
    manager.ensure_worker_count(saved.max_concurrent)
    await manager.broadcast_log(
        f"[{datetime.now().strftime('%H:%M:%S')}] [Settings] Updated (max_concurrent={saved.max_concurrent}, speed_limit={saved.speed_limit or 'unlimited'})."
    )
    return {"success": True, "settings": saved.model_dump()}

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
    for job in list(manager.jobs.values()):
        if job.status in ("queued", "downloading", "merging", "paused"):
            if job.filepath:
                try:
                    active_paths.add(Path(job.filepath).resolve())
                except Exception:
                    pass
            if job.filename:
                try:
                    active_paths.add((DOWNLOAD_DIR / job.filename).resolve())
                except Exception:
                    pass
    result = await asyncio.to_thread(cleanup_trash_files, active_paths)
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Storage] Cleaned up {result['deleted_count']} trash file(s), freed {result['deleted_size_str']}.")
    return result

def _list_category_dirs_sync() -> List[Path]:
    try:
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        return [
            item for item in sorted(DOWNLOAD_DIR.iterdir(), key=lambda p: p.name.lower())
            if item.is_dir() and not item.name.startswith(".")
        ]
    except OSError:
        return []

@app.get("/api/files")
async def get_files():
    files = await asyncio.to_thread(list_downloaded_files)
    cat_dirs = await asyncio.to_thread(_list_category_dirs_sync)
    merging_rel_paths = {j.relative_path for j in list(manager.jobs.values()) if j.status == "merging" and j.relative_path}
    if merging_rel_paths:
        files = [f for f in files if f.relative_path not in merging_rel_paths]
    cat_files = {}
    for f in files:
        if f.category:
            cat_files.setdefault(f.category, []).append(f)
    
    details = []
    for item in cat_dirs:
        c_files = cat_files.get(item.name, [])
        total_size = sum(f.size for f in c_files)
        details.append({
            "name": item.name,
            "file_count": len(c_files),
            "total_size": total_size,
            "total_size_str": format_bytes(total_size)
        })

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
    cat_dirs = await asyncio.to_thread(_list_category_dirs_sync)
    cat_files = {}
    for f in files:
        if f.category:
            cat_files.setdefault(f.category, []).append(f)
    
    details = []
    # Discover all subdirectories in DOWNLOAD_DIR
    for item in cat_dirs:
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
    root_dir = DOWNLOAD_DIR.resolve()
    try:
        cat_dir = (DOWNLOAD_DIR / safe_name).resolve()
        cat_dir.relative_to(root_dir)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=403, detail="Access denied")

    if not safe_name or cat_dir == root_dir:
        raise HTTPException(status_code=400, detail="Invalid category folder name")
    if not cat_dir.exists() or not cat_dir.is_dir():
        raise HTTPException(status_code=404, detail="Category folder not found")

    def _list_contents_sync():
        entries = []
        for item in cat_dir.iterdir():
            if item.name.startswith("."):
                continue
            try:
                stat = item.stat()
                if item.is_file():
                    entries.append({
                        "name": item.name,
                        "size_str": format_bytes(stat.st_size),
                        "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                    })
                elif item.is_dir():
                    entries.append({
                        "name": f"{item.name}/",
                        "size_str": "Folder",
                        "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                    })
            except OSError:
                continue
        entries.sort(key=lambda x: x["name"].lower())
        return entries

    files = await asyncio.to_thread(_list_contents_sync)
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

    def _create_cat_sync():
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        for item in DOWNLOAD_DIR.iterdir():
            if item.is_dir() and item.name.lower() == safe_name.lower():
                return item.name
        cat_dir = DOWNLOAD_DIR / safe_name
        cat_dir.mkdir(parents=True, exist_ok=True)
        return None

    try:
        conflict_name = await asyncio.to_thread(_create_cat_sync)
    except OSError as e:
        raise HTTPException(status_code=400, detail=f"Could not create folder: {e}")

    if conflict_name:
        raise HTTPException(status_code=409, detail=f"Collection folder '{conflict_name}' already exists.")

    invalidate_files_cache()
    return {"success": True, "category": safe_name}

@app.delete("/api/categories/{category_name}")
async def delete_category(category_name: str, force: bool = False):
    safe_name = category_name.strip()
    root_dir = DOWNLOAD_DIR.resolve()
    try:
        cat_dir = (DOWNLOAD_DIR / safe_name).resolve()
        cat_dir.relative_to(root_dir)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=403, detail="Access denied")

    if not cat_dir.exists() or not cat_dir.is_dir():
        raise HTTPException(status_code=404, detail="Category folder not found")
    if not safe_name or cat_dir == root_dir:
        raise HTTPException(status_code=400, detail="Cannot delete root downloads folder")

    # Reject deletion while an active job is writing into this folder
    for job in list(manager.jobs.values()):
        if job.status in ("queued", "downloading", "merging"):
            in_cat = False
            if job.filepath:
                try:
                    Path(job.filepath).resolve().relative_to(cat_dir)
                    in_cat = True
                except (ValueError, RuntimeError, OSError):
                    pass
            j_cat = ((job.request_params or {}).get("category") or "").strip().lower()
            if not in_cat and j_cat and j_cat == cat_dir.name.lower():
                in_cat = True
            if in_cat:
                raise HTTPException(
                    status_code=409,
                    detail="Cannot delete folder while an active download is writing to it. Pause or cancel the download first."
                )

    def _inspect_cat_sync():
        existing = [p for p in cat_dir.iterdir() if not p.name.startswith(".")]
        info_list = []
        for item in existing:
            try:
                stat = item.stat()
                if item.is_file():
                    info_list.append({
                        "name": item.name,
                        "size_str": format_bytes(stat.st_size),
                        "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                    })
                elif item.is_dir():
                    info_list.append({
                        "name": f"{item.name}/",
                        "size_str": "Folder",
                        "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                    })
            except OSError:
                continue
        return existing, info_list

    existing_items, files_info = await asyncio.to_thread(_inspect_cat_sync)
    if existing_items and not force:
        msg = f"Folder '{safe_name}' contains {len(existing_items)} file(s)."
        return JSONResponse(
            status_code=400,
            content={
                "detail": msg,
                "has_files": True,
                "message": msg,
                "file_count": len(files_info),
                "files": files_info
            }
        )
    
    deleted_count = len(existing_items)
    try:
        await asyncio.to_thread(shutil.rmtree, cat_dir)
    except OSError as e:
        raise HTTPException(status_code=409, detail=f"Could not delete folder (files may be in use): {e}")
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


@app.post("/api/files/rename")
async def rename_file(req: RenameFileRequest):
    try:
        result = await asyncio.to_thread(rename_downloaded_file, req.relative_path, req.new_name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Media file not found.")
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await manager.broadcast_log(
        f"[{datetime.now().strftime('%H:%M:%S')}] [Storage] Renamed '{Path(req.relative_path).name}' -> '{result['name']}'."
    )
    return {"success": True, **result}

def _is_existing_file(path: Path) -> bool:
    """Checks if a path is an existing regular file, raising 503 on transient bind-mount I/O errors."""
    try:
        return path.exists() and path.is_file()
    except OSError:
        raise HTTPException(
            status_code=503,
            detail="Storage is temporarily unavailable (Docker mount busy or waking from sleep). Try again in a moment.",
        )


def _resolve_download_target(file_path: str, allow_part_fallback: bool = False) -> Path:
    """Resolves a relative download path safely and normalizes stale .part-Frag* references."""
    clean_path = unquote(file_path).lstrip("/\\")
    root_dir = DOWNLOAD_DIR.resolve()
    try:
        target = (DOWNLOAD_DIR / clean_path).resolve()
        target.relative_to(root_dir)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=403, detail="Access denied")

    if _is_existing_file(target):
        return target

    try:
        stripped_target = Path(re.sub(r'\.part(?:-Frag\d+)?(?:\.part)?$', '', str(target), flags=re.IGNORECASE)).resolve()
        stripped_target.relative_to(root_dir)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=403, detail="Access denied")

    if _is_existing_file(stripped_target):
        return stripped_target

    if allow_part_fallback:
        try:
            part_target = Path(str(stripped_target) + ".part").resolve()
            part_target.relative_to(root_dir)
        except (ValueError, RuntimeError):
            raise HTTPException(status_code=403, detail="Access denied")
        if _is_existing_file(part_target):
            return part_target

    raise HTTPException(status_code=404, detail="Media file not found")


@app.get("/api/files/subtitle")
async def get_file_subtitle(path: str):
    target = await asyncio.to_thread(_resolve_download_target, path, False)
    tracks = await asyncio.to_thread(list_web_subtitles, target)
    primary_url = tracks[0]["url"] if tracks else None
    return {"subtitle_url": primary_url, "tracks": tracks}


@app.post("/api/files/subtitle/upload")
async def upload_file_subtitle(
    path: str = Form(...),
    label: Optional[str] = Form(None),
    file: UploadFile = File(...),
):
    max_sub_bytes = 10 * 1024 * 1024
    raw_bytes = await file.read(max_sub_bytes + 1)
    if len(raw_bytes) > max_sub_bytes:
        raise HTTPException(status_code=413, detail="Subtitle file is too large (max 10 MB).")

    target = await asyncio.to_thread(_resolve_download_target, path, False)
    try:
        track = await asyncio.to_thread(
            save_uploaded_subtitle, target, raw_bytes, file.filename or "subtitle.srt", label
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    all_tracks = await asyncio.to_thread(list_web_subtitles, target)
    await manager.broadcast_log(
        f"[{datetime.now().strftime('%H:%M:%S')}] [Subtitles] Uploaded '{track['filename']}' for '{target.name}'"
    )
    return {
        "success": True,
        "track": track,
        "tracks": all_tracks,
        "subtitle_url": track["url"],
    }


@app.delete("/api/files/subtitle")
async def remove_file_subtitle(path: str, subtitle_file: str):
    target = await asyncio.to_thread(_resolve_download_target, path, False)
    deleted = await asyncio.to_thread(delete_web_subtitle, target, subtitle_file)
    if not deleted:
        raise HTTPException(status_code=404, detail="Subtitle track not found.")
    remaining_tracks = await asyncio.to_thread(list_web_subtitles, target)
    return {"success": True, "tracks": remaining_tracks}


@app.get("/api/files/subtitle/search")
async def search_online_subtitles(q: str = "", path: Optional[str] = None, lang: str = "en"):
    """
    Searches public OpenSubtitles (via IMDb Suggestion + OpenSubtitles v3 / VLSub REST, zero API key needed).
    """
    query = (q or "").strip()
    if not query:
        raise HTTPException(status_code=400, detail="Enter a movie or show title to search subtitles.")

    def _search_sync():
        def _get_json(u: str, timeout_s: int = 10, extra_headers: Optional[dict] = None):
            hdrs = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "application/json",
            }
            if extra_headers:
                hdrs.update(extra_headers)
            req_obj = urllib.request.Request(u, headers=hdrs)
            with urllib.request.urlopen(req_obj, timeout=timeout_s) as resp:
                return json.loads(resp.read(3 * 1024 * 1024).decode("utf-8", errors="ignore"))

        # 1. Lookup IMDb ID via IMDb Suggestion API (fast, no Cloudflare block, no API key)
        imdb_id = None
        matched_title = query
        media_kind = "movie"
        if re.fullmatch(r"tt\d{6,10}", query):
            imdb_id = query
        else:
            imdb_url = f"https://v3.sg.media-imdb.com/suggestion/x/{quote(query)}.json"
            meta = _get_json(imdb_url, timeout_s=8)
            entries = (meta or {}).get("d") or []
            for entry in entries:
                eid = str(entry.get("id") or "")
                if not re.fullmatch(r"tt\d{6,10}", eid):
                    continue
                qid = str(entry.get("qid") or "").lower()
                if qid in ("movie", "tvmovie", "tvseries", "tvminiseries", "short"):
                    imdb_id = eid
                    year = entry.get("y")
                    matched_title = f"{entry.get('l') or query} ({year})" if year else (entry.get("l") or query)
                    media_kind = "series" if qid in ("tvseries", "tvminiseries") else "movie"
                    break
            if not imdb_id and entries:
                first_id = str(entries[0].get("id") or "")
                if re.fullmatch(r"tt\d{6,10}", first_id):
                    imdb_id = first_id
                    matched_title = entries[0].get("l") or query

        if not imdb_id:
            return {"query": query, "matched_title": None, "results": []}

        lang_norm = (lang or "en").strip().lower()
        lang_map = {
            "en": "eng", "eng": "eng", "english": "eng",
            "es": "spa", "fr": "fre", "de": "ger", "pt": "por",
            "ar": "ara", "hi": "hin", "it": "ita", "ja": "jpn", "ko": "kor",
        }
        os_lang = lang_map.get(lang_norm, lang_norm) if lang_norm != "all" else "all"

        results = []
        # 2. Primary: OpenSubtitles v3 Stremio JSON API (direct UTF-8 SRT downloads)
        try:
            v3_url = f"https://opensubtitles-v3.strem.io/subtitles/{media_kind}/{quote(imdb_id)}.json"
            raw = _get_json(v3_url, timeout_s=10)
            items = (raw or {}).get("subtitles") or []
            for item in items:
                if not isinstance(item, dict):
                    continue
                u = (item.get("url") or "").strip()
                if not u.startswith(("http://", "https://")):
                    continue
                lcode = str(item.get("lang") or "und").lower()
                if os_lang != "all" and lcode != os_lang and not lcode.startswith(lang_norm):
                    continue
                fname = str(item.get("subtitleFileName") or f"{matched_title} ({lcode})").strip()
                fname_clean = re.sub(r"\.(srt|vtt|txt)$", "", fname, flags=re.IGNORECASE)
                results.append({
                    "url": u,
                    "label": fname_clean[:48],
                    "lang": lcode[:10],
                    "format": "SRT",
                    "hearing_impaired": False,
                })
        except Exception:
            pass

        # 3. Fallback: OpenSubtitles REST (VLSub) if v3 returned nothing
        if not results:
            try:
                num_id = imdb_id.lstrip("t")
                rest_lang = "eng" if os_lang == "all" else os_lang
                rest_url = f"https://rest.opensubtitles.org/search/imdbid-{num_id}/sublanguageid-{quote(rest_lang)}"
                rest_items = _get_json(rest_url, timeout_s=10, extra_headers={"X-User-Agent": "VLSub 0.11.1"})
                for item in (rest_items if isinstance(rest_items, list) else [])[:25]:
                    if not isinstance(item, dict):
                        continue
                    fid = str(item.get("IDSubtitleFile") or "").strip()
                    if not fid.isdigit():
                        continue
                    dl_url = f"https://subs5.strem.io/en/download/subencoding-stremio-utf8/src-api/file/{fid}"
                    fname = str(item.get("SubFileName") or f"{matched_title} ({rest_lang})").strip()
                    fname_clean = re.sub(r"\.(srt|vtt|txt)$", "", fname, flags=re.IGNORECASE)
                    results.append({
                        "url": dl_url,
                        "label": fname_clean[:48],
                        "lang": str(item.get("SubLanguageID") or rest_lang).lower()[:10],
                        "format": "SRT",
                        "hearing_impaired": bool(item.get("SubHearingImpaired") in ("1", 1, True)),
                    })
            except Exception:
                pass

        results.sort(key=lambda r: (0 if r["lang"].startswith("en") else 1, r["label"]))
        return {"query": query, "imdb_id": imdb_id, "matched_title": matched_title, "results": results[:25]}

    try:
        data = await asyncio.to_thread(_search_sync)
        return data
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Subtitle search unavailable: {exc}")


@app.post("/api/files/subtitle/download")
async def download_online_subtitle(req: OnlineSubtitleDownloadRequest):
    if not is_valid_media_target(req.url):
        raise HTTPException(status_code=400, detail="Invalid subtitle URL.")
    target = await asyncio.to_thread(_resolve_download_target, req.path, False)

    def _fetch_sub_sync() -> bytes:
        try:
            from curl_cffi import requests as cffi_requests
            r = cffi_requests.get(req.url, impersonate="chrome", timeout=15, verify=True)
            if 200 <= r.status_code < 400:
                return r.content[:10 * 1024 * 1024]
        except Exception:
            pass
        req_obj = urllib.request.Request(req.url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req_obj, timeout=15) as resp:
            return resp.read(10 * 1024 * 1024)

    try:
        raw_bytes = await asyncio.to_thread(_fetch_sub_sync)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not download subtitle: {exc}")

    ext = ".vtt" if ".vtt" in req.url.lower() else ".srt"
    safe_name = f"{req.label or req.lang or 'online'}{ext}"
    try:
        track = await asyncio.to_thread(save_uploaded_subtitle, target, raw_bytes, safe_name, req.label)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    all_tracks = await asyncio.to_thread(list_web_subtitles, target)
    return {"success": True, "track": track, "tracks": all_tracks, "subtitle_url": track["url"]}


@app.post("/api/files/subtitle/shift")
async def shift_file_subtitle(
    path: str,
    offset_seconds: float = 0.0,
    speed_factor: float = 1.0,
    anchor_seconds: float = 0.0,
    subtitle_file: Optional[str] = None,
):
    if not (-600.0 <= offset_seconds <= 600.0):
        raise HTTPException(status_code=400, detail="Offset must be between -600 and +600 seconds.")
    if not (0.8 <= speed_factor <= 1.25):
        raise HTTPException(status_code=400, detail="Speed factor must be between 0.8 and 1.25.")
    if not (0.0 <= anchor_seconds <= 86400.0):
        raise HTTPException(status_code=400, detail="Anchor must be between 0 and 86400 seconds.")
    if abs(offset_seconds) < 0.01 and abs(speed_factor - 1.0) < 0.0001:
        raise HTTPException(status_code=400, detail="No timing or speed change specified.")

    target = await asyncio.to_thread(_resolve_download_target, path, False)
    sub_path = await asyncio.to_thread(find_existing_web_subtitles, target, subtitle_file)
    if not sub_path or not sub_path.exists():
        raise HTTPException(status_code=404, detail="No companion WebVTT subtitle file found for this video.")

    try:
        result = await asyncio.to_thread(
            shift_webvtt_subtitles, sub_path, offset_seconds, speed_factor, anchor_seconds
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    invalidate_files_cache()
    rel_sub = sub_path.resolve().relative_to(DOWNLOAD_DIR.resolve()).as_posix()
    mtime = int(sub_path.stat().st_mtime)
    return {
        "success": True,
        "subtitle_url": f"/api/files/raw/{quote(rel_sub, safe='/')}?v={mtime}",
        "subtitle_file": sub_path.name,
        **result,
    }


@app.post("/api/files/subtitle/autosync")
async def autosync_file_subtitle(path: str, subtitle_file: Optional[str] = None):
    target = await asyncio.to_thread(_resolve_download_target, path, False)
    sub_path = await asyncio.to_thread(find_existing_web_subtitles, target, subtitle_file)
    if not sub_path or not sub_path.exists():
        raise HTTPException(status_code=404, detail="No companion WebVTT subtitle file found for this video.")

    try:
        analysis = await asyncio.to_thread(detect_subtitle_audio_offset, target, sub_path)
        return {"success": True, **analysis}
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="Audio sync scan timed out.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Auto-sync analysis failed: {exc}")


@app.post("/api/files/thumbnail/regenerate")
async def regenerate_file_thumbnail(path: str, cycle: int = 1):
    target = await asyncio.to_thread(_resolve_download_target, path, False)
    if target.suffix.lower() not in VIDEO_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Thumbnails can only be generated for video files.")

    cycle = max(1, min(cycle, 100000))
    thumb, seek_pos = await asyncio.to_thread(regenerate_video_thumbnail_frame, target, cycle)
    if not thumb or not thumb.exists():
        raise HTTPException(status_code=422, detail="Could not capture video frame for thumbnail.")
    
    invalidate_files_cache()
    return {
        "success": True,
        "thumbnail": thumb.name,
        "cycle": cycle,
        "seek_pos": round(seek_pos, 2),
        "timestamp_str": format_seconds(seek_pos)
    }


# Range-supporting video streaming endpoint (uses Starlette's native async FileResponse
# with RFC 9110 Range/If-Range/ETag handling and no artificial 16 MB open-ended cap).
@app.api_route("/api/files/stream/{file_path:path}", methods=["GET", "HEAD"])
async def stream_file(file_path: str, request: Request):
    target = await asyncio.to_thread(_resolve_download_target, file_path, True)

    try:
        st = await asyncio.to_thread(target.stat)
        file_size = st.st_size
        mtime_int = int(st.st_mtime)
    except OSError:
        raise HTTPException(status_code=404, detail="Media file not found")

    is_part_file = target.name.endswith(".part")
    base_name = target.name[:-5] if is_part_file else target.name
    content_type, _ = mimetypes.guess_type(base_name)
    if not content_type:
        content_type = "video/mp4"

    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store" if is_part_file else "private, no-cache",
        "ETag": f'"{file_size}-{mtime_int}"',
    }
    return FileResponse(
        target,
        media_type=content_type,
        headers=headers,
        stat_result=st,
    )

# Repair endpoint to strip disguised CDN headers and fix browser playback
@app.post("/api/files/repair")
async def repair_file(path: str):
    target = await asyncio.to_thread(_resolve_download_target, path, False)
    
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
        note_lower = gap_note[0].lower() + gap_note[1:]
        return {"success": False, "message": f"Container is already web-ready, but {note_lower}"}
    return {"success": False, "message": "File is already optimal for web and desktop playback"}

# Direct browser download endpoint
@app.get("/api/files/download/{file_path:path}")
async def download_file_browser(file_path: str):
    target = await asyncio.to_thread(_resolve_download_target, file_path, False)
    
    return FileResponse(
        path=target,
        filename=target.name,
        media_type="application/octet-stream"
    )

# Raw files endpoint (thumbnails, subtitles, etc.)
@app.get("/api/files/raw/{file_path:path}")
async def get_raw_file(file_path: str):
    target = await asyncio.to_thread(_resolve_download_target, file_path, False)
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
    return await asyncio.to_thread(get_cookies_status)

@app.post("/api/cookies/text")
async def save_cookies_from_text(payload: CookiesTextRequest):
    try:
        status = await asyncio.to_thread(save_cookies_text, payload.text, payload.merge)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    action_word = "Merged" if payload.merge else "Updated"
    domain_str = f"{status.domains_count} {'domain' if status.domains_count == 1 else 'domains'}"
    services_str = ", ".join(status.detected_services) if status.detected_services else domain_str
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Cookies] {action_word} cookies ({services_str}, {status.size_bytes} bytes)")
    return status

@app.post("/api/cookies/upload")
async def upload_cookies_file(file: UploadFile = File(...), merge: bool = Form(True)):
    max_cookie_bytes = 5 * 1024 * 1024
    content = await file.read(max_cookie_bytes + 1)
    if len(content) > max_cookie_bytes:
        raise HTTPException(status_code=413, detail="Cookie file is too large (max 5 MB).")
    text = content.decode("utf-8", errors="ignore")
    try:
        status = await asyncio.to_thread(save_cookies_text, text, merge)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    action_word = "Merged" if merge else "Uploaded"
    domain_str = f"{status.domains_count} {'domain' if status.domains_count == 1 else 'domains'}"
    services_str = ", ".join(status.detected_services) if status.detected_services else domain_str
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Cookies] {action_word} cookies: {file.filename} ({services_str}, {status.size_bytes} bytes)")
    return status

@app.delete("/api/cookies")
async def remove_cookies():
    success = await asyncio.to_thread(delete_cookies)
    await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Cookies] Cookies cleared.")
    return {"success": success}

# ---------------- API: System / yt-dlp Update ----------------

@app.post("/api/system/update-ytdlp")
async def update_ytdlp():
    if _ytdlp_update_lock.locked():
        return JSONResponse(status_code=409, content={"success": False, "detail": "An engine update is already in progress."})
    async with _ytdlp_update_lock:
        await manager.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [System] Checking and updating yt-dlp to latest version...")
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp[default]",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=180.0)
            log_output = stdout.decode('utf-8', errors='replace')
            for line in log_output.splitlines():
                await manager.broadcast_log(f"[Pip] {line}")
            return {"success": proc.returncode == 0, "output": log_output}
        except asyncio.TimeoutError:
            if proc and proc.returncode is None:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
            await manager.broadcast_log("[System Error] yt-dlp engine update timed out after 180 seconds.")
            return {"success": False, "error": "Update timed out after 180 seconds."}
        except Exception as e:
            await manager.broadcast_log(f"[System Error] {str(e)}")
            return {"success": False, "error": str(e)}

# ---------------- WebSockets ----------------

def _ws_is_authorized(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin")
    if origin:
        norm = origin.strip().rstrip("/").lower()
        if norm == "null":
            return False
        parsed_o = urlparse(norm)
        req_host = (websocket.headers.get("host") or "").strip().lower()
        allowed_set = {o.lower() for o in ALLOWED_ORIGINS}
        if norm not in allowed_set and not (parsed_o.scheme in ("http", "https") and parsed_o.netloc and parsed_o.netloc == req_host):
            return False
    if VIDDOR_AUTH and not _check_basic_auth(websocket.headers.get("authorization")):
        return False
    return True


@app.websocket("/ws/terminal")
async def websocket_terminal(websocket: WebSocket):
    if not _ws_is_authorized(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    q = manager.subscribe_terminal()
    try:
        # On reload/reconnect, send clean active status rather than replaying ancient dead job logs
        active_jobs = [j for j in list(manager.jobs.values()) if j.status in ("downloading", "merging")]
        if active_jobs:
            for aj in active_jobs:
                await asyncio.wait_for(
                    websocket.send_text(f"[Viddor Active Task] Job #{aj.id}: {aj.progress:.1f}% of {aj.total_bytes_str} at {aj.speed} (ETA: {aj.eta})"),
                    timeout=10.0
                )
        # Only send recent active logs (last 10 lines)
        for line in list(manager.recent_logs[-10:]):
            await asyncio.wait_for(websocket.send_text(line), timeout=10.0)
        
        while True:
            line = await q.get()
            await asyncio.wait_for(websocket.send_text(line), timeout=10.0)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        manager.unsubscribe_terminal(q)

@app.websocket("/ws/status")
async def websocket_status(websocket: WebSocket):
    if not _ws_is_authorized(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    q = manager.subscribe_status()
    try:
        # Send initial state
        jobs_data = [job.model_dump() for job in list(manager.jobs.values())]
        await asyncio.wait_for(
            websocket.send_text(json.dumps({"type": "queue_update", "jobs": jobs_data})),
            timeout=10.0
        )
        
        while True:
            msg = await q.get()
            await asyncio.wait_for(websocket.send_text(msg), timeout=10.0)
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
        content = await asyncio.to_thread(script_path.read_text, encoding="utf-8")
        req_host = (request.headers.get("host") or "").strip()
        raw_scheme = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").strip().lower()
        scheme = raw_scheme if raw_scheme in ("http", "https") else "http"
        valid_host = bool(req_host and len(req_host) <= 128 and re.fullmatch(r'[A-Za-z0-9.\-:\[\]]+', req_host))
        if valid_host and req_host not in ("localhost:8080", "127.0.0.1:8080"):
            origin_url = f"{scheme}://{req_host}"
            host_only = urlparse(origin_url).hostname or req_host.split(":")[0]
            content = content.replace("http://localhost:8080/viddor-sniffer.user.js", f"{origin_url}/viddor-sniffer.user.js")
            content = content.replace("const VIDDOR_HOST = 'http://localhost:8080';", f"const VIDDOR_HOST = '{origin_url}';")
            connect_lines = [f"// @connect      localhost:8080", f"// @connect      {req_host}"]
            if host_only and host_only != req_host:
                connect_lines.append(f"// @connect      {host_only}")
            content = content.replace("// @connect      localhost:8080", "\n".join(connect_lines))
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
