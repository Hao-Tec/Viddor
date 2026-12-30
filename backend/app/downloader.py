import asyncio
import ipaddress
import json
import os
import re
import shutil
import ssl
import struct
import subprocess
import sys
import threading
import uuid
import urllib.request
from urllib.parse import urljoin, urlparse, unquote, parse_qs, quote, urlunparse
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple
from .config import DOWNLOAD_DIR, COOKIES_FILE, QUEUE_FILE, MAX_CONCURRENT, ALLOW_PRIVATE_URLS
from .models import DownloadRequest, JobInfo


def _parse_ts_to_seconds(ts: str) -> Optional[float]:
    """Parses HH:MM:SS, MM:SS, or plain seconds into float seconds."""
    if not ts or not isinstance(ts, str):
        return None
    s = ts.strip()
    if not s:
        return None
    parts = s.split(":")
    try:
        if len(parts) == 1:
            return max(0.0, float(parts[0]))
        if len(parts) == 2:
            return max(0.0, int(parts[0]) * 60 + float(parts[1]))
        if len(parts) == 3:
            return max(0.0, int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]))
    except ValueError:
        return None
    return None


def _slice_media_playlist_text(
    manifest_text: str,
    media_url: str,
    start_sec: float,
    end_sec: Optional[float],
) -> Optional[str]:
    """
    Slices a single HLS media playlist string to only the segments covering [start_sec, end_sec],
    preserving the active #EXT-X-MAP and #EXT-X-KEY state across skipped segments.
    """
    if "#EXTINF" not in manifest_text:
        return None

    header_lines: List[str] = ["#EXTM3U"]
    selected_segs: List[str] = []
    cum_t = 0.0
    cur_inf: Optional[str] = None
    cur_dur = 0.0
    pending_tags: List[str] = []
    seen_first_seg = False
    active_map: Optional[str] = None
    active_key: Optional[str] = None
    emitted_first_selected = False

    for raw_ln in manifest_text.splitlines():
        ln = raw_ln.strip()
        if not ln or ln == "#EXTM3U" or ln == "#EXT-X-ENDLIST":
            continue
        if ln.startswith("#EXT-X-MAP:"):
            ln = re.sub(r'URI="([^"]+)"', lambda m: f'URI="{urljoin(media_url, m.group(1))}"', ln)
            active_map = ln
            if not seen_first_seg:
                header_lines.append(ln)
            elif emitted_first_selected:
                pending_tags.append(ln)
        elif ln.startswith("#EXT-X-KEY:"):
            ln = re.sub(r'URI="([^"]+)"', lambda m: f'URI="{urljoin(media_url, m.group(1))}"', ln)
            active_key = ln
            if not seen_first_seg:
                header_lines.append(ln)
            elif emitted_first_selected:
                pending_tags.append(ln)
        elif ln.startswith(("#EXT-X-VERSION", "#EXT-X-TARGETDURATION", "#EXT-X-MEDIA-SEQUENCE", "#EXT-X-PLAYLIST-TYPE", "#EXT-X-INDEPENDENT-SEGMENTS")):
            if not seen_first_seg:
                header_lines.append(ln)
        elif ln.startswith("#EXTINF:"):
            seen_first_seg = True
            cur_inf = ln
            dm = re.search(r'#EXTINF:([0-9.]+)', ln)
            cur_dur = float(dm.group(1)) if dm else 6.0
        elif ln.startswith("#"):
            if seen_first_seg and emitted_first_selected:
                pending_tags.append(ln)
        else:
            if cur_inf is None:
                continue
            seg_start = cum_t
            seg_end = cum_t + cur_dur
            cum_t = seg_end
            in_range = (seg_end > start_sec) and (end_sec is None or seg_start < end_sec)
            if in_range:
                if not emitted_first_selected:
                    # Emit the most recent MAP/KEY active at start_sec if they changed mid-playlist
                    if active_map and active_map not in header_lines:
                        selected_segs.append(active_map)
                    if active_key and active_key not in header_lines:
                        selected_segs.append(active_key)
                    emitted_first_selected = True
                selected_segs.extend(pending_tags)
                selected_segs.append(cur_inf)
                selected_segs.append(urljoin(media_url, ln))
            pending_tags.clear()
            cur_inf = None

    if not selected_segs:
        return None
    return "\n".join(header_lines + selected_segs + ["#EXT-X-ENDLIST"]) + "\n"


def _slice_hls_playlist_for_clip(
    job_id: str,
    url: str,
    start_sec: float,
    end_sec: Optional[float],
    quality: str,
    referer: Optional[str],
    cookies_enabled: bool = True,
) -> Optional[Path]:
    """
    Slices an HLS VOD playlist (master or media, including split-audio renditions) into local
    .m3u8 files containing ONLY the segments covering [start_sec, end_sec].
    """
    ref = (referer or "").strip() or _origin_from_url(url) or url
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
        "Referer": ref,
    }
    orig = _origin_from_url(ref)
    if orig:
        hdrs["Origin"] = orig

    def _fetch_text(target_u: str) -> str:
        cks = _load_cookies_for_url(target_u) if cookies_enabled else {}
        try:
            from curl_cffi import requests as cffi_requests
            try:
                resp = cffi_requests.get(
                    target_u, headers=hdrs, cookies=cks or None, impersonate="chrome", timeout=15, verify=True
                )
                if 200 <= resp.status_code < 400:
                    return resp.content[:8 * 1024 * 1024].decode("utf-8", errors="replace")
            except Exception:
                if not cks:
                    try:
                        resp = cffi_requests.get(
                            target_u, headers=hdrs, impersonate="chrome", timeout=15, verify=False
                        )
                        if 200 <= resp.status_code < 400:
                            return resp.content[:8 * 1024 * 1024].decode("utf-8", errors="replace")
                    except Exception:
                        pass
        except ImportError:
            pass

        req_hdrs = dict(hdrs)
        if cks:
            req_hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in cks.items())
        req_obj = urllib.request.Request(target_u, headers=req_hdrs)
        ctx = ssl.create_default_context()
        try:
            with urllib.request.urlopen(req_obj, timeout=15, context=ctx) as resp:
                return resp.read(8 * 1024 * 1024).decode("utf-8", errors="replace")
        except Exception:
            if cks:
                raise
            insecure_ctx = ssl.create_default_context()
            insecure_ctx.check_hostname = False
            insecure_ctx.verify_mode = ssl.CERT_NONE
            with urllib.request.urlopen(req_obj, timeout=15, context=insecure_ctx) as resp:
                return resp.read(8 * 1024 * 1024).decode("utf-8", errors="replace")

    try:
        manifest_text = _fetch_text(url)
        media_url = url
        selected_stream_inf = None
        audio_media_line = None
        audio_uri = None

        # If this is a master playlist, pick the variant matching requested quality (and matching audio group)
        if "#EXT-X-STREAM-INF" in manifest_text:
            lines = [ln.strip() for ln in manifest_text.splitlines() if ln.strip()]
            variants = []
            audio_renditions = []
            for i, ln in enumerate(lines):
                if ln.startswith("#EXT-X-MEDIA:") and "TYPE=AUDIO" in ln.upper():
                    uri_m = re.search(r'URI="([^"]+)"', ln)
                    if uri_m:
                        grp_m = re.search(r'GROUP-ID="([^"]+)"', ln)
                        lang_m = re.search(r'LANGUAGE="([^"]+)"', ln)
                        is_def = "DEFAULT=YES" in ln.upper()
                        audio_renditions.append((
                            grp_m.group(1) if grp_m else "",
                            (lang_m.group(1) if lang_m else "").lower(),
                            is_def,
                            ln,
                            urljoin(url, uri_m.group(1)),
                        ))
                elif ln.startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines) and not lines[i + 1].startswith("#"):
                    res_m = re.search(r'RESOLUTION=\d+x(\d+)', ln)
                    bw_m = re.search(r'BANDWIDTH=(\d+)', ln)
                    ag_m = re.search(r'AUDIO="([^"]+)"', ln)
                    h_val = int(res_m.group(1)) if res_m else 0
                    bw_val = int(bw_m.group(1)) if bw_m else 0
                    variants.append((h_val, bw_val, urljoin(url, lines[i + 1]), ln, ag_m.group(1) if ag_m else ""))
            if not variants:
                return None
            target_h = int(quality) if quality and quality.isdigit() else 0
            if target_h > 0:
                eligible = [v for v in variants if v[0] and v[0] <= target_h]
                chosen = max(eligible, key=lambda v: (v[0], v[1])) if eligible else min(variants, key=lambda v: (v[0] or 9999, -v[1]))
            else:
                chosen = max(variants, key=lambda v: (v[0], v[1]))
            media_url = chosen[2]
            selected_stream_inf = chosen[3]
            video_audio_group = chosen[4]

            if audio_renditions:
                matching_audio = [a for a in audio_renditions if not video_audio_group or a[0] == video_audio_group]
                if not matching_audio:
                    matching_audio = audio_renditions
                # Prefer English audio, then DEFAULT=YES
                matching_audio.sort(key=lambda a: (0 if a[1].startswith("en") else 1, 0 if a[2] else 1))
                audio_media_line = matching_audio[0][3]
                audio_uri = matching_audio[0][4]

            manifest_text = _fetch_text(media_url)

        sliced_video_text = _slice_media_playlist_text(manifest_text, media_url, start_sec, end_sec)
        if not sliced_video_text:
            return None

        clip_dir = QUEUE_FILE.parent / "clips"
        clip_dir.mkdir(parents=True, exist_ok=True)
        out_m3u8 = clip_dir / f"{job_id}.m3u8"

        if audio_uri and audio_media_line and selected_stream_inf:
            # Slice separate audio playlist too; if audio fails, fall back cleanly instead of producing a silent clip
            audio_manifest = _fetch_text(audio_uri)
            sliced_audio_text = _slice_media_playlist_text(audio_manifest, audio_uri, start_sec, end_sec)
            if not sliced_audio_text:
                return None
            vid_path = clip_dir / f"{job_id}_video.m3u8"
            aud_path = clip_dir / f"{job_id}_audio.m3u8"
            vid_path.write_text(sliced_video_text, encoding="utf-8")
            aud_path.write_text(sliced_audio_text, encoding="utf-8")
            local_audio_line = re.sub(r'URI="([^"]+)"', f'URI="{aud_path.name}"', audio_media_line)
            master_lines = [
                "#EXTM3U",
                "#EXT-X-VERSION:6",
                local_audio_line,
                selected_stream_inf,
                vid_path.name,
            ]
            out_m3u8.write_text("\n".join(master_lines) + "\n", encoding="utf-8")
            return out_m3u8

        out_m3u8.write_text(sliced_video_text, encoding="utf-8")
        return out_m3u8
    except Exception:
        return None


def _get_url_token_expiry(url: Optional[str]) -> Optional[int]:
    """
    Extracts Unix expiry timestamp from common signed streaming URL tokens:
    - `?s=s1.<unix_ts>.<ver>.<sig>` (Goldenkite / VidFast style)
    - `?exp=<unix_ts>`, `?expires=<unix_ts>`, `?e=<unix_ts>`
    Returns epoch seconds if found, else None.
    """
    if not url or not isinstance(url, str):
        return None
    try:
        qs = parse_qs(urlparse(url).query)
        s_vals = qs.get("s") or []
        for s_val in s_vals:
            m = re.match(r'^s\d+\.(\d{10})\.', s_val.strip())
            if m:
                ts = int(m.group(1))
                if 1577836800 <= ts <= 2524608000:  # 2020..2050 sanity bounds
                    return ts
        for key in ("exp", "expires", "e", "validuntil"):
            for val in (qs.get(key) or []):
                v = val.strip()
                if v.isdigit() and len(v) == 10:
                    ts = int(v)
                    if 1577836800 <= ts <= 2524608000:
                        return ts
    except Exception:
        pass
    return None


def _format_expired_token_error(expiry_ts: int) -> str:
    from datetime import timezone
    exp_str = datetime.fromtimestamp(expiry_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return (
        f"Stream Link Expired: The temporary link token expired at {exp_str}. "
        "Click 'Refresh Link' and paste a fresh URL from the same server to resume your saved progress."
    )


def _origin_from_url(url: str) -> str:
    """Extracts RFC 6454 scheme://host[:port] origin from an arbitrary URL."""
    if not url or not isinstance(url, str):
        return ""
    try:
        parsed = urlparse(url.strip())
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
    except Exception:
        pass
    return ""

def is_valid_media_target(url: str) -> bool:
    """
    Validates whether an input string is a valid HTTP/HTTPS media stream URL,
    a BitTorrent magnet URI, or a direct media manifest. Rejects raw arbitrary text,
    unsupported URI schemes, and loopback/link-local/metadata SSRF targets by default.
    """
    if not url or not isinstance(url, str):
        return False
    u = url.strip()
    if u.lower().startswith("magnet:?"):
        return len(u) > 10 and "xt=" in u.lower()
    if not (u.lower().startswith("http://") or u.lower().startswith("https://")):
        return False
    try:
        parsed = urlparse(u)
        hostname = (parsed.hostname or "").strip().lower()
        if not hostname or " " in parsed.scheme or " " in hostname:
            return False
        if not ALLOW_PRIVATE_URLS:
            if hostname in ("localhost", "localhost.localdomain") or hostname.endswith(".local"):
                return False
            try:
                ip = ipaddress.ip_address(hostname)
                if (
                    ip.is_loopback
                    or ip.is_link_local
                    or ip.is_multicast
                    or ip.is_unspecified
                    or ip.is_private
                    or ip.is_reserved
                ):
                    return False
            except ValueError:
                pass
        if "." in hostname or ALLOW_PRIVATE_URLS:
            return True
        return False
    except Exception:
        return False

# ANSI escape sequence stripper for clean logs
ANSI_ESCAPE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

# Regex patterns for parsing yt-dlp output
PROGRESS_PATTERN = re.compile(r'\[download\]\s+(\d+\.?\d*)%\s+of\s+(?:~?\s*)(\S+)\s+at\s+(\S+)\s+ETA\s+(\S+)')
FRAG_PROGRESS_PATTERN = re.compile(r'\(frag\s+(\d+)/(\d+)\)')
TOTAL_FRAGS_PATTERN = re.compile(r'Total fragments:\s*(\d+)')
ARIA2_PROGRESS_PATTERN = re.compile(r'\[#\w+\s+(\S+?)/(\S+?)\((\d+)%\)\s+CN:\d+\s+DL:(\S+?)(?:\s+ETA:(\S+?))?\]')
ARIA2_COMPLETE_PATTERN = re.compile(r'\[NOTICE\]\s+Download complete:\s+(.+)')
DESTINATION_PATTERN = re.compile(r'\[download\] Destination:\s+(.+)')
ALREADY_DOWNLOADED_PATTERN = re.compile(r'\[download\]\s+(.+)\s+has already been downloaded')
MERGER_PATTERN = re.compile(r'\[Merger\] Merging formats into "(.+)"')

def _mp4_has_faststart(file_path: Path) -> bool:
    """Checks top-level MP4/MOV atoms in O(boxes) to see if moov precedes mdat and is not fragmented (moof)."""
    seen_moov = False
    try:
        with open(file_path, "rb") as f:
            for _ in range(16):
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                size = int.from_bytes(hdr[:4], "big")
                box_type = hdr[4:8]
                if box_type == b"moof":
                    return False
                if box_type == b"moov":
                    seen_moov = True
                elif box_type == b"mdat":
                    return seen_moov
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    size = int.from_bytes(ext, "big")
                    if size < 16:
                        break
                    f.seek(size - 16, 1)
                elif size == 0:
                    break
                elif size < 8:
                    break
                else:
                    f.seek(size - 8, 1)
    except Exception:
        pass
    return seen_moov


def _run_tracked_subprocess(
    cmd: List[str],
    timeout: int,
    on_proc: Optional[Callable[[Optional[subprocess.Popen]], None]] = None,
    capture_output: bool = False,
) -> Tuple[int, str]:
    """Runs a subprocess via Popen so callers can terminate it cleanly during Pause/Cancel/Shutdown."""
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE if capture_output else subprocess.DEVNULL,
        stderr=subprocess.PIPE if capture_output else subprocess.DEVNULL,
        text=capture_output,
        start_new_session=True,
    )
    if on_proc:
        on_proc(proc)
    try:
        _, stderr_data = proc.communicate(timeout=timeout)
        return proc.returncode, (stderr_data or "") if capture_output else ""
    except subprocess.TimeoutExpired:
        try:
            import signal
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        proc.communicate()
        return -9, "Timed out"
    finally:
        if on_proc:
            on_proc(None)


def sanitize_media_container(
    file_path: Path,
    has_missing_frags: bool = False,
    on_proc: Optional[Callable[[Optional[subprocess.Popen]], None]] = None,
) -> bool:
    """
    Inspects downloaded media file for common streaming disguise tricks
    (such as fake 1x1 PNG headers prepended to MPEG-TS streams by CDNs,
    raw MPEG-TS files saved with .mp4 extensions), and ensures proper
    moov atom placement (faststart) for instant HTML5 browser playback.
    """
    if not file_path.exists() or not file_path.is_file():
        return False

    temp_out: Optional[Path] = None
    try:
        import subprocess, json
        with open(file_path, "rb") as f:
            head = f.read(512)
        
        # Check for disguised MPEG-TS starting with fake PNG header (\x89PNG ... IEND ... 0x47)
        # Strip every embedded fake PNG header across all concatenated HLS segments cleanly
        if head.startswith(b"\x89PNG\r\n\x1a\n"):
            iend = head.find(b"IEND")
            if iend != -1:
                ts_offset = iend + 8
                if ts_offset < len(head) and head[ts_offset] == 0x47:
                    temp_out = file_path.with_name(file_path.stem + "_web.mp4")
                    png_sig = b"\x89PNG\r\n\x1a\n"
                    overlap_limit = 4096
                    with open(file_path, "rb") as src:
                        proc = subprocess.Popen([
                            "ffmpeg", "-y", "-fflags", "+genpts", "-f", "mpegts", "-i", "-",
                            "-map", "0:v?", "-map", "0:a?", "-map", "0:s?", "-dn",
                            "-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart",
                            str(temp_out)
                        ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                        if on_proc:
                            on_proc(proc)

                        buf = bytearray()
                        pipe_broken = False
                        while not pipe_broken:
                            chunk = src.read(1024 * 1024 * 8)
                            eof = not chunk
                            if chunk:
                                buf.extend(chunk)

                            while buf:
                                idx = buf.find(png_sig)
                                if idx == -1:
                                    keep = 0 if eof else (len(png_sig) - 1)
                                    emit_len = len(buf) - keep
                                    if emit_len > 0:
                                        try:
                                            proc.stdin.write(buf[:emit_len])
                                        except (BrokenPipeError, OSError):
                                            pipe_broken = True
                                            break
                                        del buf[:emit_len]
                                    break

                                if idx > 0:
                                    try:
                                        proc.stdin.write(buf[:idx])
                                    except (BrokenPipeError, OSError):
                                        pipe_broken = True
                                        break
                                    del buf[:idx]

                                iend_pos = buf.find(b"IEND", len(png_sig), overlap_limit)
                                if iend_pos == -1:
                                    if eof or len(buf) >= overlap_limit:
                                        try:
                                            proc.stdin.write(buf[:len(png_sig)])
                                        except (BrokenPipeError, OSError):
                                            pipe_broken = True
                                            break
                                        del buf[:len(png_sig)]
                                        continue
                                    break

                                next_ts_off = iend_pos + 8
                                if next_ts_off == len(buf) and eof:
                                    buf.clear()
                                    break
                                if next_ts_off >= len(buf):
                                    if eof:
                                        try:
                                            proc.stdin.write(buf)
                                        except (BrokenPipeError, OSError):
                                            pipe_broken = True
                                        buf.clear()
                                    break

                                if buf[next_ts_off] == 0x47 or buf[next_ts_off:next_ts_off + len(png_sig)] == png_sig:
                                    del buf[:next_ts_off]
                                else:
                                    try:
                                        proc.stdin.write(buf[:len(png_sig)])
                                    except (BrokenPipeError, OSError):
                                        pipe_broken = True
                                        break
                                    del buf[:len(png_sig)]

                            if eof:
                                break

                        if proc.stdin and not proc.stdin.closed:
                            proc.stdin.close()
                        try:
                            proc.wait(timeout=600)
                        finally:
                            if on_proc:
                                on_proc(None)
                    
                    if proc.returncode == 0 and temp_out.exists() and temp_out.stat().st_size > 1000:
                        os.replace(temp_out, file_path)
                        temp_out = None
                        return True

        # Check for raw MPEG-TS container misnamed as .mp4/.m4v/.mov
        is_raw_ts = (
            len(head) > 192 and head[0] == 0x47 and (head[188] == 0x47 or head[192] == 0x47)
        )
        has_ftyp = len(head) >= 8 and head[4:8] == b"ftyp"
        suffix = file_path.suffix.lower()
        if not is_raw_ts and not has_ftyp and suffix in ['.mp4', '.m4v', '.mov']:
            probe = subprocess.run([
                'ffprobe', '-v', 'error', '-probesize', '5M', '-analyzeduration', '5M',
                '-show_format', '-of', 'json', str(file_path)
            ], capture_output=True, text=True, timeout=45)
            if probe.returncode == 0:
                fmt_name = json.loads(probe.stdout).get('format', {}).get('format_name', '').lower()
                if 'mpegts' in fmt_name:
                    is_raw_ts = True

        if is_raw_ts:
            temp_out = file_path.with_name(file_path.stem + "_fixed.mp4")

            def _run_ts_remux(sync_preserve: bool) -> int:
                if sync_preserve:
                    remux_cmd = [
                        "ffmpeg", "-y", "-i", str(file_path),
                        "-map", "0:v?", "-map", "0:a?", "-map", "0:s?", "-dn",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                        "-af", "aresample=async=1:first_pts=0",
                        "-dts_delta_threshold", "1000",
                        "-movflags", "+faststart",
                        str(temp_out)
                    ]
                else:
                    remux_cmd = [
                        "ffmpeg", "-y", "-i", str(file_path),
                        "-map", "0:v?", "-map", "0:a?", "-map", "0:s?", "-dn",
                        "-c", "copy", "-movflags", "+faststart",
                        str(temp_out)
                    ]
                rc, _ = _run_tracked_subprocess(remux_cmd, timeout=900, on_proc=on_proc)
                return rc

            def _has_av_duration_mismatch(mp4_path: Path) -> bool:
                try:
                    pr = subprocess.run([
                        "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(mp4_path)
                    ], capture_output=True, text=True, timeout=30)
                    if pr.returncode != 0:
                        return False
                    streams = json.loads(pr.stdout).get("streams", [])
                    v_durs = [float(s["duration"]) for s in streams if s.get("codec_type") == "video" and s.get("duration")]
                    a_durs = [float(s["duration"]) for s in streams if s.get("codec_type") == "audio" and s.get("duration")]
                    if v_durs and a_durs:
                        return abs(v_durs[0] - a_durs[0]) > 1.5
                except Exception:
                    pass
                return False

            rc = _run_ts_remux(sync_preserve=has_missing_frags)
            if (
                not has_missing_frags
                and rc == 0
                and temp_out.exists()
                and temp_out.stat().st_size > 1000
                and (inspect_mp4_integrity(temp_out).get("has_gaps") or _has_av_duration_mismatch(temp_out))
            ):
                rc = _run_ts_remux(sync_preserve=True)

            if rc == 0 and temp_out.exists() and temp_out.stat().st_size > 1000:
                os.replace(temp_out, file_path)
                temp_out = None
                return True

        # For MP4 files, repair any mid-file timescale jump (e.g. HLS resume mirror switch 24kHz/48kHz -> 90kHz)
        if suffix in ['.mp4', '.m4v', '.mov']:
            if repair_mp4_timescale_jump(file_path, on_proc=on_proc):
                return True

        # For MP4 files, apply faststart ONLY if moov atom is not already before mdat
        # (Use a generous 30-min timeout so 6-8 GB fragmented HLS movies don't silently abort mid-copy.)
        if suffix in ['.mp4', '.m4v'] and not _mp4_has_faststart(file_path):
            temp_out = file_path.with_name(file_path.stem + "_faststart.mp4")
            rc, _ = _run_tracked_subprocess([
                "ffmpeg", "-y", "-i", str(file_path),
                "-c", "copy", "-movflags", "+faststart",
                str(temp_out)
            ], timeout=1800, on_proc=on_proc)
            if rc == 0 and temp_out.exists() and temp_out.stat().st_size > file_path.stat().st_size * 0.90:
                os.replace(temp_out, file_path)
                temp_out = None
                return True
    except Exception as exc:
        print(f"[Viddor Sanitize] Error optimizing '{file_path.name}': {exc}", file=sys.stderr)
    finally:
        if temp_out is not None and temp_out.exists():
            try:
                temp_out.unlink()
            except Exception:
                pass
    return False


def _detect_mp4_timescale_jump(file_path: Path) -> Dict[str, dict]:
    """
    Detects mid-file timescale jumps in MP4 stts tables caused by resuming an fMP4 HLS
    download across CDN mirrors with different track timescales (e.g. 24kHz/48kHz -> 90kHz).
    Returns mapping keyed by handler ('vide', 'soun') with exact rational setts parameters.
    """
    from collections import Counter
    from fractions import Fraction

    jumps: Dict[str, dict] = {}
    if (
        not file_path
        or not file_path.exists()
        or not file_path.is_file()
        or file_path.suffix.lower() not in (".mp4", ".m4v", ".mov")
    ):
        return jumps

    try:
        fsize = file_path.stat().st_size
        pos = 0
        moov_data: Optional[bytes] = None
        with open(file_path, "rb") as f:
            while pos + 8 <= fsize:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                size, btype = struct.unpack(">I4s", hdr)
                hlen = 8
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    size = struct.unpack(">Q", ext)[0]
                    hlen = 16
                elif size == 0:
                    size = fsize - pos
                if size < hlen or pos + size > fsize:
                    break
                if btype == b"moov":
                    payload_size = size - hlen
                    if payload_size <= 0 or payload_size > 64 * 1024 * 1024:
                        return jumps
                    moov_data = f.read(payload_size)
                    break
                pos += size

        if not moov_data:
            return jumps

        for btype, s, e in _iter_mp4_boxes(moov_data, 0, len(moov_data)):
            if btype != "trak":
                continue
            hdlr = ""
            timescale = 0
            stts_entries = []
            for t2, s2, e2 in _iter_mp4_boxes(moov_data, s, e):
                if t2 != "mdia":
                    continue
                for t3, s3, e3 in _iter_mp4_boxes(moov_data, s2, e2):
                    if t3 == "mdhd" and s3 + 16 <= e3:
                        ver = moov_data[s3]
                        if ver == 0 and s3 + 16 <= e3:
                            timescale = struct.unpack(">I", moov_data[s3 + 12:s3 + 16])[0]
                        elif ver == 1 and s3 + 24 <= e3:
                            timescale = struct.unpack(">I", moov_data[s3 + 20:s3 + 24])[0]
                    elif t3 == "hdlr" and s3 + 12 <= e3:
                        hdlr = moov_data[s3 + 8:s3 + 12].decode("latin1", errors="ignore")
                    elif t3 == "minf":
                        for t4, s4, e4 in _iter_mp4_boxes(moov_data, s3, e3):
                            if t4 != "stbl":
                                continue
                            for t5, s5, e5 in _iter_mp4_boxes(moov_data, s4, e4):
                                if t5 == "stts" and s5 + 8 <= e5:
                                    cnt = struct.unpack(">I", moov_data[s5 + 4:s5 + 8])[0]
                                    off = s5 + 8
                                    parsed_cnt = 0
                                    while parsed_cnt < cnt and off + 8 <= e5:
                                        sc, sd = struct.unpack(">II", moov_data[off:off + 8])
                                        stts_entries.append((sc, sd))
                                        off += 8
                                        parsed_cnt += 1

            if hdlr not in ("vide", "soun") or timescale <= 0 or not stts_entries:
                continue

            # Walk stts entries to find a single large jump separated by consistent modal durations
            cum_ticks = 0
            cum_samples = 0
            jump_candidates = []
            for idx, (sc, sd) in enumerate(stts_entries):
                if sc == 1 and sd > timescale * 10.0 and cum_ticks >= timescale * 5.0:
                    jump_candidates.append((idx, cum_ticks, cum_samples, sd))
                cum_ticks += sc * sd
                cum_samples += sc

            if len(jump_candidates) != 1:
                continue

            j_idx, t_before, samples_before, jump_sd = jump_candidates[0]
            if samples_before < 50:
                continue

            before_counts: Counter = Counter()
            for sc, sd in stts_entries[:j_idx]:
                if sd > 0:
                    before_counts[sd] += sc
            after_counts: Counter = Counter()
            samples_after = 0
            for sc, sd in stts_entries[j_idx + 1:]:
                if sd > 0:
                    after_counts[sd] += sc
                    samples_after += sc

            if not before_counts or samples_after < 20:
                continue

            d_before = before_counts.most_common(1)[0][0]
            d_after = after_counts.most_common(1)[0][0]
            if d_before <= 0 or d_after <= 0:
                continue

            dur_ratio = d_after / d_before
            if not (dur_ratio > 1.25 or dur_ratio < 0.8):
                continue

            t_after = t_before + jump_sd
            ts_ratio = t_after / t_before
            # Confirm the jump matches the exact clock scaling factor within 3%
            if abs(ts_ratio - dur_ratio) / max(dur_ratio, 1e-9) > 0.03:
                continue

            if timescale != 90000 and abs(dur_ratio - (90000.0 / timescale)) / (90000.0 / timescale) <= 0.01:
                orig_ts, new_ts = timescale, 90000
            elif timescale != 90000 and abs(dur_ratio - (timescale / 90000.0)) / (timescale / 90000.0) <= 0.01:
                orig_ts, new_ts = 90000, timescale
            else:
                frac = Fraction(d_before / d_after).limit_denominator(1000)
                orig_ts, new_ts = frac.numerator, frac.denominator

            threshold_ticks = (t_before + t_after) // 2
            rescaled_after = round(t_after * orig_ts / new_ts)
            shift_ticks = max(0, (t_before + d_before) - rescaled_after)

            jumps[hdlr] = {
                "timescale": timescale,
                "orig_ts": orig_ts,
                "new_ts": new_ts,
                "threshold_ticks": threshold_ticks,
                "shift_ticks": shift_ticks,
                "norm_dur": d_before,
                "max_dur": d_before * 20,
                "t_before_sec": round(t_before / timescale, 2),
                "jump_sec": round(jump_sd / timescale, 2),
            }
    except Exception:
        return {}

    return jumps


def repair_mp4_timescale_jump(
    file_path: Path,
    on_proc: Optional[Callable[[Optional[subprocess.Popen]], None]] = None,
) -> bool:
    """
    Losslessly repairs mid-file MP4 timescale jumps via FFmpeg stream copy + setts BSF,
    restoring true playback duration and A/V sync without re-encoding or re-downloading.
    """
    jumps = _detect_mp4_timescale_jump(file_path)
    if not jumps:
        return False

    import subprocess
    bsf_args: List[str] = []
    for hdlr, flag in (("vide", "-bsf:v"), ("soun", "-bsf:a")):
        info = jumps.get(hdlr)
        if not info:
            continue
        T = info["threshold_ticks"]
        num = info["orig_ts"]
        den = info["new_ts"]
        shift = info["shift_ticks"]
        max_dur = info["max_dur"]
        norm_dur = info["norm_dur"]
        expr = (
            f"setts=dts='if(gt(DTS,{T}),round(DTS*{num}/{den})+{shift},DTS)'"
            f":pts='if(gt(DTS,{T}),round(PTS*{num}/{den})+{shift},PTS)'"
            f":duration='if(gt(DTS,{T}),round(DURATION*{num}/{den}),if(gt(DURATION,{max_dur}),{norm_dur},DURATION))'"
        )
        bsf_args.extend([flag, expr])

    if not bsf_args:
        return False

    temp_out = file_path.with_name(file_path.stem + "_tsfix.mp4")
    try:
        cmd = [
            "ffmpeg", "-y", "-i", str(file_path),
            "-map", "0:v?", "-map", "0:a?", "-map", "0:s?", "-dn",
            "-c", "copy", *bsf_args,
            "-movflags", "+faststart",
            str(temp_out),
        ]
        rc, _ = _run_tracked_subprocess(cmd, timeout=1800, on_proc=on_proc)
        if (
            rc == 0
            and temp_out.exists()
            and temp_out.stat().st_size > file_path.stat().st_size * 0.90
            and not inspect_mp4_integrity(temp_out).get("has_gaps")
        ):
            os.replace(temp_out, file_path)
            temp_out = None
            return True
    except Exception:
        pass
    finally:
        if temp_out is not None and temp_out.exists():
            try:
                temp_out.unlink()
            except Exception:
                pass
    return False


def _iter_mp4_boxes(buf: bytes, start: int, end: int):
    """Yields (box_type, payload_start, payload_end) for top-level or nested ISOBMFF boxes."""
    pos = start
    while pos + 8 <= end:
        size, btype = struct.unpack(">I4s", buf[pos:pos + 8])
        hlen = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack(">Q", buf[pos + 8:pos + 16])[0]
            hlen = 16
        elif size == 0:
            size = end - pos
        if size < hlen or pos + size > end:
            break
        yield btype.decode("latin1", errors="ignore"), pos + hlen, pos + size
        pos += size


def probe_stream_decode_health(file_path: Path) -> dict:
    """
    Fast multi-point decode sanity check (25%, 50%, 75%, 92% of duration, 1s each).
    Catches mid-file corruption caused by power loss, bad HLS resumes, or zeroed
    NAL/AAC frames that top-level `moov` gap checks miss.
    """
    result = {"ok": True, "corrupt_points": [], "sample_error": ""}
    if not file_path.exists() or file_path.suffix.lower() not in (".mp4", ".m4v", ".mov", ".mkv", ".webm"):
        return result
    try:
        import subprocess
        pr = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(file_path)],
            capture_output=True, text=True, timeout=15
        )
        dur = float((pr.stdout or "").strip() or 0)
        if dur < 30.0:
            return result
        for frac in (0.25, 0.50, 0.75, 0.92):
            ts = max(0.0, min(dur - 2.0, dur * frac))
            chk = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-v", "error",
                    "-probesize", "1M", "-analyzeduration", "1M",
                    "-ss", f"{ts:.1f}", "-t", "1",
                    "-i", str(file_path), "-f", "null", "-"
                ],
                capture_output=True, text=True, timeout=15
            )
            err_lines = [ln.strip() for ln in (chk.stderr or "").splitlines() if ln.strip()]
            severe = [
                ln for ln in err_lines
                if any(k in ln.lower() for k in (
                    "invalid nal unit", "channel element", "error while decoding",
                    "missing picture", "corrupt", "moov atom not found", "invalid data"
                ))
            ]
            if severe:
                result["ok"] = False
                h = int(ts // 3600)
                m = int((ts % 3600) // 60)
                s = int(ts % 60)
                stamp = f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m}:{s:02d}"
                result["corrupt_points"].append(stamp)
                if not result["sample_error"]:
                    result["sample_error"] = severe[0][:140]
    except Exception:
        pass
    return result


def inspect_mp4_integrity(file_path: Path) -> dict:
    """
    Inspects MP4 moov/stts sample-duration tables in O(atoms) to detect large timestamp gaps
    caused by skipped or missing upstream HLS segments.
    """
    unchecked = {
        "checked": False,
        "video_gaps": 0,
        "video_gap_sec": 0.0,
        "audio_gaps": 0,
        "audio_gap_sec": 0.0,
        "has_gaps": False,
    }
    if (
        not file_path
        or not file_path.exists()
        or not file_path.is_file()
        or file_path.suffix.lower() not in (".mp4", ".m4v", ".mov")
    ):
        return unchecked

    try:
        fsize = file_path.stat().st_size
        pos = 0
        moov_data: Optional[bytes] = None
        with open(file_path, "rb") as f:
            while pos + 8 <= fsize:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                size, btype = struct.unpack(">I4s", hdr)
                hlen = 8
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    size = struct.unpack(">Q", ext)[0]
                    hlen = 16
                elif size == 0:
                    size = fsize - pos
                if size < hlen or pos + size > fsize:
                    break
                if btype == b"moov":
                    payload_size = size - hlen
                    if payload_size <= 0 or payload_size > 64 * 1024 * 1024:
                        return unchecked
                    moov_data = f.read(payload_size)
                    break
                pos += size

        if not moov_data:
            return unchecked

        video_gaps = 0
        video_gap_sec = 0.0
        video_samples = 0
        audio_gaps = 0
        audio_gap_sec = 0.0
        audio_samples = 0

        for btype, s, e in _iter_mp4_boxes(moov_data, 0, len(moov_data)):
            if btype != "trak":
                continue
            hdlr = ""
            timescale = 0
            stts_entries = []
            for t2, s2, e2 in _iter_mp4_boxes(moov_data, s, e):
                if t2 != "mdia":
                    continue
                for t3, s3, e3 in _iter_mp4_boxes(moov_data, s2, e2):
                    if t3 == "mdhd":
                        if s3 + 4 <= e3:
                            ver = moov_data[s3]
                            if ver == 0 and s3 + 16 <= e3:
                                timescale = struct.unpack(">I", moov_data[s3 + 12:s3 + 16])[0]
                            elif ver == 1 and s3 + 24 <= e3:
                                timescale = struct.unpack(">I", moov_data[s3 + 20:s3 + 24])[0]
                    elif t3 == "hdlr":
                        if s3 + 12 <= e3:
                            hdlr = moov_data[s3 + 8:s3 + 12].decode("latin1", errors="ignore")
                    elif t3 == "minf":
                        for t4, s4, e4 in _iter_mp4_boxes(moov_data, s3, e3):
                            if t4 != "stbl":
                                continue
                            for t5, s5, e5 in _iter_mp4_boxes(moov_data, s4, e4):
                                if t5 == "stts" and s5 + 8 <= e5:
                                    cnt = struct.unpack(">I", moov_data[s5 + 4:s5 + 8])[0]
                                    off = s5 + 8
                                    parsed_cnt = 0
                                    while parsed_cnt < cnt and off + 8 <= e5:
                                        sc, sd = struct.unpack(">II", moov_data[off:off + 8])
                                        stts_entries.append((sc, sd))
                                        off += 8
                                        parsed_cnt += 1

            if timescale <= 0 or not stts_entries:
                continue

            if hdlr == "vide":
                for sc, sd in stts_entries:
                    video_samples += sc
                    dt = sd / timescale
                    if dt > 0.5:
                        video_gaps += sc
                        video_gap_sec += sc * dt
            elif hdlr == "soun":
                for sc, sd in stts_entries:
                    audio_samples += sc
                    dt = sd / timescale
                    if dt > 0.5:
                        audio_gaps += sc
                        audio_gap_sec += sc * dt

        if video_samples == 0:
            return unchecked

        has_gaps = bool((video_gaps >= 2 or video_gap_sec >= 3.0) and video_samples > 0)
        return {
            "checked": True,
            "video_gaps": video_gaps,
            "video_gap_sec": round(video_gap_sec, 2),
            "audio_gaps": audio_gaps,
            "audio_gap_sec": round(audio_gap_sec, 2),
            "has_gaps": has_gaps,
        }
    except Exception:
        return unchecked

def optimize_audio_and_language_priority(
    file_path: Path,
    on_proc: Optional[Callable[[Optional[subprocess.Popen]], None]] = None,
) -> dict:
    """
    Inspects media file audio tracks and automatically ensures:
    1. If multiple audio tracks exist, English is placed as the primary #1 default track (Track 0).
    2. Primary audio track is web-compatible (converts MP3-in-MKV or AC3/DTS to AAC so in-browser video plays audio).
    3. Foreign language dubs (Hindi, Russian, Spanish, etc.) are kept as secondary tracks with forced/default flags removed.
    """
    if not file_path.exists() or not file_path.is_file():
        return {"modified": False, "reason": "File does not exist"}

    suffix = file_path.suffix.lower()
    if suffix not in ['.mkv', '.mp4', '.webm', '.mov']:
        return {"modified": False, "reason": "Not a video container"}

    try:
        import subprocess, json
        probe_cmd = [
            'ffprobe', '-v', 'error',
            '-probesize', '5M', '-analyzeduration', '5M',
            '-show_streams', '-show_format',
            '-of', 'json', str(file_path)
        ]
        probe_res = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=45)
        if probe_res.returncode != 0:
            return {"modified": False, "reason": "ffprobe probe failed"}
        
        info = json.loads(probe_res.stdout)
        streams = info.get('streams', [])
        audio_streams = [s for s in streams if s.get('codec_type') == 'audio']
        
        if not audio_streams:
            return {"modified": False, "reason": "No audio streams present"}

        # Find English audio track if present
        eng_index = None
        for idx, s in enumerate(audio_streams):
            lang = (s.get('tags', {}).get('language') or '').lower()
            title = (s.get('tags', {}).get('title') or '').lower()
            if lang in ['eng', 'en'] or 'english' in title or 'eng' in title:
                eng_index = idx
                break
        
        # Determine if re-ordering is necessary
        needs_reorder = False
        if len(audio_streams) > 1 and eng_index is not None and eng_index != 0:
            needs_reorder = True
        
        # Check if Track 0 is a non-English track with forced/default disposition
        track0_lang = (audio_streams[0].get('tags', {}).get('language') or '').lower()
        track0_disp = audio_streams[0].get('disposition', {})
        if len(audio_streams) > 1 and track0_lang not in ['eng', 'en'] and eng_index is not None:
            needs_reorder = True

        target_audio_stream = audio_streams[eng_index] if eng_index is not None else audio_streams[0]
        codec = (target_audio_stream.get('codec_name') or '').lower()
        
        # Chromium HTML5 <video> drops MP3 inside Matroska (.mkv) and cannot decode AC3/EAC3/DTS/TrueHD/MLP/WMA natively
        needs_audio_transcode = False
        if suffix == '.mkv' and codec in ['mp3', 'ac3', 'eac3', 'dts', 'truehd', 'mlp', 'wma', 'wmav2']:
            needs_audio_transcode = True
        elif suffix == '.mp4' and codec in ['ac3', 'eac3', 'dts', 'truehd', 'mlp', 'wma', 'wmav2']:
            needs_audio_transcode = True

        # Check primary non-attached-pic video stream (skip embedded cover art thumbnails)
        video_streams = [
            s for s in streams
            if s.get('codec_type') == 'video' and not (s.get('disposition') or {}).get('attached_pic')
        ]
        primary_video_idx = video_streams[0].get('index') if video_streams else None
        needs_video_transcode = False
        if video_streams:
            vcodec = (video_streams[0].get('codec_name') or '').lower()
            if vcodec in ['hevc', 'h265']:
                needs_video_transcode = True

        if not needs_reorder and not needs_audio_transcode and not needs_video_transcode:
            return {"modified": False, "reason": "Audio/video tracks and codecs already optimal"}

        # Build stream ordering: English first, then remaining audio streams
        ordered_audio_indices = []
        if eng_index is not None:
            ordered_audio_indices.append(eng_index)
            for idx in range(len(audio_streams)):
                if idx != eng_index:
                    ordered_audio_indices.append(idx)
        else:
            ordered_audio_indices = list(range(len(audio_streams)))

        # Filter subtitle streams compatible with the target container (MP4 only supports mov_text)
        sub_streams = [s for s in streams if s.get('codec_type') == 'subtitle']
        mp4_text_sub_codecs = {'subrip', 'srt', 'ass', 'ssa', 'webvtt', 'text', 'mov_text'}

        temp_out = file_path.with_name(f"{file_path.stem}.opt_temp{suffix}")
        try:
            cmd = ['ffmpeg', '-y', '-i', str(file_path)]
            if primary_video_idx is not None:
                cmd.extend(['-map', f'0:{primary_video_idx}'])
            else:
                cmd.extend(['-map', '0:v:0?'])
            
            for a_idx in ordered_audio_indices:
                cmd.extend(['-map', f'0:a:{a_idx}'])
            
            # Map compatible subtitles only, and drop data/timecode streams (-dn)
            mapped_sub_codecs: List[str] = []
            if suffix == '.mp4':
                for s_idx, s in enumerate(sub_streams):
                    scodec = (s.get('codec_name') or '').lower()
                    if scodec in mp4_text_sub_codecs:
                        cmd.extend(['-map', f'0:s:{s_idx}'])
                        mapped_sub_codecs.append(scodec)
            else:
                cmd.extend(['-map', '0:s?'])
            cmd.append('-dn')
            
            # Video configuration: transcode HEVC to web-standard H.264 if needed, else lossless stream copy
            if needs_video_transcode:
                cmd.extend(['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-pix_fmt', 'yuv420p'])
            else:
                cmd.extend(['-c:v', 'copy'])
            
            # Audio configuration
            if needs_audio_transcode:
                cmd.extend(['-c:a:0', 'aac', '-b:a:0', '192k'])
                for idx in range(1, len(ordered_audio_indices)):
                    cmd.extend([f'-c:a:{idx}', 'copy'])
            else:
                cmd.extend(['-c:a', 'copy'])
                
            if suffix == '.mp4':
                for out_s_idx, scodec in enumerate(mapped_sub_codecs):
                    if scodec == 'mov_text':
                        cmd.extend([f'-c:s:{out_s_idx}', 'copy'])
                    else:
                        cmd.extend([f'-c:s:{out_s_idx}', 'mov_text'])
            else:
                cmd.extend(['-c:s', 'copy'])
            cmd.extend(['-disposition:a:0', 'default'])
            for idx in range(1, len(ordered_audio_indices)):
                cmd.extend([f'-disposition:a:{idx}', '0'])

            if suffix == '.mp4':
                cmd.extend(['-movflags', '+faststart'])

            cmd.append(str(temp_out))

            # CPU HEVC -> H.264 transcodes on long movies need far more than 10 minutes
            ffmpeg_timeout = 3600 if needs_video_transcode else 600
            rc, stderr_tail = _run_tracked_subprocess(cmd, timeout=ffmpeg_timeout, on_proc=on_proc, capture_output=True)
            min_expected = 1024 * 100 if (needs_video_transcode or needs_audio_transcode) else (file_path.stat().st_size * 0.8)
            if rc == 0 and temp_out.exists() and temp_out.stat().st_size > min_expected:
                os.replace(temp_out, file_path)
                return {
                    "modified": True,
                    "reordered": needs_reorder,
                    "transcoded": needs_audio_transcode,
                    "video_transcoded": needs_video_transcode,
                    "english_prioritized": eng_index is not None
                }
            return {"modified": False, "reason": f"Remux failed: {stderr_tail[-200:]}"}
        finally:
            if temp_out.exists():
                try:
                    temp_out.unlink()
                except Exception:
                    pass
    except Exception as e:
        return {"modified": False, "reason": str(e)}

def _unescape_html_url(raw: str) -> str:
    """Normalizes JSON-escaped and HTML-entity-escaped URLs extracted from inline scripts."""
    if not raw:
        return ""
    return (
        raw.replace("\\/", "/")
           .replace("\\u002F", "/")
           .replace("\\u002f", "/")
           .replace("\\u0026", "&")
           .replace("&amp;", "&")
           .strip()
    )


_COOKIES_CACHE_LOCK = threading.Lock()
_COOKIES_CACHE_SIG: Optional[Tuple[int, int]] = None
_COOKIES_CACHE_LIST: List[Tuple[str, str, str]] = []


def _load_cookies_for_url(url: str) -> Dict[str, str]:
    """Loads matching Netscape cookies from COOKIES_FILE for the target URL host (cached by mtime+size)."""
    global _COOKIES_CACHE_SIG, _COOKIES_CACHE_LIST
    cookies: Dict[str, str] = {}
    if not COOKIES_FILE.exists():
        return cookies
    try:
        st = COOKIES_FILE.stat()
        if st.st_size == 0:
            return cookies
        host = (urlparse(url).hostname or "").lower()
        if not host:
            return cookies
        sig = (st.st_mtime_ns, st.st_size)
        with _COOKIES_CACHE_LOCK:
            if _COOKIES_CACHE_SIG != sig:
                import http.cookiejar
                cj = http.cookiejar.MozillaCookieJar(str(COOKIES_FILE))
                cj.load(ignore_discard=True, ignore_expires=True)
                parsed_entries: List[Tuple[str, str, str]] = []
                for c in cj:
                    cdom = (c.domain or "").lstrip(".").lower()
                    if cdom:
                        parsed_entries.append((cdom, c.name, c.value))
                _COOKIES_CACHE_LIST = parsed_entries
                _COOKIES_CACHE_SIG = sig
            entries = list(_COOKIES_CACHE_LIST)
        for cdom, cname, cval in entries:
            if host == cdom or host.endswith("." + cdom):
                cookies[cname] = cval
    except Exception:
        pass
    return cookies


def _extract_learnworlds_streams(page_url: str, html: str, cookies: Dict[str, str]) -> List[dict]:
    """Resolves authenticated LearnWorlds /path-player course units to their underlying video provider URLs."""
    parsed = urlparse(page_url)
    qs = parse_qs(parsed.query)
    is_lw = ("/path-player" in parsed.path.lower() and "courseid" in qs) or (
        "lw_client" in (html or "") and "courseid" in qs
    )
    if not is_lw:
        return []

    course_id = (qs.get("courseid") or [""])[0].strip()
    if not course_id:
        return []

    raw_unit = (qs.get("unit") or [""])[0].strip()
    unit_id = raw_unit[:-4] if raw_unit.endswith("Unit") else raw_unit

    base_origin = f"{parsed.scheme}://{parsed.netloc}"
    api_url = f"{base_origin}/api/course/{course_id}?contents&path-player"

    data = None
    try:
        from curl_cffi import requests as cffi_requests
        resp = cffi_requests.get(
            api_url,
            cookies=cookies or None,
            headers={"Referer": page_url, "Accept": "application/json"},
            impersonate="chrome",
            timeout=15,
            verify=True,
        )
        if resp.status_code == 200:
            data = resp.json()
    except Exception:
        data = None

    if not isinstance(data, dict):
        return []

    videos = (data.get("course") or {}).get("videos") or {}
    if not isinstance(videos, dict) or not videos:
        return []

    candidates = [videos[unit_id]] if unit_id and unit_id in videos else list(videos.values())[:5]
    results: List[dict] = []
    for v in candidates:
        if not isinstance(v, dict):
            continue
        vtype = (v.get("type") or "").strip().lower()
        sourceid = (v.get("sourceid") or "").strip()
        vimeoid = (v.get("vimeoid") or "").strip()
        title = (v.get("title") or "Course Lesson").strip()

        resolved_url = ""
        if vtype == "wistia" and sourceid:
            resolved_url = f"https://fast.wistia.net/embed/iframe/{sourceid}"
        elif (vtype == "vimeo" and (vimeoid or sourceid)) or vimeoid:
            resolved_url = f"https://player.vimeo.com/video/{vimeoid or sourceid}"
        elif vtype == "youtube" and sourceid:
            resolved_url = f"https://www.youtube.com/watch?v={sourceid}"
        elif sourceid.startswith("http://") or sourceid.startswith("https://"):
            resolved_url = sourceid
        elif v.get("courseId") and v.get("id"):
            # Fallback for LearnWorlds native / custom video library units
            resolved_url = f"{base_origin}/videoplayer?courseid={v['courseId']}&videoid={v['id']}"

        if resolved_url:
            results.append({
                "url": resolved_url,
                "title": title,
                "preserve_title": True,
                "media_type": "video",
                "referer": f"{base_origin}/",
                "subtitles": [],
            })
    return results


async def extract_page_media_streams(page_url: str, referer: Optional[str] = None, depth: int = 0, cookies_enabled: bool = True) -> List[dict]:
    """
    Scrapes an HTML webpage for ALL embedded media sources (<video>, <source>, iframes, direct .m3u8/.mp4/.mkv).
    Recursively inspects embedded player iframes (e.g. vidnest, vidsrc, streamtape, embed players) up to depth 1.
    Also extracts companion subtitle <track> elements.
    Returns list of dicts: [{"url": ..., "title": ..., "media_type": ..., "referer": ..., "subtitles": [...]}]
    """
    streams = []
    seen_urls = set()
    try:
        from urllib.parse import urljoin, urlparse, unquote
        parsed = urlparse(page_url)
        ext = Path(parsed.path).suffix.lower()

        # FAST PATH: If the URL is already a direct media stream, do NOT fetch it as an HTML webpage!
        media_exts = {'.mkv', '.mp4', '.webm', '.avi', '.mov', '.flv', '.ts', '.m3u8', '.mp3', '.m4a', '.aac', '.flac', '.opus', '.ogg', '.wav'}
        if ext in media_exts:
            fname = Path(parsed.path).stem or "Direct Media Stream"
            return [{
                "url": page_url,
                "title": unquote(fname),
                "media_type": "hls" if ext == ".m3u8" else "video",
                "referer": referer or page_url,
                "subtitles": []
            }]

        effective_ref = (referer.strip() if referer and referer.strip() else "") or _origin_from_url(page_url)
        cookies = _load_cookies_for_url(page_url) if cookies_enabled else {}
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        if effective_ref:
            headers["Referer"] = effective_ref
            origin = _origin_from_url(effective_ref)
            if origin:
                headers["Origin"] = origin

        loop = asyncio.get_running_loop()
        def _fetch():
            # Primary: TLS + HTTP/2 browser impersonation via curl_cffi to bypass WAF / Cloudflare TLS fingerprinting
            try:
                from curl_cffi import requests as cffi_requests
                for profile in ("chrome", "firefox"):
                    try:
                        with cffi_requests.get(
                            page_url,
                            headers=headers,
                            cookies=cookies or None,
                            impersonate=profile,
                            timeout=12,
                            verify=True,
                            allow_redirects=True,
                            stream=True,
                        ) as resp:
                            if resp.status_code in (403, 429, 503) and profile == "chrome":
                                continue
                            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                            if ctype.startswith("video/") or ctype.startswith("audio/") or ctype in ("application/x-matroska", "application/octet-stream"):
                                return ""
                            buf = bytearray()
                            max_bytes = 2560 * 1024
                            for part in resp.iter_content(chunk_size=65536):
                                if not part:
                                    continue
                                buf.extend(part)
                                if len(buf) >= max_bytes:
                                    break
                            return bytes(buf[:max_bytes]).decode("utf-8", errors="ignore")
                    except Exception:
                        if profile == "chrome":
                            continue
            except ImportError:
                pass

            # Fallback: standard library urllib
            urllib_headers = dict(headers)
            if cookies:
                urllib_headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
            req = urllib.request.Request(page_url, headers=urllib_headers)
            ctx = ssl.create_default_context()
            try:
                resp_cm = urllib.request.urlopen(req, timeout=10, context=ctx)
            except Exception:
                if cookies:
                    raise
                insecure_ctx = ssl.create_default_context()
                insecure_ctx.check_hostname = False
                insecure_ctx.verify_mode = ssl.CERT_NONE
                resp_cm = urllib.request.urlopen(req, timeout=10, context=insecure_ctx)
            with resp_cm as resp:
                ctype = (resp.headers.get_content_type() or "").lower()
                if ctype.startswith("video/") or ctype.startswith("audio/") or ctype in ["application/x-matroska", "application/octet-stream"]:
                    return ""
                chunk = resp.read(2560 * 1024)
                return chunk.decode('utf-8', errors='ignore')

        html = await loop.run_in_executor(None, _fetch)

        # LearnWorlds /path-player course API resolution (works for private/enrolled courses when cookies are loaded)
        if depth == 0:
            lw_streams = await loop.run_in_executor(None, _extract_learnworlds_streams, page_url, html or "", cookies)
            if lw_streams:
                return lw_streams

        if not html:
            return streams

        import html as html_lib
        title_match = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
        page_title = html_lib.unescape(re.sub(r'\s+', ' ', title_match.group(1)).strip()) if title_match else ""
        norm_html = _unescape_html_url(html)

        def _add_stream(url: str, title: Optional[str] = None, media_type: Optional[str] = None, preserve_title: bool = False, stream_ref: Optional[str] = None):
            clean_u = _unescape_html_url(url)
            if not clean_u or not (clean_u.startswith("http://") or clean_u.startswith("https://")):
                return
            if clean_u in seen_urls:
                return
            seen_urls.add(clean_u)
            low_u = clean_u.lower()
            mtype = media_type or ("hls" if ".m3u8" in low_u else ("dash" if ".mpd" in low_u else "video"))
            fname = Path(urlparse(clean_u).path).stem or page_title or f"Stream {len(streams) + 1}"
            streams.append({
                "url": clean_u,
                "title": (title or page_title or unquote(fname)).strip(),
                "preserve_title": preserve_title,
                "media_type": mtype,
                "referer": stream_ref or page_url,
                "subtitles": detected_tracks
            })

        # Extract companion subtitle <track> elements from page DOM
        detected_tracks = []
        for m in re.finditer(r'<track[^>]+src=["\']([^"\']+\.(?:vtt|srt)[^"\']*)["\']', html, re.IGNORECASE):
            raw_t = m.group(1).strip()
            full_t = urljoin(page_url, raw_t)
            lbl_m = re.search(r'label=["\']([^"\']+)["\']', m.group(0), re.IGNORECASE)
            lang_m = re.search(r'srclang=["\']([^"\']+)["\']', m.group(0), re.IGNORECASE)
            t_label = lbl_m.group(1) if lbl_m else (lang_m.group(1) if lang_m else "Subtitle")
            if not any(d["url"] == full_t for d in detected_tracks):
                detected_tracks.append({"url": full_t, "label": t_label})

        # 1. Regex find all <video> or <source> tags
        for m in re.finditer(r'<(?:source|video)[^>]+src=["\']([^"\']+\.(?:mkv|mp4|webm|mov|m4v|m3u8|mpd)[^"\']*)["\']', html, re.IGNORECASE):
            full_url = urljoin(page_url, m.group(1).strip())
            fname = Path(urlparse(full_url).path).name
            _add_stream(full_url, title=page_title or unquote(fname))

        # 1b. OpenGraph, Twitter Card, and JSON-LD structured media tags
        for m in re.finditer(r'<meta[^>]+(?:property|name)=["\'](?:og:video(?::secure_url|:url)?|twitter:player:stream)["\'][^>]+content=["\']([^"\']+)["\']', html, re.IGNORECASE):
            _add_stream(urljoin(page_url, m.group(1).strip()))
        for m in re.finditer(r'"(?:contentUrl|embedUrl)"\s*:\s*"(https?://[^"]+)"', norm_html, re.IGNORECASE):
            _add_stream(m.group(1))

        # 1c. Modern LMS & JS Player Embeds (Wistia async divs, Mux Web Components, Cloudflare Stream, Vimeo hash embeds, Bunny Stream, Loom, Lite-YouTube)
        for m in re.finditer(r'(?:wistia_async_|data-wistia-id=["\']|fast\.wistia\.(?:com|net)/embed/(?:medias|iframe)/)([a-zA-Z0-9]{8,16})', norm_html, re.IGNORECASE):
            _add_stream(f"https://fast.wistia.net/embed/iframe/{m.group(1)}", media_type="embed", preserve_title=bool(page_title))
        for m in re.finditer(r'<mux-(?:player|video)[^>]+playback-id=["\']([a-zA-Z0-9]+)["\']', html, re.IGNORECASE):
            _add_stream(f"https://stream.mux.com/{m.group(1)}.m3u8", media_type="hls", preserve_title=bool(page_title))
        for m in re.finditer(r'<stream[^>]+src=["\']([a-f0-9]{32})["\']', html, re.IGNORECASE):
            _add_stream(f"https://cloudflarestream.com/{m.group(1)}/manifest/video.m3u8", media_type="hls", preserve_title=bool(page_title))
        for m in re.finditer(r'<lite-youtube[^>]+videoid=["\']([a-zA-Z0-9_-]{6,15})["\']', html, re.IGNORECASE):
            _add_stream(f"https://www.youtube.com/watch?v={m.group(1)}", media_type="embed", preserve_title=bool(page_title))
        for m in re.finditer(r'(https?://player\.vimeo\.com/video/\d+(?:\?[^"\'\s<>]+)?)', norm_html, re.IGNORECASE):
            _add_stream(m.group(1), media_type="embed", preserve_title=bool(page_title))
        for m in re.finditer(r'data-vimeo-id=["\'](\d{6,14})["\']', html, re.IGNORECASE):
            _add_stream(f"https://player.vimeo.com/video/{m.group(1)}", media_type="embed", preserve_title=bool(page_title))
        for m in re.finditer(r'(https?://iframe\.mediadelivery\.net/(?:embed|play)/[^"\'\s<>]+)', norm_html, re.IGNORECASE):
            _add_stream(m.group(1), media_type="embed", preserve_title=bool(page_title))
        for m in re.finditer(r'(https?://(?:www\.)?loom\.com/(?:embed|share)/[a-f0-9]{16,40})', norm_html, re.IGNORECASE):
            _add_stream(m.group(1).replace("/embed/", "/share/"), media_type="embed", preserve_title=bool(page_title))

        # 2. Find direct media URLs in page scripts / JSON configs (__NEXT_DATA__, Nuxt, JWPlayer, etc.) preserving signed query strings
        for m in re.finditer(r'["\'](https?://[^"\'\s<>]+\.(?:m3u8|mpd|mp4|mkv|webm|mov)(?:\?[^"\'\s<>]*)?)["\']', norm_html, re.IGNORECASE):
            full_url = m.group(1).strip()
            if any(bad in full_url.lower() for bad in ("/ads/", "/beacon", "telemetry", ".js?", ".css?")):
                continue
            _add_stream(full_url)

        # 3. Detect and crawl embedded player iframes
        iframe_keywords = [
            "youtube", "youtu.be", "vimeo", "dailymotion", "bilibili", "player", "embed",
            "wistia", "mediadelivery", "bunny", "loom", "cloudflarestream", "videodelivery",
            "mux", "jwplayer", "brightcove", "sproutvideo", "vidyard", "panopto", "kaltura",
            "twitch", "rumble", "odysee", "vidnest", "vidsrc", "streamtape", "rabbitstream",
            "megacloud", "filemoon", "vidcore", "cineby", "movie", "video", "stream"
        ]
        found_iframes = []
        for m in re.finditer(r'<iframe[^>]+src=["\']([^"\']+)["\']', html, re.IGNORECASE):
            raw = m.group(1).strip()
            if raw.startswith("//"):
                raw = "https:" + raw
            full_url = urljoin(page_url, raw)
            low_url = full_url.lower()
            if any(k in low_url for k in iframe_keywords) and full_url not in seen_urls:
                found_iframes.append(full_url)

        # If depth < 1, recursively inspect the first 2 candidate player iframes
        if depth == 0 and found_iframes:
            for iframe_url in found_iframes[:2]:
                try:
                    sub_streams = await extract_page_media_streams(iframe_url, referer=page_url, depth=depth + 1, cookies_enabled=cookies_enabled)
                    for ss in sub_streams:
                        if ss["url"] not in seen_urls:
                            seen_urls.add(ss["url"])
                            # Merge any subtitles found on the parent page if iframe had none
                            if not ss.get("subtitles") and detected_tracks:
                                ss["subtitles"] = detected_tracks
                            streams.append(ss)
                except Exception:
                    pass

        # Also preserve known player iframes for external navigation if no direct stream was found inside
        for iframe_url in found_iframes:
            if iframe_url not in seen_urls and not any(s["url"] == iframe_url for s in streams):
                streams.append({
                    "url": iframe_url,
                    "title": f"Embedded Player ({urlparse(iframe_url).netloc})",
                    "media_type": "embed",
                    "referer": page_url,
                    "subtitles": detected_tracks
                })

    except Exception:
        pass
    return streams

async def extract_embedded_media_url(page_url: str, referer: Optional[str] = None, cookies_enabled: bool = True) -> Optional[dict]:
    streams = await extract_page_media_streams(page_url, referer, cookies_enabled=cookies_enabled)
    return streams[0] if streams else None

def _compute_relative_path(raw_path: Optional[str]) -> Optional[str]:
    if not raw_path:
        return None
    try:
        return Path(raw_path).resolve().relative_to(DOWNLOAD_DIR.resolve()).as_posix()
    except Exception:
        return os.path.basename(raw_path)

def extract_clean_error_message(lines: List[str], exit_code: int, target_url: Optional[str] = None) -> str:
    """
    Parses yt-dlp output lines and extracts a human-actionable error explanation
    instead of opaque shell exit codes.
    """
    full_output_lower = "\n".join(lines).lower()
    error_lines = [l for l in lines if "ERROR:" in l or "Error:" in l]
    if not error_lines:
        error_lines = [l for l in lines if "Traceback" in l or "Exception:" in l or "Failed" in l or "403" in l]

    if not error_lines:
        return f"Download failed (exit code {exit_code}). Check terminal logs for raw output."

    raw_err = error_lines[-1].strip()
    # Strip ERROR: [extractor] id: prefix
    cleaned = re.sub(r'^ERROR:\s*(?:\[[^\]]+\]\s*[^:]+:\s*)?', '', raw_err, flags=re.IGNORECASE).strip()
    lower_err = cleaned.lower()

    # Check if YouTube rotated/invalidated the account cookies across all output warnings/errors
    if ("cookies are no longer valid" in full_output_lower or "rotated in the browser" in full_output_lower) and (
        any(k in lower_err for k in ["private video", "sign in", "members-only", "login required", "account required", "cookies"])
    ):
        return "YouTube Cookies Expired: Your browser rotated the session. Export fresh cookies from a Private/Incognito window and save them in Viddor's Cookie Vault."

    # Determine target host if possible
    host = None
    if target_url:
        try:
            parsed = urlparse(target_url)
            host = parsed.hostname
        except Exception:
            pass
    if not host:
        m = re.search(r"host=['\"]([^'\"]+)['\"]", cleaned, re.IGNORECASE) or re.search(r"resolve ['\"]([^'\"]+)['\"]", cleaned, re.IGNORECASE)
        if m:
            host = m.group(1)

    host_display = f"'{host}'" if host else "the specified website"

    # 1. DNS Resolution / Non-Existent Domain / Typo in URL
    if any(k in lower_err for k in [
        "failed to resolve", "no address associated with hostname", "name or service not known",
        "getaddrinfo failed", "temporary failure in name resolution", "nodename nor servname provided"
    ]):
        return f"Domain Not Found: Could not resolve {host_display}. The website does not exist or the URL was misspelled."

    # 2. Unsupported Site / Client-Side Rendered Player
    if "unsupported url" in lower_err:
        return f"Unsupported Webpage URL: '{host or 'page'}' renders media client-side or has no direct extractor. Use the Viddor Browser Sniffer / Bookmarklet on the playing tab or paste the direct stream (.mkv/.mp4/.m3u8)."

    if "no video formats found" in lower_err or "no media found" in lower_err:
        return f"Unsupported Site: {host_display.capitalize() if host else 'This website'} does not host any supported video stream or audio player."

    # 3. Connection Refused / Server Down
    if "connection refused" in lower_err or "winerror 10061" in lower_err or "connection reset" in lower_err:
        return f"Connection Refused: Could not connect to {host_display}. The server may be down or blocking automated requests."

    # 4. Connection Timeout
    if "timed out" in lower_err or "timeout" in lower_err:
        return f"Connection Timeout: The server at {host_display} took too long to respond."

    # 5. Local Machine Network Truly Down
    if any(k in lower_err for k in ["network is unreachable", "no route to host", "winerror 10051", "network unreachable"]):
        return "Network Unreachable: Local network connection is down. Please verify your internet connection."

    # 6. HTTP 404 Not Found
    if "404: not found" in lower_err or "http error 404" in lower_err or "not found" in lower_err:
        return f"Page Not Found (404): The requested media page does not exist on {host_display}."

    # 7. HTTP 403 Forbidden (check signed URL expiry token first for accurate guidance)
    if "http error 403" in lower_err or "403: forbidden" in lower_err or "403 forbidden" in lower_err:
        exp_ts = _get_url_token_expiry(target_url)
        if exp_ts is not None and exp_ts < datetime.now().timestamp():
            return _format_expired_token_error(exp_ts)
        return f"Access Denied (403): Media stream on {host_display} is protected against hotlinking. Provide a Custom Referer or valid cookies."

    # 8. Authentication / Login Required
    if any(k in lower_err for k in ["login required", "account required", "members-only", "member-only", "private video"]):
        return f"Authentication Required: Access is restricted. Import your account cookies for {host_display} to download."

    # 9. DRM Protected Stream (Widevine / FairPlay / PlayReady)
    if any(k in full_output_lower for k in ["drm protected", "this video is drm", "widevine", "fairplay", "playready", "sample-aes"]):
        return f"DRM-Protected Stream: {host_display.capitalize() if host else 'This site'} encrypts video segments with Widevine/FairPlay/PlayReady DRM, which cannot be downloaded offline."

    # 10. Fragment Resume / File Not Found Race
    if any(k in lower_err for k in ["[errno 2]", "no such file or directory"]) and ".part-frag" in lower_err:
        return "Fragment Resume Error: Temporary HLS fragment state became out of sync on disk. Retry the download (or re-grab the stream link if the CDN token expired)."

    # 11. Bot Challenge
    if "sign in to confirm you’re not a bot" in lower_err or "bot verification" in lower_err or "confirm you're not a bot" in lower_err:
        return f"Bot Challenge: {host_display.capitalize() if host else 'Platform'} requires verification. Upload Netscape cookies or switch extractor client."

    # 10. Video Unavailable / Geo-blocked
    if "video unavailable" in lower_err or "not available in your country" in lower_err or "geo-restricted" in lower_err:
        return f"Content Unavailable: The media on {host_display} is private, deleted, or geo-blocked in your region."

    if len(cleaned) > 180:
        cleaned = cleaned[:177] + "..."

    return cleaned if cleaned else f"Download failed (exit code {exit_code})"

class DownloadManager:
    def __init__(self):
        self.jobs: Dict[str, JobInfo] = {}
        self.active_processes: Dict[str, asyncio.subprocess.Process] = {}
        self.active_ffmpeg_procs: Dict[str, subprocess.Popen] = {}
        self._save_lock = threading.Lock()
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self.terminal_subscribers: Set[asyncio.Queue] = set()
        self.status_subscribers: Set[asyncio.Queue] = set()
        self.recent_logs: List[str] = []
        self.max_recent_logs: int = 400
        self.worker_tasks: List[asyncio.Task] = []
        self._running = False
        self._startup_notices: List[str] = []

    @staticmethod
    def _cleanup_clip_files(job_id: str) -> None:
        """Removes temporary local HLS clip playlists created for `job_id`."""
        clip_dir = QUEUE_FILE.parent / "clips"
        for name in (f"{job_id}.m3u8", f"{job_id}_video.m3u8", f"{job_id}_audio.m3u8"):
            p = clip_dir / name
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass

    def _register_ffmpeg_proc(self, job_id: str, proc: Optional[subprocess.Popen]) -> None:
        if proc is None:
            self.active_ffmpeg_procs.pop(job_id, None)
        else:
            self.active_ffmpeg_procs[job_id] = proc

    def _kill_sync_ffmpeg_proc(self, job_id: str) -> None:
        proc = self.active_ffmpeg_procs.pop(job_id, None)
        if not proc or proc.poll() is not None:
            return
        import signal
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            proc.wait(timeout=1.5)
        except Exception:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    @staticmethod
    def _fsync_dir(directory: Path):
        """Flushes directory metadata on POSIX filesystems so atomic renames survive power loss."""
        if os.name != "posix":
            return
        try:
            dir_fd = os.open(str(directory), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass

    @classmethod
    def _atomic_write_json(cls, target: Path, payload_text: str, backup: Optional[Path] = None):
        """
        Crash-safe atomic write:
        1. If target exists and contains valid JSON, preserve it in `backup` with fsync.
        2. Write new payload to `.tmp`, flush + fsync file data to disk.
        3. Atomically replace `target` and fsync the parent directory.
        """
        target.parent.mkdir(parents=True, exist_ok=True)

        if backup is not None and target.exists() and target.stat().st_size > 0:
            try:
                existing_raw = target.read_bytes()
                if existing_raw and b"\x00" not in existing_raw:
                    # Only promote existing file to backup if it parses as valid JSON
                    json.loads(existing_raw.decode("utf-8"))
                    bak_tmp = backup.with_name(backup.name + ".tmp")
                    with open(bak_tmp, "wb") as bf:
                        bf.write(existing_raw)
                        bf.flush()
                        os.fsync(bf.fileno())
                    os.replace(bak_tmp, backup)
            except Exception:
                pass

        temp_file = target.with_name(target.name + ".tmp")
        with open(temp_file, "w", encoding="utf-8") as f:
            f.write(payload_text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_file, target)
        cls._fsync_dir(target.parent)

    def _save_queue(self):
        """Persists all job metadata and request parameters to disk crash-safely (thread-safe)."""
        try:
            with self._save_lock:
                jobs_data = []
                for j in list(self.jobs.values()):
                    req = getattr(j, "_request", None)
                    if req and hasattr(req, "model_dump"):
                        j.request_params = req.model_dump()
                    jobs_data.append(j.model_dump())

                payload_text = json.dumps(jobs_data, indent=2)
                backup_file = QUEUE_FILE.with_name(QUEUE_FILE.name + ".bak")
                self._atomic_write_json(QUEUE_FILE, payload_text, backup=backup_file)
        except Exception:
            pass

    async def _save_queue_async(self):
        """Offloads queue fsync/rename to a worker thread so the asyncio event loop never stalls."""
        await asyncio.to_thread(self._save_queue)

    def _load_queue(self):
        """Recovers stored jobs upon startup, falling back to queue.json.bak if power loss corrupted queue.json."""
        backup_file = QUEUE_FILE.with_name(QUEUE_FILE.name + ".bak")
        candidates = [QUEUE_FILE, backup_file]

        data = None
        loaded_from: Optional[Path] = None
        primary_corrupted = False

        for idx, candidate in enumerate(candidates):
            if not candidate.exists() or candidate.stat().st_size == 0:
                continue
            try:
                raw_bytes = candidate.read_bytes()
                if not raw_bytes or raw_bytes.strip(b"\x00 \t\r\n") == b"":
                    raise ValueError("File is empty or NUL-filled (likely sudden power loss)")
                parsed = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(parsed, list):
                    raise ValueError("Queue file root is not a JSON list")
                data = parsed
                loaded_from = candidate
                break
            except Exception as exc:
                if idx == 0:
                    primary_corrupted = True
                    self._startup_notices.append(
                        f"[System] Warning: {candidate.name} was corrupted ({exc}); checking backup..."
                    )

        if data is None:
            if primary_corrupted:
                self._startup_notices.append(
                    "[System] No valid queue backup found. Any unfinished .part files in your downloads folder can still be resumed by re-adding the stream with the same Custom Title and Subfolder."
                )
            return

        if loaded_from == backup_file:
            self._startup_notices.append(
                f"[System] Recovered {len(data)} job(s) from {backup_file.name} after power-loss corruption of {QUEUE_FILE.name}."
            )

        recovered_count = 0
        for item in data:
            try:
                job = JobInfo(**item)
                if job.request_params:
                    try:
                        req = DownloadRequest(**job.request_params)
                        setattr(job, "_request", req)
                    except Exception:
                        setattr(job, "_request", DownloadRequest(urls=[job.url]))
                else:
                    setattr(job, "_request", DownloadRequest(urls=[job.url]))

                if not job.relative_path and job.filepath:
                    job.relative_path = _compute_relative_path(job.filepath)
                if job.token_expires_at is None:
                    job.token_expires_at = _get_url_token_expiry(job.url)

                # If server stopped mid-download or queued, preserve state as paused
                if job.status in ("downloading", "merging", "queued"):
                    job.status = "paused"
                    job.speed = "--"
                    job.eta = "Paused (Recovered)"
                    recovered_count += 1

                    if job.filepath:
                        p_file = Path(job.filepath + ".part")
                        if p_file.exists() and p_file.stat().st_size > 1024 * 512:
                            job.can_preview = True
                            job.part_filepath = job.relative_path or p_file.name

                self.jobs[job.id] = job
            except Exception:
                continue

        if recovered_count > 0 or loaded_from == backup_file:
            self._save_queue()

    async def start(self):
        if self._running:
            return
        self._running = True
        self._load_queue()
        from .settings import load_settings
        target_workers = max(1, min(8, load_settings().max_concurrent or MAX_CONCURRENT))
        for i in range(target_workers):
            task = asyncio.create_task(self._worker(f"worker-{i+1}"))
            self.worker_tasks.append(task)
        for notice in self._startup_notices:
            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] {notice}")
        self._startup_notices.clear()
        await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [System] Viddor core engine initialized. {len(self.jobs)} jobs loaded from persistent queue.")
        await self.broadcast_status()

    async def stop(self):
        self._running = False
        for task in self.worker_tasks:
            task.cancel()
        procs = list(self.active_processes.values())
        self.active_processes.clear()
        for proc in procs:
            await self._terminate_job_process(proc)
        for jid in list(self.active_ffmpeg_procs.keys()):
            await asyncio.to_thread(self._kill_sync_ffmpeg_proc, jid)
        await asyncio.to_thread(self._save_queue)

    def subscribe_terminal(self) -> asyncio.Queue:
        q = asyncio.Queue(maxsize=250)
        self.terminal_subscribers.add(q)
        return q

    def unsubscribe_terminal(self, q: asyncio.Queue):
        self.terminal_subscribers.discard(q)

    def clear_logs(self):
        self.recent_logs.clear()

    def subscribe_status(self) -> asyncio.Queue:
        q = asyncio.Queue(maxsize=32)
        self.status_subscribers.add(q)
        return q

    def unsubscribe_status(self, q: asyncio.Queue):
        self.status_subscribers.discard(q)

    async def broadcast_log(self, text: str):
        clean_text = ANSI_ESCAPE.sub('', text).strip('\r\n')
        if not clean_text:
            return
        
        self.recent_logs.append(clean_text)
        if len(self.recent_logs) > self.max_recent_logs:
            self.recent_logs.pop(0)

        for q in list(self.terminal_subscribers):
            try:
                q.put_nowait(clean_text)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    q.put_nowait(clean_text)
                except Exception:
                    pass
            except Exception:
                pass

    async def broadcast_status(self):
        jobs_data = [job.model_dump() for job in list(self.jobs.values())]
        payload = json.dumps({"type": "queue_update", "jobs": jobs_data})
        for q in list(self.status_subscribers):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    q.put_nowait(payload)
                except Exception:
                    pass
            except Exception:
                pass

    async def add_jobs(self, request: DownloadRequest) -> List[str]:
        job_ids = []
        req_params = request.model_dump()
        for raw_url in request.urls:
            url = raw_url.strip()
            if not url or url.startswith("#") or not is_valid_media_target(url):
                continue
            job_id = str(uuid.uuid4())[:8]
            title = (
                request.custom_title.strip()
                if getattr(request, "custom_title", None) and request.custom_title.strip()
                else f"Queued: {url[:50]}..."
            )
            if url.startswith("magnet:?"):
                try:
                    from urllib.parse import parse_qs, urlparse, unquote
                    qs = parse_qs(urlparse(url).query)
                    dn = qs.get("dn")
                    if dn:
                        title = unquote(dn[0]).replace("+", " ")
                except Exception:
                    pass

            job = JobInfo(
                id=job_id,
                url=url,
                title=title,
                status="queued",
                created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                token_expires_at=_get_url_token_expiry(url),
                request_params=req_params
            )
            setattr(job, "_request", request)
            self.jobs[job_id] = job
            job_ids.append(job_id)
            await self.queue.put(job_id)
            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} queued: {url}")
        
        self._save_queue()
        await self.broadcast_status()
        return job_ids

    async def _terminate_job_process(self, proc) -> None:
        if not proc or proc.returncode is not None:
            return
        import signal
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=1.5)
        except asyncio.TimeoutError:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                pass

    async def cancel_job(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if not job or job.status not in ("queued", "downloading", "merging", "paused"):
            return False

        proc = self.active_processes.pop(job_id, None)
        job.status = "cancelled"
        self._save_queue()
        await self.broadcast_status()

        if proc:
            await self._terminate_job_process(proc)
        if job_id in self.active_ffmpeg_procs:
            await asyncio.to_thread(self._kill_sync_ffmpeg_proc, job_id)
        self._cleanup_clip_files(job_id)
        await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} cancelled.")
        return True

    async def pause_job(self, job_id: str) -> bool:
        """Gracefully pauses an in-progress or queued download preserving .part files."""
        job = self.jobs.get(job_id)
        if not job or job.status not in ("queued", "downloading", "merging"):
            return False

        proc = self.active_processes.pop(job_id, None)
        job.status = "paused"
        job.speed = "--"
        job.eta = "Paused"
        await self._save_queue_async()
        await self.broadcast_status()

        if proc:
            await self._terminate_job_process(proc)
            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} paused. Partial progress saved.")
        elif job_id in self.active_ffmpeg_procs:
            await asyncio.to_thread(self._kill_sync_ffmpeg_proc, job_id)
            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} paused during finalization.")

        return True

    async def resume_job(self, job_id: str) -> bool:
        """Resumes a paused download, picking up exactly where it stopped without corruption."""
        if job_id in self.jobs and self.jobs[job_id].status == "paused":
            job = self.jobs[job_id]
            job.status = "queued"
            job.speed = "0 KiB/s"
            job.eta = "--:--"
            job.error = None
            job.warning = None
            self._save_queue()
            await self.queue.put(job_id)
            await self.broadcast_status()
            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} resumed.")
            return True
        return False

    async def retry_job(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if not job or job.status not in ("failed", "cancelled", "paused"):
            return False

        job.status = "queued"
        job.progress = 0.0
        job.speed = "0 KiB/s"
        job.eta = "--:--"
        job.error = None
        job.warning = None
        self._save_queue()
        await self.queue.put(job_id)
        await self.broadcast_status()
        await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} requeued.")
        return True

    async def update_job_url(
        self,
        job_id: str,
        new_url: str,
        new_referer: Optional[str] = None,
        new_subtitle_urls: Optional[List[str]] = None,
    ) -> Optional[JobInfo]:
        """
        Replaces an expired/broken URL on a paused, failed, or cancelled job while
        preserving its saved custom_title, category, and .part resume progress.
        """
        job = self.jobs.get(job_id)
        if not job or job.status not in ("failed", "cancelled", "paused"):
            return None

        clean_url = new_url.strip()
        req = getattr(job, "_request", None)
        if req is None and job.request_params:
            try:
                req = DownloadRequest(**job.request_params)
            except Exception:
                req = DownloadRequest(urls=[clean_url])
        elif req is None:
            req = DownloadRequest(urls=[clean_url])

        req.urls = [clean_url]
        if new_referer is not None and new_referer.strip():
            req.custom_referer = new_referer.strip()
        if new_subtitle_urls is not None:
            cleaned_subs = [s.strip() for s in new_subtitle_urls if s and s.strip()]
            if cleaned_subs:
                req.subtitle_urls = cleaned_subs

        job.url = clean_url
        job.token_expires_at = _get_url_token_expiry(clean_url)
        setattr(job, "_request", req)
        job.request_params = req.model_dump()
        job.status = "queued"
        job.speed = "0 KiB/s"
        job.eta = "Resuming..."
        job.error = None
        job.warning = None
        await self._save_queue_async()
        await self.queue.put(job_id)
        await self.broadcast_status()
        await self.broadcast_log(
            f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} link refreshed — resuming saved progress."
        )
        return job

    async def delete_job(self, job_id: str) -> bool:
        """Removes a single finished, failed, cancelled, or paused job from the queue."""
        job = self.jobs.get(job_id)
        if not job or job.status in ("downloading", "merging", "queued"):
            return False
        self._cleanup_clip_files(job_id)
        del self.jobs[job_id]
        await self._save_queue_async()
        await self.broadcast_status()
        return True

    def ensure_worker_count(self, desired_count: int) -> None:
        """Scales worker pool up dynamically when max_concurrent is increased in Settings."""
        if not self._running:
            return
        self.worker_tasks = [t for t in self.worker_tasks if not t.done()]
        current = len(self.worker_tasks)
        target = max(1, min(8, int(desired_count)))
        for idx in range(current, target):
            self.worker_tasks.append(asyncio.create_task(self._worker(f"worker-{idx+1}")))

    async def clear_completed(self):
        to_del = [jid for jid, j in self.jobs.items() if j.status in ("completed", "failed", "cancelled")]
        for jid in to_del:
            self._cleanup_clip_files(jid)
            del self.jobs[jid]
        await self._save_queue_async()
        await self.broadcast_status()

    def _build_command(
        self,
        job: JobInfo,
        req: DownloadRequest,
        impersonate_target: Optional[str] = "chrome",
        force_native_downloader: bool = False,
        bypass_cookies: bool = False,
        relaxed_format: bool = False,
        extra_referer: Optional[str] = None,
        insecure_ssl: bool = False,
        concurrent_fragments: int = 4,
        no_continue: bool = False,
        sliced_m3u8: Optional[Path] = None,
    ) -> List[str]:
        # BitTorrent / Magnet stream ingestion via aria2c
        is_torrent = job.url.startswith("magnet:?") or job.url.lower().endswith(".torrent") or ".torrent?" in job.url.lower()
        if is_torrent:
            if req.category and req.category.strip():
                safe_cat = "".join(c for c in req.category.strip() if c.isalnum() or c in (' ', '_', '-')).strip()
                cat_dir = DOWNLOAD_DIR / safe_cat if safe_cat else DOWNLOAD_DIR
            else:
                cat_dir = DOWNLOAD_DIR
            cat_dir.mkdir(parents=True, exist_ok=True)
            return [
                "aria2c",
                f"--dir={cat_dir}",
                "--seed-time=0",
                "--summary-interval=1",
                "--max-connection-per-server=16",
                "--bt-stop-timeout=600",
                "--bt-enable-hook-after-hash-check=false",
                "--enable-dht=true",
                "--enable-dht6=true",
                job.url
            ]

        cmd = [sys.executable, "-m", "backend.app.ytdlp_runner", "--newline", "--no-colors"]

        # Output template (with optional category subfolder routing)
        if req.category and req.category.strip():
            safe_cat = "".join(c for c in req.category.strip() if c.isalnum() or c in (' ', '_', '-')).strip()
            cat_dir = DOWNLOAD_DIR / safe_cat if safe_cat else DOWNLOAD_DIR
        else:
            cat_dir = DOWNLOAD_DIR
        cat_dir.mkdir(parents=True, exist_ok=True)

        safe_title = ""
        if getattr(req, "custom_title", None) and req.custom_title.strip():
            safe_title = "".join(c for c in req.custom_title.strip() if c.isalnum() or c in (' ', '_', '-', '.', '(', ')'))
            safe_title = re.sub(r'\.{2,}', '.', safe_title).strip(" .")[:100].strip(" .")

        if safe_title:
            if getattr(req, "allow_duplicate", False):
                output_tmpl = str(cat_dir / f"{safe_title} (copy %(epoch)s).%(ext)s")
            else:
                output_tmpl = str(cat_dir / f"{safe_title}.%(ext)s")
        elif getattr(req, "allow_duplicate", False):
            output_tmpl = str(cat_dir / "%(title)s [%(id)s] (copy %(epoch)s).%(ext)s")
        else:
            output_tmpl = str(cat_dir / "%(title)s [%(id)s].%(ext)s")
        cmd.extend(["-o", output_tmpl])

        # Playlist mode: only download whole playlist if explicitly checked
        if req.download_playlist:
            cmd.append("--yes-playlist")
        else:
            cmd.append("--no-playlist")

        # Fault tolerance: continue downloading other items if one has an error
        cmd.extend(["--ignore-errors", "--no-abort-on-error"])

        # Resume partially downloaded files without corruption (or fresh download for intentional duplicate copies / self-heal)
        if getattr(req, "allow_duplicate", False) or no_continue:
            cmd.append("--no-continue")
        else:
            cmd.append("--continue")

        # Custom Referer / Origin header (for anti-hotlinking CDN streams like OpenResty / Cloudflare)
        ref = (req.custom_referer.strip() if req.custom_referer and req.custom_referer.strip() else "") or (extra_referer or "")
        if ref:
            origin = _origin_from_url(ref) or ref
            cmd.extend(["--referer", ref, "--add-header", f"Origin: {origin}"])

        # Cookie integration (can be bypassed during self-healing when stale cookies block public streams)
        using_cookies = bool(not bypass_cookies and req.cookies_enabled and COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0)
        if using_cookies:
            cmd.extend(["--cookies", str(COOKIES_FILE)])

        # Browser TLS/JA3 impersonation, remote EJS challenge solver, and network resiliency
        if impersonate_target:
            cmd.extend(["--impersonate", impersonate_target])
        else:
            cmd.extend([
                "--user-agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
            ])

        raw_start = (req.start_time or "").strip()
        raw_end = (req.end_time or "").strip()
        is_default_start = raw_start in ("", "0", "00", "0:00", "00:00", "0:00:00", "00:00:00")
        is_clip = bool((raw_start and not is_default_start) or raw_end)

        cmd.extend([
            "--remote-components", "ejs:github",
            "--socket-timeout", "30",
            "--retries", "30",
            "--fragment-retries", "8",
            "--retry-sleep", "exp=1:8",
            "--file-access-retries", "10",
            "--concurrent-fragments", str(max(1, concurrent_fragments))
        ])
        from .settings import load_settings
        speed_limit = (load_settings().speed_limit or "").strip()
        if speed_limit:
            cmd.extend(["--limit-rate", speed_limit])
        # Only force MPEG-TS on non-clip HLS downloads; for Clip Trimmer (--download-sections),
        # fMP4 (.m4s) streams fail to write packets into mpegts (0-byte output / Invalid NAL unit size).
        if not is_clip:
            cmd.append("--hls-use-mpegts")
        if insecure_ssl:
            cmd.append("--no-check-certificates")

        # Turbo Multi-Connection Accelerator via aria2c (disabled during self-healing native fallback or clips)
        if req.turbo_mode and not is_clip and not force_native_downloader:
            cmd.extend([
                "--downloader", "dash,m3u8:native",
                "--downloader", "http,https,ftp:aria2c",
                "--downloader-args", "aria2c:-x 16 -s 16 -k 1M -j 16 --summary-interval=1"
            ])

        # Timestamp Clip Trimmer:
        # For HLS VOD manifests (.m3u8 / /hls/), slice the playlist locally so yt-dlp downloads
        # ONLY the exact segments natively (zero FFmpeg seek bugs, real progress bar, works on fMP4).
        is_hls_target = ".m3u8" in job.url.lower() or "/hls/" in job.url.lower()
        effective_target_url = job.url
        if is_clip:
            start_ts = raw_start if raw_start else "00:00:00"
            end_ts = raw_end if raw_end else "inf"
            effective_sliced = sliced_m3u8
            if effective_sliced is None and is_hls_target:
                s_sec = _parse_ts_to_seconds(raw_start) if raw_start else 0.0
                e_sec = _parse_ts_to_seconds(raw_end) if raw_end else None
                effective_sliced = _slice_hls_playlist_for_clip(
                    job.id, job.url, s_sec or 0.0, e_sec, req.quality, ref, cookies_enabled=(not bypass_cookies and req.cookies_enabled)
                )
            if effective_sliced and effective_sliced.exists():
                effective_target_url = effective_sliced.resolve().as_uri()
                cmd.extend(["--enable-file-urls", "--hls-prefer-native"])
            else:
                cmd.extend([
                    "--download-sections", f"*{start_ts}-{end_ts}",
                    "--downloader-args", "ffmpeg_i:-allowed_extensions ALL -allowed_segment_extensions ALL -extension_picky 0",
                ])

        # SponsorBlock & Chapter Processing
        if req.sponsorblock_remove:
            cmd.extend(["--sponsorblock-remove", "sponsor,selfpromo,interaction,intro,outro"])
        if req.embed_chapters:
            cmd.append("--embed-chapters")

        # YouTube extractor client selection for bypassing bot checks (cookie-aware)
        if using_cookies and (not req.player_client or req.player_client in ("default", "android,web,ios")):
            # Let yt-dlp use its native cookie-compatible default clients
            pass
        elif req.player_client and req.player_client != "default":
            cmd.extend(["--extractor-args", f"youtube:player_client={req.player_client}"])
        else:
            cmd.extend(["--extractor-args", "youtube:player_client=android,web,ios"])

        # Container & Format validation
        quality = req.quality
        is_audio = quality.startswith("audio-")

        if is_audio:
            audio_fmt = "mp3" if quality == "audio-mp3" else "m4a"
            if req.format_container.lower() in ["mp3", "m4a", "wav", "flac", "opus"]:
                audio_fmt = req.format_container.lower()
            cmd.extend([
                "-x",
                "--audio-format", audio_fmt,
                "--audio-quality", "0" if audio_fmt != "mp3" else "320K"
            ])
        else:
            video_fmt = req.format_container.lower() if req.format_container.lower() in ["mp4", "mkv", "webm"] else "mp4"
            if relaxed_format:
                cmd.extend([
                    "-f", "bv*+ba/b",
                    "--merge-output-format", video_fmt
                ])
            elif quality.isdigit():
                if video_fmt == "mp4":
                    cmd.extend([
                        "-f", f"bestvideo[vcodec^=avc1][height<={quality}]+bestaudio/bestvideo[vcodec^=h264][height<={quality}]+bestaudio/bestvideo[height<={quality}]+bestaudio/best[height<={quality}]/best",
                        "--merge-output-format", video_fmt
                    ])
                else:
                    cmd.extend([
                        "-f", f"bestvideo[height<={quality}]+bestaudio/best[height<={quality}]/best",
                        "--merge-output-format", video_fmt
                    ])
            else:
                if video_fmt == "mp4":
                    cmd.extend([
                        "-f", "bestvideo[vcodec^=avc1]+bestaudio/bestvideo[vcodec^=h264]+bestaudio/bestvideo+bestaudio/best",
                        "--merge-output-format", video_fmt
                    ])
                else:
                    cmd.extend([
                        "-f", "bestvideo+bestaudio/best",
                        "--merge-output-format", video_fmt
                    ])

            # Ensure faststart (moov atom at beginning) so MP4 files stream and play immediately in browsers.
            # Skip premature yt-dlp remux on HLS manifests so sanitize_media_container() can preserve A/V/subtitle sync across any missing segments.
            is_hls_target = ".m3u8" in job.url.lower() or "/hls/" in job.url.lower()
            if video_fmt == "mp4" and not is_hls_target:
                cmd.extend([
                    "--remux-video", "mp4",
                    "--postprocessor-args", "ffmpeg:-movflags +faststart"
                ])

        # Thumbnails & Subtitles
        if req.embed_thumbnail:
            cmd.extend(["--write-thumbnail", "--convert-thumbnails", "jpg"])
        if req.embed_subtitles and not is_audio:
            # Download manual and automatic English subtitles only (avoids fetching 20+ auto-dubbed tracks on YouTube)
            cmd.extend([
                "--write-subs",
                "--write-auto-subs",
                "--sub-langs", "en.*,en-orig,-live_chat",
                "--convert-subs", "srt",
                "--embed-subs",
                "--compat-options", "no-live-chat"
            ])

        # URL
        cmd.append(effective_target_url)
        return cmd

    async def _worker(self, worker_name: str):
        while self._running:
            try:
                job_id = await self.queue.get()
            except asyncio.CancelledError:
                break

            if job_id not in self.jobs:
                self.queue.task_done()
                continue

            job = self.jobs[job_id]
            if job.status in ("cancelled", "paused"):
                self.queue.task_done()
                continue

            req = getattr(job, "_request", None)
            if req is None and job.request_params:
                try:
                    req = DownloadRequest(**job.request_params)
                    setattr(job, "_request", req)
                except Exception:
                    req = DownloadRequest(urls=[job.url])
            elif req is None:
                req = DownloadRequest(urls=[job.url])

            job.status = "downloading"
            job.warning = None
            self._save_queue()
            await self.broadcast_status()
            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [{worker_name}] Starting download for Job #{job_id}: {job.url}")

            unsupported_url_detected = False
            expired_cdn_detected = False
            skipped_frags = 0
            captured_output_lines: List[str] = []
            return_code = 1

            # Self-healing retry parameters across transient blocks, stale cookies, aria2c failures, or fragment races
            impersonate_target: Optional[str] = "chrome"
            force_native_downloader = False
            bypass_cookies = False
            relaxed_format = False
            extra_referer: Optional[str] = None
            insecure_ssl = False
            concurrent_fragments = 4
            no_continue = False
            max_attempts = 4
            
            try:
                for attempt in range(max_attempts):
                    if job.status in ("cancelled", "paused") or not self._running:
                        break

                    unsupported_url_detected = False
                    skipped_frags = 0
                    captured_output_lines = []
                    # Pre-slice HLS VOD clip manifests off the asyncio event loop so network I/O never freezes Viddor
                    pre_sliced_m3u8: Optional[Path] = None
                    raw_s = (req.start_time or "").strip()
                    raw_e = (req.end_time or "").strip()
                    is_def_s = raw_s in ("", "0", "00", "0:00", "00:00", "0:00:00", "00:00:00")
                    if ((raw_s and not is_def_s) or raw_e) and (".m3u8" in job.url.lower() or "/hls/" in job.url.lower()):
                        s_sec = _parse_ts_to_seconds(raw_s) if raw_s else 0.0
                        e_sec = _parse_ts_to_seconds(raw_e) if raw_e else None
                        eff_ref = (req.custom_referer.strip() if req.custom_referer and req.custom_referer.strip() else "") or (extra_referer or "")
                        pre_sliced_m3u8 = await asyncio.to_thread(
                            _slice_hls_playlist_for_clip,
                            job.id,
                            job.url,
                            s_sec or 0.0,
                            e_sec,
                            req.quality,
                            eff_ref,
                            bool(not bypass_cookies and req.cookies_enabled),
                        )

                    cmd = self._build_command(
                        job,
                        req,
                        impersonate_target=impersonate_target,
                        force_native_downloader=force_native_downloader,
                        bypass_cookies=bypass_cookies,
                        relaxed_format=relaxed_format,
                        extra_referer=extra_referer,
                        insecure_ssl=insecure_ssl,
                        concurrent_fragments=concurrent_fragments,
                        no_continue=no_continue,
                        sliced_m3u8=pre_sliced_m3u8,
                    )

                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                        start_new_session=True
                    )
                    self.active_processes[job_id] = proc

                    last_broadcast_time = datetime.now().timestamp()
                    last_persist_time = last_broadcast_time
                    last_persisted_progress = job.progress
                    last_persisted_filepath = job.filepath
                    consec_frag_auth_errors = 0
                    last_prog_seen = job.progress

                    while True:
                        if job.status in ("cancelled", "paused"):
                            await self._terminate_job_process(proc)
                            break

                        line_bytes = await proc.stdout.readline()
                        if not line_bytes:
                            break
                        line = line_bytes.decode('utf-8', errors='replace').rstrip('\r\n')
                        
                        # Track output lines for error extraction
                        captured_output_lines.append(line)
                        if len(captured_output_lines) > 50:
                            captured_output_lines.pop(0)

                        # Stream line directly to terminal
                        await self.broadcast_log(f"[{job_id}] {line}")

                        # Detect unsupported URL or missing direct formats on generic embed pages
                        if "Unsupported URL" in line or (
                            "No video formats found" in line
                            and "youtube.com" not in job.url.lower()
                            and "youtu.be" not in job.url.lower()
                        ):
                            unsupported_url_detected = True

                        # Abort infinite retries if an ephemeral signed CDN stream link expires mid-download
                        if ("HTTP Error 403" in line or "HTTP Error 410" in line) and "Retrying fragment" in line:
                            consec_frag_auth_errors += 1
                            if consec_frag_auth_errors >= 12:
                                expired_cdn_detected = True
                                await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] CDN link expired mid-download (repeated 403/410 on fragments) — stopping stuck retries.")
                                await self._terminate_job_process(proc)
                                break

                        if "Skipping fragment " in line:
                            skipped_frags += 1

                        prog_match = PROGRESS_PATTERN.search(line)
                        if prog_match:
                            pct, total_str, spd, eta = prog_match.groups()
                            try:
                                job.progress = float(pct)
                                job.total_bytes_str = total_str
                                job.speed = spd
                                job.eta = eta
                            except ValueError:
                                pass
                        else:
                            aria2_match = ARIA2_PROGRESS_PATTERN.search(line)
                            if aria2_match:
                                done_b, total_b, pct_val, spd_val, eta_val = aria2_match.groups()
                                try:
                                    job.progress = float(pct_val)
                                    job.total_bytes_str = total_b
                                    job.speed = spd_val if spd_val.endswith("/s") else f"{spd_val}/s"
                                    job.eta = eta_val if eta_val else "--"
                                except ValueError:
                                    pass

                        if job.progress > last_prog_seen:
                            last_prog_seen = job.progress
                            consec_frag_auth_errors = 0

                        # Parse destination / filename (strip yt-dlp fragment suffixes like .part-Frag866)
                        dest_match = DESTINATION_PATTERN.search(line)
                        if dest_match:
                            raw_dest = dest_match.group(1).strip()
                            clean_dest = re.sub(r'\.part(?:-Frag\d+)?(?:\.part)?$', '', raw_dest, flags=re.IGNORECASE)
                            job.filename = os.path.basename(clean_dest)
                            job.filepath = clean_dest
                            job.relative_path = _compute_relative_path(clean_dest)
                            job.title = job.filename

                            # Check for live preview availability on the actual media or .part file
                            part_file = Path(clean_dest + ".part")
                            if part_file.exists() and part_file.stat().st_size > 1024 * 1024:
                                job.can_preview = True
                                job.part_filepath = job.relative_path or os.path.basename(clean_dest)
                            elif Path(clean_dest).exists() and Path(clean_dest).stat().st_size > 1024 * 1024:
                                job.can_preview = True
                                job.part_filepath = job.relative_path or os.path.basename(clean_dest)

                        aria2_dest_match = ARIA2_COMPLETE_PATTERN.search(line)
                        if aria2_dest_match:
                            raw_dest = aria2_dest_match.group(1).strip()
                            job.filename = os.path.basename(raw_dest)
                            job.filepath = raw_dest
                            job.relative_path = _compute_relative_path(raw_dest)
                            job.title = job.filename
                            job.progress = 100.0
                            job.can_preview = True

                        already_match = ALREADY_DOWNLOADED_PATTERN.search(line)
                        if already_match:
                            raw_dest = already_match.group(1).strip()
                            if not re.search(r'\.part(?:-Frag\d+)?(?:\.part)?$', raw_dest, flags=re.IGNORECASE):
                                job.filename = os.path.basename(raw_dest)
                                job.filepath = raw_dest
                                job.relative_path = _compute_relative_path(raw_dest)
                                job.title = job.filename
                                job.progress = 100.0
                                job.can_preview = True

                        merger_match = MERGER_PATTERN.search(line)
                        if merger_match:
                            job.status = "merging"
                            merged_dest = merger_match.group(1).strip()
                            job.filename = os.path.basename(merged_dest)
                            job.filepath = merged_dest
                            job.relative_path = _compute_relative_path(merged_dest)

                        # Throttle status updates to UI to avoid flooding websockets
                        now = datetime.now().timestamp()
                        if now - last_broadcast_time > 0.4:
                            last_broadcast_time = now
                            await self.broadcast_status()

                        # Periodically persist queue progress to disk (crash-safe) during long downloads
                        if now - last_persist_time >= 15.0 and (
                            job.progress != last_persisted_progress
                            or job.filepath != last_persisted_filepath
                        ):
                            last_persist_time = now
                            last_persisted_progress = job.progress
                            last_persisted_filepath = job.filepath
                            self._save_queue()

                    await proc.wait()
                    return_code = proc.returncode

                    if job_id in self.active_processes:
                        del self.active_processes[job_id]

                    if (
                        return_code == 0
                        or job.status in ("cancelled", "paused")
                        or unsupported_url_detected
                        or expired_cdn_detected
                        or attempt + 1 >= max_attempts
                    ):
                        break

                    err_blob = "\n".join(captured_output_lines).lower()

                    # Short-circuit pointless cookie/TLS retries when the signed URL token itself has expired
                    if "403" in err_blob or "forbidden" in err_blob:
                        exp_ts = _get_url_token_expiry(job.url)
                        if exp_ts is not None and exp_ts < datetime.now().timestamp():
                            expired_cdn_detected = True
                            break

                    using_cookies = bool(not bypass_cookies and req.cookies_enabled and COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0)
                    heal_reason = None

                    if any(k in err_blob for k in ("[errno 2]", "no such file or directory", ".part-frag")):
                        # Clean orphaned .part-Frag* temp files that cause yt-dlp resume FileNotFoundError races on virtiofs
                        if job.filepath:
                            base_fp = Path(re.sub(r'\.part(?:-Frag\d+)?(?:\.part)?$', '', job.filepath, flags=re.IGNORECASE))
                            if base_fp.parent.exists():
                                frag_prefix = base_fp.name + ".part-Frag"
                                for item in base_fp.parent.iterdir():
                                    if item.is_file() and item.name.startswith(frag_prefix):
                                        try:
                                            item.unlink()
                                        except Exception:
                                            pass
                        if concurrent_fragments > 1:
                            concurrent_fragments = 1
                            heal_reason = "HLS fragment resume race detected — cleared stray fragment files & switching to sequential fragment mode"
                        elif not no_continue:
                            # Stage 2: .ytdl resume metadata itself is desynced; reset partial state for a clean restart
                            if job.filepath:
                                base_fp = Path(re.sub(r'\.part(?:-Frag\d+)?(?:\.part)?$', '', job.filepath, flags=re.IGNORECASE))
                                for ext_s in (".part", ".ytdl"):
                                    stale = Path(str(base_fp) + ext_s)
                                    if stale.exists():
                                        try:
                                            stale.unlink()
                                        except Exception:
                                            pass
                            no_continue = True
                            heal_reason = "Corrupted resume state (.ytdl) detected — resetting partial cache for clean sequential download"
                    elif any(k in err_blob for k in ("certificate verify failed", "ssl:", "tlsv1", "unable to get local issuer certificate")) and not insecure_ssl:
                        insecure_ssl = True
                        heal_reason = "SSL certificate verification failed — retrying with relaxed certificate check"
                    elif any(k in err_blob for k in ("aria2c exited", "aria2")) and not force_native_downloader:
                        force_native_downloader = True
                        heal_reason = "aria2c transport interrupted — switching to resilient native downloader"
                    elif using_cookies and "private video" not in err_blob and "members-only" not in err_blob and any(
                        k in err_blob for k in ("requested format is not available", "n challenge", "only images are available", "sign in to confirm", "cookies are no longer valid", "http error 403")
                    ):
                        bypass_cookies = True
                        impersonate_target = "firefox"
                        heal_reason = "Stored cookies appear stale/rejected for this public stream — retrying without cookies & Firefox TLS profile"
                    elif any(k in err_blob for k in ("403", "forbidden", "cloudflare", "just a moment", "captcha", "429", "too many requests", "unable to download webpage", "http error 4", "connection reset", "timed out")):
                        changed = False
                        if impersonate_target == "chrome":
                            impersonate_target = "firefox"
                            changed = True
                        elif impersonate_target == "firefox":
                            impersonate_target = "safari"
                            changed = True
                        if not force_native_downloader:
                            force_native_downloader = True
                            changed = True
                        if not req.custom_referer and not extra_referer:
                            inferred = _origin_from_url(job.url)
                            if inferred:
                                extra_referer = inferred
                                changed = True
                        if changed:
                            heal_reason = f"Site blocked or throttled request — switching to {impersonate_target} TLS profile + native transport"
                    elif any(k in err_blob for k in ("requested format is not available", "no video formats found")) and not relaxed_format:
                        relaxed_format = True
                        heal_reason = "Preferred codec selector unavailable — retrying with universal best format selector"

                    if not heal_reason:
                        break

                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] [Self-Heal] {heal_reason}...")
                    job.status = "downloading"
                    await self.broadcast_status()
                    await asyncio.sleep(1.2)

                if job.status in ("cancelled", "paused"):
                    # Process was stopped intentionally by user
                    pass
                elif return_code == 0:
                    job.status = "merging"
                    job.progress = 99.0
                    job.eta = "Finalizing..."
                    self._save_queue()
                    await self.broadcast_status()

                    if job.filepath:
                        try:
                            fp = Path(job.filepath)
                            is_audio_job = req.quality.startswith("audio-")
                            if fp.exists() and not is_audio_job and fp.stat().st_size < 10 * 1024:
                                bad_sz = fp.stat().st_size
                                try:
                                    fp.unlink()
                                except Exception:
                                    pass
                                job.status = "failed"
                                job.speed = "--"
                                job.eta = "Failed"
                                job.error = (
                                    f"Downloaded video file is empty/invalid ({bad_sz} bytes). "
                                    "The source stream or clip range returned no playable frames."
                                )
                                await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] {job.error}")
                                self._save_queue()
                                await self.broadcast_status()
                                continue
                            if fp.exists():
                                # 1. Download any provided external companion subtitles (.vtt/.srt) off the event loop
                                effective_sub_urls: List[str] = []
                                for s_raw in (req.subtitle_urls or []):
                                    s_clean = str(s_raw).strip()
                                    if not s_clean or not (s_clean.lower().startswith("http://") or s_clean.lower().startswith("https://")):
                                        continue
                                    s_path_low = urlparse(s_clean).path.lower()
                                    if re.search(r'/(thumbs?|thumbnails?|sprites?|storyboards?|previews?)/', s_path_low) or re.search(
                                        r'(^|/)(thumbs?|thumbnails?|sprites?|storyboards?|bif|seek|preview)(?:[-_.]\w*)?\.(vtt|srt)$',
                                        s_path_low,
                                    ):
                                        continue
                                    effective_sub_urls.append(s_clean)

                                # Auto-probe common English subtitle filenames on Goldenkite /vd/<id>/... streams when none was supplied
                                auto_probed_subs = False
                                if not effective_sub_urls:
                                    vd_match = re.match(r'^(https?://[^/]+/vd/[^/]+)/', job.url.strip(), flags=re.IGNORECASE)
                                    if vd_match:
                                        vd_base = vd_match.group(1)
                                        effective_sub_urls = [
                                            f"{vd_base}/subs/{cand}"
                                            for cand in (
                                                "eng.vtt", "en.vtt", "english.vtt", "English.vtt",
                                                "en-US.vtt", "en-GB.vtt",
                                                "eng.srt", "en.srt", "english.srt", "English.srt",
                                                "English - English.vtt", "English - English.srt",
                                            )
                                        ]
                                        auto_probed_subs = True

                                if effective_sub_urls:
                                    _SRT_CUE_RE = re.compile(r'\d{1,2}:\d{2}:\d{2}[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[.,]\d{3}')
                                    _SRT_COMMA_RE = re.compile(r'(\d{1,2}:\d{2}:\d{2}),(\d{3})')

                                    def _normalize_to_webvtt(raw: bytes) -> Optional[bytes]:
                                        """Validates VTT/SRT bytes and normalizes SRT to clean WebVTT for HTML5 playback."""
                                        if not raw or len(raw) <= 20:
                                            return None
                                        text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
                                        head_low = text[:512].lstrip(" \t\r\n").lower()
                                        if head_low.startswith(("<!doctype", "<html")):
                                            return None
                                        if head_low.startswith("webvtt"):
                                            return text.encode("utf-8")
                                        if _SRT_CUE_RE.search(text[:4096]):
                                            converted = _SRT_COMMA_RE.sub(r'\1.\2', text.replace("\r\n", "\n").replace("\r", "\n"))
                                            return ("WEBVTT\n\n" + converted.lstrip("\n")).encode("utf-8")
                                        return None

                                    def _resolve_subtitle_catalog_json(raw: bytes, base_url: str) -> Optional[tuple]:
                                        """
                                        Handles JSON subtitle catalog endpoints (e.g. vidcore.io/wyzie?id=...)
                                        returning [{"display":"English","language":"en","url":"..."}, ...]
                                        and picks the best English (or first valid) track URL + label.
                                        """
                                        if not raw:
                                            return None
                                        stripped = raw.lstrip(b"\xef\xbb\xbf \t\r\n")
                                        if not stripped or stripped[:1] not in (b"[", b"{"):
                                            return None
                                        try:
                                            parsed = json.loads(stripped.decode("utf-8", errors="ignore"))
                                        except Exception:
                                            return None
                                        tracks = None
                                        if isinstance(parsed, list):
                                            tracks = parsed
                                        elif isinstance(parsed, dict):
                                            for k in ("subtitles", "tracks", "captions", "data", "results"):
                                                if isinstance(parsed.get(k), list):
                                                    tracks = parsed[k]
                                                    break
                                        if not tracks:
                                            return None
                                        best_score = -1
                                        best_item = None
                                        for item in tracks:
                                            if not isinstance(item, dict):
                                                continue
                                            u = item.get("url") or item.get("file") or item.get("src")
                                            if not u or not isinstance(u, str):
                                                continue
                                            full_u = urljoin(base_url, u.strip())
                                            if not (full_u.lower().startswith("http://") or full_u.lower().startswith("https://")):
                                                continue
                                            lang = str(item.get("language") or item.get("lang") or item.get("srclang") or "").strip().lower()
                                            disp = str(item.get("display") or item.get("label") or item.get("name") or "").strip()
                                            disp_low = disp.lower()
                                            is_eng = lang in ("en", "eng", "en-us", "en-gb") or lang.startswith("en-") or "english" in disp_low
                                            is_vtt = ".vtt" in full_u.lower()
                                            score = (20 if is_eng else 0) + (2 if is_vtt else 0) + (1 if disp else 0)
                                            if score > best_score:
                                                best_score = score
                                                best_item = (full_u, disp or (lang.upper() if lang else "English"))
                                        return best_item

                                    def _clean_subtitle_label(raw_stem: str, fallback: str) -> str:
                                        """Avoids Errno 36 (File name too long) when subtitle URLs use long opaque tokens."""
                                        cleaned = re.sub(r'[\\/:*?"<>|]+', '_', (raw_stem or "")).strip(" ._")
                                        if not cleaned or len(cleaned) > 32 or re.fullmatch(r'[A-Za-z0-9_-]{24,}', cleaned):
                                            return fallback
                                        return cleaned

                                    def _fetch_sub_bytes(enc_url: str, hdrs: dict, cks: dict, timeout_sec: int = 12) -> Optional[bytes]:
                                        data = None
                                        try:
                                            from curl_cffi import requests as cffi_requests
                                            try:
                                                c_resp = cffi_requests.get(enc_url, headers=hdrs, cookies=cks or None, impersonate="chrome", timeout=timeout_sec, verify=True)
                                                if 200 <= c_resp.status_code < 400:
                                                    data = c_resp.content[:5 * 1024 * 1024]
                                            except Exception:
                                                if not cks:
                                                    try:
                                                        c_resp = cffi_requests.get(enc_url, headers=hdrs, impersonate="chrome", timeout=timeout_sec, verify=False)
                                                        if 200 <= c_resp.status_code < 400:
                                                            data = c_resp.content[:5 * 1024 * 1024]
                                                    except Exception:
                                                        pass
                                        except Exception:
                                            data = None
                                        if data is None:
                                            req_hdrs = dict(hdrs)
                                            if cks:
                                                req_hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in cks.items())
                                            s_req = urllib.request.Request(enc_url, headers=req_hdrs)
                                            s_ctx = ssl.create_default_context()
                                            try:
                                                with urllib.request.urlopen(s_req, timeout=timeout_sec, context=s_ctx) as s_resp:
                                                    data = s_resp.read(5 * 1024 * 1024)
                                            except Exception:
                                                if cks:
                                                    raise
                                                insecure_ctx = ssl.create_default_context()
                                                insecure_ctx.check_hostname = False
                                                insecure_ctx.verify_mode = ssl.CERT_NONE
                                                with urllib.request.urlopen(s_req, timeout=timeout_sec, context=insecure_ctx) as s_resp:
                                                    data = s_resp.read(5 * 1024 * 1024)
                                        return data

                                    def _build_sub_req(raw_u: str):
                                        sp = urlparse(raw_u)
                                        safe_p = quote(unquote(sp.path), safe="/:@!$&'()*+,;=-._~")
                                        enc_u = urlunparse(sp._replace(path=safe_p))
                                        ref_u = (req.custom_referer.strip() if req.custom_referer and req.custom_referer.strip() else "") or _origin_from_url(enc_u) or _origin_from_url(job.url) or job.url
                                        hdrs = {
                                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
                                            "Referer": ref_u,
                                        }
                                        orig_u = _origin_from_url(ref_u)
                                        if orig_u:
                                            hdrs["Origin"] = orig_u
                                        cks = _load_cookies_for_url(enc_u) if req.cookies_enabled else {}
                                        return sp, enc_u, hdrs, cks

                                    if auto_probed_subs:
                                        # Probe all candidate filenames concurrently and pick the highest-priority valid subtitle
                                        from concurrent.futures import ThreadPoolExecutor
                                        def _probe_one(cand_url: str):
                                            try:
                                                sp, enc_u, hdrs, cks = _build_sub_req(cand_url)
                                                data = _fetch_sub_bytes(enc_u, hdrs, cks, timeout_sec=5)
                                                vtt_data = _normalize_to_webvtt(data) if data else None
                                                if vtt_data:
                                                    return (sp, vtt_data)
                                            except Exception:
                                                pass
                                            return None

                                        def _probe_all():
                                            with ThreadPoolExecutor(max_workers=6) as ex:
                                                results = list(ex.map(_probe_one, effective_sub_urls))
                                            return next((r for r in results if r is not None), None)

                                        found = await asyncio.to_thread(_probe_all)
                                        if found:
                                            sub_parsed, vtt_bytes = found
                                            stem_label = _clean_subtitle_label(unquote(Path(sub_parsed.path).stem), "English")
                                            target_sub_file = fp.parent / f"{fp.stem}.{stem_label}.vtt"
                                            with open(target_sub_file, "wb") as sf:
                                                sf.write(vtt_bytes)
                                            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Auto-detected companion subtitle: {target_sub_file.name}")
                                    else:
                                        for sub_idx, sub_item in enumerate(effective_sub_urls):
                                            try:
                                                sub_url = str(sub_item).strip()
                                                sub_parsed, encoded_sub_url, sub_headers, sub_cookies = _build_sub_req(sub_url)
                                                sub_bytes = await asyncio.to_thread(_fetch_sub_bytes, encoded_sub_url, sub_headers, sub_cookies)
                                                catalog_label = None

                                                # If the URL returned a JSON subtitle catalog (e.g. /wyzie?id=...), resolve the English track
                                                if sub_bytes:
                                                    resolved_cat = _resolve_subtitle_catalog_json(sub_bytes, encoded_sub_url)
                                                    if resolved_cat:
                                                        cat_url, catalog_label = resolved_cat
                                                        sub_parsed, encoded_sub_url, sub_headers, sub_cookies = _build_sub_req(cat_url)
                                                        sub_bytes = await asyncio.to_thread(_fetch_sub_bytes, encoded_sub_url, sub_headers, sub_cookies)

                                                vtt_bytes = _normalize_to_webvtt(sub_bytes) if sub_bytes else None
                                                if not vtt_bytes:
                                                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] External subtitle skipped: server did not return valid VTT/SRT content")
                                                else:
                                                    fallback_lbl = catalog_label or ("English" if sub_idx == 0 else f"track_{sub_idx + 1}")
                                                    stem_label = _clean_subtitle_label(
                                                        catalog_label or unquote(Path(sub_parsed.path).stem),
                                                        fallback_lbl,
                                                    )
                                                    target_sub_file = fp.parent / f"{fp.stem}.{stem_label}.vtt"
                                                    with open(target_sub_file, "wb") as sf:
                                                        sf.write(vtt_bytes)
                                                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Saved companion subtitle: {target_sub_file.name}")
                                            except Exception as sub_err:
                                                await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] External subtitle download skipped: {sub_err}")

                                # 2. Sanitize disguised CDN headers & apply MP4 FastStart before surfacing as completed
                                job.eta = "Optimizing MP4..."
                                await self.broadcast_status()
                                was_sanitized = await asyncio.to_thread(
                                    sanitize_media_container,
                                    fp,
                                    skipped_frags > 0,
                                    lambda p: self._register_ffmpeg_proc(job_id, p),
                                )
                                if was_sanitized:
                                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Sanitized disguised streaming headers & applied FastStart for instant browser playback.")

                                # 3. Ensure English audio priority & web codec compatibility
                                if job.status in ("cancelled", "paused"):
                                    continue
                                job.eta = "Checking codecs..."
                                await self.broadcast_status()
                                opt_res = await asyncio.to_thread(
                                    optimize_audio_and_language_priority,
                                    fp,
                                    lambda p: self._register_ffmpeg_proc(job_id, p),
                                )
                                if opt_res.get("modified"):
                                    reasons = []
                                    if opt_res.get("english_prioritized"):
                                        reasons.append("Prioritized English audio as primary track (Track 0 Default)")
                                    if opt_res.get("transcoded"):
                                        reasons.append("Converted audio to web-compatible AAC for browser playback")
                                    if opt_res.get("video_transcoded"):
                                        reasons.append("Transcoded HEVC video to web-compatible H.264")
                                    summary = "; ".join(reasons) if reasons else "Optimized audio streams"
                                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] {summary}.")

                                # 3b. Inspect MP4 timeline integrity & multi-point decode health
                                integrity = await asyncio.to_thread(inspect_mp4_integrity, fp)
                                decode_health = await asyncio.to_thread(probe_stream_decode_health, fp)
                                if skipped_frags > 0 or integrity.get("has_gaps") or not decode_health.get("ok", True):
                                    warn_parts = []
                                    if skipped_frags > 0:
                                        warn_parts.append(f"{skipped_frags} unavailable/404 upstream CDN segment(s)")
                                    if integrity.get("has_gaps"):
                                        warn_parts.append(
                                            f"{integrity['video_gaps']} timeline gap(s) totaling ~{round(integrity['video_gap_sec'])}s"
                                        )
                                    if not decode_health.get("ok", True):
                                        pts = ", ".join(decode_health.get("corrupt_points", []))
                                        warn_parts.append(f"corrupt/unreadable frames detected near {pts}")
                                    job.warning = (
                                        f"Partial or damaged video ({'; '.join(warn_parts)}). "
                                        "If playback stops or skips, re-download cleanly (or use Clip Trimmer for the damaged section)."
                                    )
                                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Warning: {job.warning}")
                                else:
                                    job.warning = None

                                # 4. Normalize platform thumbnails and extract browser WebVTT subtitles off the event loop
                                job.eta = "Generating preview..."
                                await self.broadcast_status()
                                from .storage import normalize_and_find_thumbnail, ensure_video_thumbnail, find_or_extract_web_subtitles, invalidate_files_cache
                                await asyncio.to_thread(normalize_and_find_thumbnail, fp)
                                await asyncio.to_thread(ensure_video_thumbnail, fp)
                                await asyncio.to_thread(find_or_extract_web_subtitles, fp)

                                # 5. Clean up intermediate temporary part files owned exclusively by this media stem
                                from .storage import _belongs_to_stem, _collect_media_stems
                                parent = fp.parent
                                sibling_stems = _collect_media_stems(parent)
                                sibling_stems.discard(fp.stem)
                                for item in parent.iterdir():
                                    if item.is_file() and item != fp and _belongs_to_stem(item.name, fp.stem, sibling_stems):
                                        suffix_lower = item.suffix.lower()
                                        if suffix_lower in [".part", ".ytdl", ".temp", ".tmp", ".ttml"]:
                                            try:
                                                item.unlink()
                                            except Exception:
                                                pass
                                invalidate_files_cache()
                        except Exception as pp_err:
                            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Post-processing warning: {pp_err}")

                    if job.status not in ("cancelled", "paused"):
                        has_output_file = bool(job.filepath and Path(job.filepath).exists() and Path(job.filepath).stat().st_size > 0)
                        if not has_output_file and not req.download_playlist:
                            job.status = "failed"
                            job.speed = "--"
                            job.eta = "Failed"
                            job.error = "Download exited without producing a playable output file. Check the terminal logs for details."
                            await self._save_queue_async()
                            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] {job.error}")
                        else:
                            job.status = "completed"
                            job.progress = 100.0
                            job.eta = "Done"
                            job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            await self._save_queue_async()
                            from .storage import invalidate_files_cache
                            invalidate_files_cache()
                            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Download finished & ready for playback.")
                elif unsupported_url_detected:
                    # Attempt automatic fallback extraction from page HTML
                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Attempting automatic embedded video source extraction from webpage...")
                    extracted = await extract_embedded_media_url(job.url, req.custom_referer, req.cookies_enabled)
                    if extracted and extracted.get("url") and extracted.get("url") != job.url:
                        media_link = extracted["url"]
                        page_ref = extracted["referer"]
                        if extracted.get("preserve_title") and extracted.get("title") and not (req.custom_title and req.custom_title.strip()):
                            req.custom_title = extracted["title"]
                        await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Extracted direct stream: {media_link}")
                        job.url = media_link
                        req.custom_referer = page_ref
                        job.status = "queued"
                        job.error = None
                        self._save_queue()
                        await self.queue.put(job_id)
                        await self.broadcast_status()
                        continue
                    else:
                        job.status = "failed"
                        job.error = "Site loads player dynamically via JavaScript. To download, open browser DevTools -> Network -> search '.m3u8' and paste the stream link."
                        self._save_queue()
                        await self.broadcast_log(f"[{job_id}] Tip: Site loads player dynamically. Inspect browser Network tab for '.m3u8' or direct video link.")
                elif expired_cdn_detected:
                    exp_ts = _get_url_token_expiry(job.url)
                    job.status = "failed"
                    if exp_ts is not None and exp_ts < datetime.now().timestamp():
                        job.error = _format_expired_token_error(exp_ts)
                    else:
                        job.error = "CDN Stream Link Expired (403 Forbidden) mid-download. Click 'Refresh Link' and paste a fresh stream link from the same server to resume."
                    await self._save_queue_async()
                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Download stopped: {job.error}")
                else:
                    clean_err = extract_clean_error_message(captured_output_lines, return_code, target_url=job.url)
                    job.status = "failed"
                    job.error = clean_err
                    self._save_queue()
                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Download failed: {clean_err}")

            except Exception as e:
                if job.status not in ("cancelled", "paused"):
                    job.status = "failed"
                    job.error = str(e)
                    self._save_queue()
                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Exception: {str(e)}")
            finally:
                if job_id in self.active_processes:
                    del self.active_processes[job_id]
                self.active_ffmpeg_procs.pop(job_id, None)
                self._cleanup_clip_files(job_id)
                await self.broadcast_status()
                self.queue.task_done()

# Global singleton
manager = DownloadManager()
