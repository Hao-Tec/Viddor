import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Set
from urllib.parse import quote, unquote
from .config import DOWNLOAD_DIR
from .models import StorageInfo, FileItem

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv", ".ts"}
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".opus", ".flac", ".aac", ".ogg"}
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS

def format_seconds(seconds: float) -> str:
    s = int(round(seconds))
    h = s // 3600
    m = (s % 3600) // 60
    sec = s % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{sec:02d}"
    return f"{m:02d}:{sec:02d}"

def calculate_action_seek_position(duration: float, cycle: int = 1) -> float:
    """
    Calculates a non-repeating, low-discrepancy seek position across the runtime using
    the golden ratio conjugate (Weyl sequence). Every integer cycle produces a distinct
    scene position maximizing visual distance from previous frames.
    For movies, seeks are focused on high-action early-to-mid sections (90s - 1200s)
    to enable near-instantaneous keyframe extraction without virtiofs demux lag.
    """
    GOLDEN_RATIO = 0.6180339887498949
    if cycle <= 0:
        fraction = 0.15
    else:
        fraction = (cycle * GOLDEN_RATIO) % 1.0

    if duration >= 600.0:
        # Movies: focus on 90s (past studio logos) to 1200s (20 mins, high octane opening scenes)
        # for blazing fast 1-3 second keyframe extraction across virtual/mounted filesystems
        start_bound = max(90.0, duration * 0.03)
        end_bound = max(start_bound + 120.0, min(duration * 0.22, 1200.0))
        return start_bound + fraction * (end_bound - start_bound)
    elif duration >= 60.0:
        # Medium videos: skip first 5% and last 10%
        start_bound = max(5.0, duration * 0.05)
        end_bound = max(start_bound + 10.0, duration * 0.85)
        return start_bound + fraction * (end_bound - start_bound)
    elif duration >= 12.0:
        return max(2.0, min(duration * (0.15 + fraction * 0.65), duration - 2.0))
    elif duration >= 4.0:
        return max(1.0, min(duration * fraction, duration - 0.5))
    return 0.5

def extract_video_frame(filepath: Path, seek_pos: float, target_thumb: Path) -> Optional[Path]:
    """
    Extracts a high-quality video frame at seek_pos using FFmpeg with fast keyframe seek.
    If seek_pos exceeds the readable data stream (e.g. truncated CDN rip), automatically
    falls back to earlier safe seek positions so thumbnail generation never fails.
    """
    candidates = [seek_pos, seek_pos * 0.65, seek_pos * 0.35, 90.0, 15.0]
    for attempt_seek in candidates:
        if attempt_seek < 0.5:
            attempt_seek = 0.5
        cmd = [
            "ffmpeg", "-y",
            "-noaccurate_seek",
            "-ss", f"{attempt_seek:.2f}",
            "-an", "-sn", "-dn",
            "-i", str(filepath),
            "-frames:v", "1",
            "-update", "1",
            "-q:v", "2",
            str(target_thumb)
        ]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
            if target_thumb.exists() and target_thumb.stat().st_size > 1024:
                return target_thumb
        except Exception:
            pass

    return None

def regenerate_video_thumbnail_frame(filepath: Path, cycle: int = 1) -> tuple[Optional[Path], float]:
    """
    Regenerates a video thumbnail with an infinite non-repeating Weyl sequence,
    returning both the generated thumbnail path and the seek position in seconds.
    """
    target_thumb = filepath.with_suffix(".jpg")
    try:
        probe_cmd = [
            "ffprobe", "-v", "error",
            "-probesize", "5M", "-analyzeduration", "5M",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(filepath)
        ]
        probe_res = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=30)
        duration = 0.0
        try:
            duration = float(probe_res.stdout.strip())
        except (ValueError, TypeError):
            duration = 0.0

        seek_pos = calculate_action_seek_position(duration, cycle)
        thumb = extract_video_frame(filepath, seek_pos, target_thumb)
        if thumb and thumb.exists():
            invalidate_files_cache()
        return thumb, seek_pos
    except Exception:
        return None, 0.0
def normalize_and_find_thumbnail(filepath: Path) -> Optional[Path]:
    """
    Finds existing companion thumbnail for a media file.
    Inspects and auto-converts raw .img/.image files to standard .jpg so the
    real platform preview image is preserved and never overwritten by video snapshots.
    """
    stem = filepath.stem
    parent = filepath.parent

    # 1. Check for raw .img/.image files downloaded from CDNs
    for cand in [filepath.with_suffix(".img"), filepath.with_suffix(".image"), parent / f"{stem}.img", parent / f"{stem}.image"]:
        if cand.exists() and cand.is_file():
            try:
                with open(cand, "rb") as f:
                    hdr = f.read(32)
                real_ext = None
                if hdr.startswith(b"\xff\xd8\xff"):
                    real_ext = ".jpg"
                elif hdr.startswith(b"\x89PNG"):
                    real_ext = ".png"
                elif hdr.startswith(b"RIFF") and b"WEBP" in hdr:
                    real_ext = ".webp"
                if real_ext:
                    proper_thumb = cand.with_suffix(real_ext)
                    if cand != proper_thumb:
                        cand.replace(proper_thumb)
                    return proper_thumb
            except Exception:
                pass

    # 2. Check standard companion image extensions
    for ext in [".jpg", ".webp", ".png", ".jpeg"]:
        candidate = filepath.with_suffix(ext)
        if candidate.exists() and candidate.stat().st_size > 1024:
            return candidate

    return None

def ensure_video_thumbnail(filepath: Path, force_regenerate: bool = False, cycle: int = 0) -> Optional[Path]:
    """
    Ensures a companion thumbnail exists for a video file.
    Prioritizes original platform thumbnails unless force_regenerate is requested.
    """
    if not force_regenerate:
        existing = normalize_and_find_thumbnail(filepath)
        if existing and existing.stat().st_size > 4096:
            return existing

    thumb, _ = regenerate_video_thumbnail_frame(filepath, cycle)
    return thumb

def find_existing_web_subtitles(filepath: Path) -> Optional[Path]:
    """
    Rapidly finds existing companion WebVTT subtitles (.vtt) without executing FFmpeg.
    Ensures zero blocking delay when listing downloaded media library items.
    """
    stem = filepath.stem
    parent = filepath.parent
    try:
        # Check direct companion .vtt
        direct_vtt = filepath.with_suffix(".vtt")
        if direct_vtt.exists() and direct_vtt.stat().st_size > 0:
            return direct_vtt

        prefix = stem + "."
        for item in parent.iterdir():
            if item.is_file() and item.suffix.lower() == ".vtt":
                if item.name == f"{stem}.vtt" or item.name.startswith(prefix) or item.stem == stem:
                    if item.stat().st_size > 0:
                        return item
    except Exception:
        pass
    return None

def find_or_extract_web_subtitles(filepath: Path) -> Optional[Path]:
    """
    Finds or converts companion subtitles to WebVTT format for browser playback.
    If subtitles were embedded inside the video container, extracts a WebVTT track.
    """
    stem = filepath.stem
    parent = filepath.parent

    # 1. Check for existing .vtt companion files (exact or language-tagged: .en.vtt, .English.vtt, etc.)
    prefix = stem + "."
    for item in parent.iterdir():
        if item.is_file() and item.suffix.lower() == ".vtt":
            if item.name == f"{stem}.vtt" or item.name.startswith(prefix) or item.stem == stem:
                if item.stat().st_size > 0:
                    return item

    # 2. Convert existing .srt companion files to .vtt for browser support
    for cand in [filepath.with_suffix(".srt"), parent / f"{stem}.en.srt", parent / f"{stem}.en-US.srt"]:
        if cand.exists() and cand.stat().st_size > 0:
            vtt_target = cand.with_suffix(".vtt")
            try:
                cmd = ["ffmpeg", "-y", "-i", str(cand), str(vtt_target)]
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                if vtt_target.exists() and vtt_target.stat().st_size > 0:
                    return vtt_target
            except Exception:
                pass

    # 3. If subtitles are embedded inside the media container, extract to companion .vtt
    vtt_target = filepath.with_suffix(".vtt")
    try:
        cmd = ["ffmpeg", "-y", "-i", str(filepath), "-map", "0:s:0", str(vtt_target)]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        if res.returncode == 0 and vtt_target.exists() and vtt_target.stat().st_size > 0:
            return vtt_target
        elif vtt_target.exists():
            vtt_target.unlink()
    except Exception:
        pass

    return None

_VTT_TS_RE = re.compile(r'(?:(\d+):)?(\d{2}):(\d{2})\.(\d{3})')
_VTT_CUE_LINE_RE = re.compile(
    r'^((?:\d+:)?\d{2}:\d{2}\.\d{3})(\s*-->\s*)((?:\d+:)?\d{2}:\d{2}\.\d{3})(.*)$'
)

def _vtt_ts_to_seconds(ts: str) -> float:
    m = _VTT_TS_RE.fullmatch(ts.strip())
    if not m:
        return 0.0
    h = int(m.group(1) or 0)
    mi = int(m.group(2))
    s = int(m.group(3))
    ms = int(m.group(4))
    return h * 3600 + mi * 60 + s + (ms / 1000.0)

def _seconds_to_vtt_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    total_ms = int(round(sec * 1000))
    h, rem = divmod(total_ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"

def shift_webvtt_subtitles(
    sub_path: Path,
    offset_seconds: float = 0.0,
    speed_factor: float = 1.0,
    anchor_seconds: float = 0.0,
) -> dict:
    """
    Permanently shifts and/or speed-scales every WebVTT cue timestamp:
      new_t = anchor_seconds + (t - anchor_seconds) * speed_factor + offset_seconds
    (e.g., speed_factor=1.04270833 converts 25fps PAL subtitles to 23.976fps).
    Writes atomically with fsync so sudden power loss cannot corrupt the file.
    """
    raw_text = sub_path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out_lines: List[str] = []
    shifted_cues = 0
    first_before: Optional[float] = None
    first_after: Optional[float] = None

    for line in lines:
        m = _VTT_CUE_LINE_RE.match(line.strip())
        if m:
            start_s = _vtt_ts_to_seconds(m.group(1))
            end_s = _vtt_ts_to_seconds(m.group(3))
            dur = max(0.05, (end_s - start_s) * speed_factor)
            new_start = max(0.0, anchor_seconds + (start_s - anchor_seconds) * speed_factor + offset_seconds)
            new_end = max(new_start + min(dur, 0.25), anchor_seconds + (end_s - anchor_seconds) * speed_factor + offset_seconds)
            if first_before is None:
                first_before = round(start_s, 3)
                first_after = round(new_start, 3)
            out_lines.append(f"{_seconds_to_vtt_ts(new_start)}{m.group(2)}{_seconds_to_vtt_ts(new_end)}{m.group(4)}")
            shifted_cues += 1
        else:
            out_lines.append(line)

    if shifted_cues == 0:
        raise ValueError("No valid WebVTT subtitle cues found to shift.")

    if not out_lines or not out_lines[0].strip().upper().startswith("WEBVTT"):
        out_lines.insert(0, "")
        out_lines.insert(0, "WEBVTT")

    tmp_path = sub_path.with_name(sub_path.name + ".tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out_lines))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, sub_path)
    if os.name == "posix":
        try:
            dir_fd = os.open(str(sub_path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass

    return {
        "shifted_cues": shifted_cues,
        "offset_seconds": round(float(offset_seconds), 3),
        "speed_factor": round(float(speed_factor), 6),
        "anchor_seconds": round(float(anchor_seconds), 3),
        "first_cue_before": first_before,
        "first_cue_after": first_after,
    }

def _extract_first_dialogue_cues(sub_path: Path, limit: int = 8) -> List[tuple]:
    """Extracts the first spoken dialogue cues (skipping pure [SFX]/♪/music annotations)."""
    raw_text = sub_path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    blocks = re.split(r'\r?\n\s*\r?\n', raw_text.replace("\r\n", "\n"))
    cues: List[tuple] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        ts_idx = next((i for i, ln in enumerate(lines) if _VTT_CUE_LINE_RE.match(ln)), -1)
        if ts_idx == -1:
            continue
        m = _VTT_CUE_LINE_RE.match(lines[ts_idx])
        text_body = " ".join(lines[ts_idx + 1:])
        plain = re.sub(r'<[^>]+>', '', text_body).strip()
        # Skip pure sound-effect / music cues
        cleaned_dialogue = re.sub(r'[\[\(][^\]\)]*[\]\)]', '', plain).replace('♪', '').replace('♫', '').strip(" -_.,:;")
        if len(cleaned_dialogue) < 3:
            continue
        start_s = _vtt_ts_to_seconds(m.group(1))
        end_s = _vtt_ts_to_seconds(m.group(3))
        cues.append((start_s, end_s, plain[:60]))
        if len(cues) >= limit:
            break
    return cues

def detect_subtitle_audio_offset(video_path: Path, sub_path: Path) -> dict:
    """
    Smart Auto-Sync analyzer:
    Compares the first spoken dialogue cue in the WebVTT file against real
    audio speech/activity onsets detected with FFmpeg `silencedetect` in a
    focused window around that cue (fast: runs in ~1-2 seconds).
    """
    cues = _extract_first_dialogue_cues(sub_path, limit=6)
    if not cues:
        return {
            "suggested_offset": 0.0,
            "confidence": "low",
            "first_cue_time": None,
            "detected_speech_time": None,
            "reason": "No spoken dialogue cues found in subtitle file.",
        }

    first_cue_start, _, first_cue_text = cues[0]
    win_start = max(0.0, first_cue_start - 15.0)
    win_dur = 45.0

    # Use fast input seeking (-ss before -i) + audio-only decode so even 7 GB movies scan quickly
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats",
        "-probesize", "1M", "-analyzeduration", "1M",
        "-ss", f"{win_start:.2f}",
        "-t", f"{win_dur:.2f}",
        "-i", str(video_path),
        "-vn", "-sn",
        "-af", "silencedetect=noise=-32dB:d=0.30",
        "-f", "null", "-"
    ]
    proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=45)
    stderr_out = proc.stderr or ""

    # Collect silence_end timestamps (each marks a transition from silence into sound/speech)
    onsets: List[float] = []
    for m in re.finditer(r'silence_end:\s*([0-9.]+)', stderr_out):
        try:
            onsets.append(win_start + float(m.group(1)))
        except ValueError:
            pass

    if not onsets:
        return {
            "suggested_offset": 0.0,
            "confidence": "low",
            "first_cue_time": round(first_cue_start, 2),
            "detected_speech_time": None,
            "reason": "Continuous audio detected near the first line (music/background score); use 'Line Starts Now' while playing for exact sync.",
        }

    # Score candidate onsets against the first several dialogue cues
    # Prefer the onset closest to first_cue_start within [-12s, +15s] that aligns best with subsequent cues
    candidates = [t for t in onsets if -12.0 <= (t - first_cue_start) <= 15.0]
    if not candidates:
        candidates = onsets

    def _score_offset(delta: float) -> float:
        # Reward onsets that align multiple dialogue cues with nearby silence_end transitions
        score = 0.0
        for cue_s, _, _ in cues:
            shifted = cue_s + delta
            nearest = min(abs(shifted - on) for on in onsets)
            if nearest <= 0.6:
                score += 3.0
            elif nearest <= 1.2:
                score += 1.5
            elif nearest <= 2.0:
                score += 0.5
        # Slight penalty for very large jumps when tie-breaking
        score -= abs(delta) * 0.08
        return score

    best_onset = max(candidates, key=lambda t: _score_offset(t - first_cue_start))
    raw_offset = best_onset - first_cue_start
    suggested = round(raw_offset * 10.0) / 10.0  # nearest 0.1s

    # Compute match confidence
    aligned_hits = sum(
        1 for cue_s, _, _ in cues
        if min(abs((cue_s + raw_offset) - on) for on in onsets) <= 1.0
    )
    if aligned_hits >= 3 and abs(suggested) <= 12.0:
        confidence = "high"
    elif aligned_hits >= 2 and abs(suggested) <= 15.0:
        confidence = "medium"
    else:
        confidence = "low"

    sign = "+" if suggested >= 0 else ""
    reason = (
        f"First line (\"{first_cue_text}\") is at {format_seconds(first_cue_start)}, "
        f"nearest audio onset at {format_seconds(best_onset)} ({sign}{suggested:.1f}s)."
    )
    return {
        "suggested_offset": suggested,
        "confidence": confidence,
        "first_cue_time": round(first_cue_start, 2),
        "detected_speech_time": round(best_onset, 2),
        "aligned_cues": aligned_hits,
        "reason": reason,
    }

def format_bytes(size: float) -> str:
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if abs(size) < 1024.0:
            return f"{size:3.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"

_cached_storage: Optional[StorageInfo] = None
_cached_storage_time: float = 0.0
STORAGE_CACHE_TTL: float = 3.0


def get_storage_info(bypass_cache: bool = False) -> StorageInfo:
    global _cached_storage, _cached_storage_time
    import time
    now = time.time()
    if not bypass_cache and _cached_storage is not None and (now - _cached_storage_time) < STORAGE_CACHE_TTL:
        return _cached_storage

    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    
    # Disk usage for the volume containing DOWNLOAD_DIR
    total, used, free = shutil.disk_usage(DOWNLOAD_DIR)
    
    # Calculate size used by Viddor downloads and count actual media items
    downloads_bytes = 0
    total_files = 0
    media_files_count = 0
    for root, _, files in os.walk(DOWNLOAD_DIR):
        for f in files:
            fp = os.path.join(root, f)
            try:
                stat = os.stat(fp)
                downloads_bytes += stat.st_size
                total_files += 1
                if Path(f).suffix.lower() in MEDIA_EXTENSIONS:
                    low_f = f.lower()
                    if not (
                        '.temp.' in low_f or '.part' in low_f or '.tmp.' in low_f or '.opt_temp.' in low_f
                        or re.search(r'_(?:faststart|fixed|web)\.(mp4|mkv|webm|mov)$', f, re.I)
                        or re.search(r'\.(f\d+|faudio[a-z0-9_-]*)\.(mp4|mkv|webm|m4a|mp3)$', f, re.I)
                    ):
                        media_files_count += 1
            except OSError:
                pass
                
    percent_used = round((used / total) * 100, 2) if total > 0 else 0.0
    percent_downloads = round((downloads_bytes / total) * 100, 2) if total > 0 else 0.0
    
    res = StorageInfo(
        total_disk_bytes=total,
        used_disk_bytes=used,
        free_disk_bytes=free,
        downloads_bytes=downloads_bytes,
        total_files=media_files_count,  # Report actual media files matching the library list!
        all_files_count=total_files,    # Complete file count including thumbnails and subtitles
        total_disk_str=format_bytes(total),
        used_disk_str=format_bytes(used),
        free_disk_str=format_bytes(free),
        downloads_size_str=format_bytes(downloads_bytes),
        percent_used=percent_used,
        percent_downloads=percent_downloads
    )
    _cached_storage = res
    _cached_storage_time = now
    return res

_cached_files: Optional[List[FileItem]] = None
_cached_time: float = 0.0
FILES_CACHE_TTL: float = 2.5

def invalidate_files_cache():
    global _cached_files, _cached_time, _cached_storage, _cached_storage_time
    _cached_files = None
    _cached_time = 0.0
    _cached_storage = None
    _cached_storage_time = 0.0

def list_downloaded_files(bypass_cache: bool = False) -> List[FileItem]:
    global _cached_files, _cached_time
    import time
    now = time.time()
    if not bypass_cache and _cached_files is not None and (now - _cached_time) < FILES_CACHE_TTL:
        return _cached_files

    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    items: List[FileItem] = []
    
    for root, _, files in os.walk(DOWNLOAD_DIR):
        file_set = set(files)
        root_path = Path(root)
        try:
            rel_root = root_path.relative_to(DOWNLOAD_DIR)
        except ValueError:
            rel_root = Path(".")

        for file in files:
            suffix = Path(file).suffix.lower()
            if suffix not in MEDIA_EXTENSIONS:
                continue

            # Exclude intermediate yt-dlp & FFmpeg remux temporary files
            low_file = file.lower()
            if '.temp.' in low_file or '.part' in low_file or '.tmp.' in low_file or '.opt_temp.' in low_file:
                continue
            if re.search(r'_(?:faststart|fixed|web)\.(mp4|mkv|webm|mov)$', file, re.I):
                continue
            if re.search(r'\.(f\d+|faudio[a-z0-9_-]*)\.(mp4|mkv|webm|m4a|mp3)$', file, re.I):
                continue
                
            filepath = root_path / file
            try:
                stat = filepath.stat()
                rel_path = filepath.relative_to(DOWNLOAD_DIR).as_posix()
                is_video = suffix in VIDEO_EXTENSIONS
                is_audio = suffix in AUDIO_EXTENSIONS
                stem = filepath.stem

                # Instant in-memory check for companion thumbnail with accurate file mtime
                thumb_url = None
                for ext in [".jpg", ".webp", ".png", ".jpeg"]:
                    cand_name = f"{stem}{ext}"
                    if cand_name in file_set:
                        rel_thumb = (rel_root / cand_name).as_posix() if rel_root != Path(".") else cand_name
                        cand_file = root_path / cand_name
                        try:
                            t_mtime = int(cand_file.stat().st_mtime)
                        except Exception:
                            t_mtime = int(stat.st_mtime)
                        thumb_url = f"/api/files/raw/{quote(rel_thumb, safe='/')}?t={t_mtime}"
                        break

                # Instant in-memory check for companion web subtitles (.vtt), matching exact stem or stem.* and preferring English
                sub_url = None
                if is_video:
                    vtt_matches = [
                        c for c in file_set
                        if c.lower().endswith(".vtt") and (c.lower() == f"{stem.lower()}.vtt" or c.startswith(f"{stem}."))
                    ]
                    if vtt_matches:
                        vtt_matches.sort(key=lambda n: (0 if ("en" in n.lower() or "english" in n.lower()) else 1, n))
                        rel_sub = (rel_root / vtt_matches[0]).as_posix() if rel_root != Path(".") else vtt_matches[0]
                        sub_url = f"/api/files/raw/{quote(rel_sub, safe='/')}"
                        
                mime = "video/mp4" if suffix == ".mp4" else \
                       "video/webm" if suffix == ".webm" else \
                       "video/x-matroska" if suffix == ".mkv" else \
                       "audio/mpeg" if suffix == ".mp3" else \
                       "audio/mp4" if suffix == ".m4a" else "application/octet-stream"
                
                # Determine category from subfolder
                category = None
                if root_path != DOWNLOAD_DIR:
                    category = rel_root.as_posix()

                items.append(FileItem(
                    name=file,
                    relative_path=rel_path,
                    size=stat.st_size,
                    size_str=format_bytes(stat.st_size),
                    modified=datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    is_video=is_video,
                    is_audio=is_audio,
                    mime_type=mime,
                    thumbnail_url=thumb_url,
                    subtitle_url=sub_url,
                    category=category
                ))
            except Exception:
                continue
                
    # Sort newest first
    items.sort(key=lambda x: x.modified, reverse=True)
    _cached_files = items
    _cached_time = now
    return items

def delete_downloaded_file(relative_path: str) -> bool:
    try:
        clean_rel = unquote(relative_path).lstrip("/\\")
        if not clean_rel:
            return False
        root_dir = DOWNLOAD_DIR.resolve()
        target = (DOWNLOAD_DIR / clean_rel).resolve()
        # Prevent directory traversal
        target.relative_to(root_dir)
        if target == root_dir:
            return False

        if target.exists() and target.is_file():
            parent = target.parent
            stem = target.stem
            prefix = stem + "."

            # Delete target media file
            target.unlink()

            # Delete only safe non-media companions or temp/part artifacts sharing the same stem
            delete_companion_exts = {
                ".jpg", ".jpeg", ".webp", ".png", ".img", ".image",
                ".vtt", ".srt", ".ttml", ".part", ".ytdl", ".tmp", ".temp", ".aria2"
            }
            for item in parent.iterdir():
                if item.is_file() and item != target:
                    if item.name.startswith(prefix) or item.stem == stem:
                        low_name = item.name.lower()
                        sfx = item.suffix.lower()
                        is_temp_media = (
                            ".part" in low_name
                            or ".temp." in low_name
                            or ".tmp." in low_name
                            or ".opt_temp." in low_name
                        )
                        if sfx in MEDIA_EXTENSIONS and not is_temp_media:
                            continue
                        if is_temp_media or sfx in delete_companion_exts or low_name.endswith(".info.json"):
                            try:
                                item.unlink()
                            except Exception:
                                pass
            invalidate_files_cache()
            return True
    except Exception:
        return False
    return False

def move_downloaded_file(relative_path: str, target_category: Optional[str] = None) -> bool:
    """
    Moves a media file (and its companion thumbnails/subtitles) to the target collection category.
    If target_category is None or empty, moves it to the root of DOWNLOAD_DIR.
    """
    try:
        clean_rel = unquote(relative_path).lstrip("/\\")
        if not clean_rel:
            return False
        root_dir = DOWNLOAD_DIR.resolve()
        source = (DOWNLOAD_DIR / clean_rel).resolve()
        source.relative_to(root_dir)
        if not source.exists() or not source.is_file():
            return False

        if target_category and target_category.strip():
            safe_cat = "".join(c for c in target_category.strip() if c.isalnum() or c in (' ', '_', '-')).strip()[:32]
            if not safe_cat:
                return False
            dest_dir = (DOWNLOAD_DIR / safe_cat).resolve()
        else:
            dest_dir = root_dir

        dest_dir.relative_to(root_dir)
        if dest_dir == source.parent.resolve():
            return True

        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / source.name

        # Prevent overwriting another existing file in destination
        if dest_file.exists() and dest_file != source:
            orig_stem = source.stem
            ext = source.suffix
            counter = 1
            while (dest_dir / f"{orig_stem} ({counter}){ext}").exists():
                counter += 1
            dest_file = dest_dir / f"{orig_stem} ({counter}){ext}"

        parent = source.parent
        stem = source.stem
        dest_stem = dest_file.stem
        prefix = stem + "."

        # Move the main file
        shutil.move(str(source), str(dest_file))

        # Move companion files (thumbnails, subtitles, info json), renaming to match dest_file.stem on collision
        companion_exts = {".jpg", ".jpeg", ".webp", ".png", ".srt", ".vtt", ".ttml"}
        for item in parent.iterdir():
            if item.is_file() and item != source:
                sfx_low = item.suffix.lower()
                is_info_json = item.name.lower().endswith(".info.json")
                if (item.name.startswith(prefix) or item.stem == stem) and (sfx_low in companion_exts or is_info_json):
                    try:
                        if item.name.startswith(prefix):
                            comp_name = dest_stem + item.name[len(stem):]
                        else:
                            comp_name = dest_stem + item.suffix
                        dest_companion = dest_dir / comp_name
                        shutil.move(str(item), str(dest_companion))
                    except Exception:
                        pass

        invalidate_files_cache()
        return True
    except Exception as e:
        print(f"[Storage] Move error: {e}")
        return False

def cleanup_trash_files(active_paths: Optional[Set[Path]] = None) -> dict:
    """
    Scans DOWNLOAD_DIR and removes:
    - Temporary and broken downloads (.part, .ytdl, .temp, .unknown_video, .ttml)
    - Standalone subtitle files (.vtt, .srt) that are ORPHANED (no matching media)
    - Orphaned thumbnail files (.jpg, .webp, .png) where no matching media exists
    Safeguards active in-progress downloads against accidental deletion.
    """
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    
    deleted_count = 0
    deleted_bytes = 0

    # Active downloads safeguard
    active_resolved = set()
    active_names = set()
    active_stems = set()
    if active_paths:
        for p in active_paths:
            try:
                r = p.resolve()
                active_resolved.add(r)
                active_names.add(r.name)
                active_stems.add(r.stem)
            except Exception:
                pass

    # Gather all existing media stems
    media_stems = set()
    for root, _, files in os.walk(DOWNLOAD_DIR):
        for f in files:
            p = Path(root) / f
            if p.suffix.lower() in MEDIA_EXTENSIONS:
                media_stems.add(p.stem)

    TEMP_EXTENSIONS = {".part", ".ytdl", ".temp", ".tmp", ".unknown_video", ".aria2", ".ttml"}
    SUBTITLE_EXTENSIONS = {".vtt", ".srt"}
    IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".webp", ".png", ".img", ".image"}

    for root, _, files in os.walk(DOWNLOAD_DIR):
        for f in files:
            if f == ".gitkeep":
                continue
            file_path = Path(root) / f
            suffix = file_path.suffix.lower()
            name_lower = f.lower()

            # Skip active in-progress download files
            if file_path.resolve() in active_resolved or file_path.name in active_names:
                continue
            if any(stem and stem in file_path.name for stem in active_stems):
                continue

            should_delete = False

            # 1. Any temporary, incomplete part, or interrupted FFmpeg remux file
            if (
                suffix in TEMP_EXTENSIONS
                or ".part" in name_lower
                or ".temp" in name_lower
                or ".opt_temp." in name_lower
                or re.search(r'_(?:faststart|fixed|web)\.(mp4|mkv|webm|mov)$', f, re.I)
            ):
                should_delete = True

            # 2. Standalone subtitle files: ONLY delete if orphaned (no matching media file on disk)
            elif suffix in SUBTITLE_EXTENSIONS:
                stem = file_path.stem
                has_media = any(m == stem or stem.startswith(m + ".") for m in media_stems)
                if not has_media:
                    should_delete = True

            # 3. Orphaned thumbnails with no matching media file
            elif suffix in IMAGE_EXTENSIONS:
                stem = file_path.stem
                has_media = any(m == stem or stem.startswith(m + ".") for m in media_stems)
                if not has_media:
                    should_delete = True

            if should_delete:
                try:
                    size = file_path.stat().st_size
                    file_path.unlink()
                    deleted_count += 1
                    deleted_bytes += size
                except Exception:
                    pass

    if deleted_count > 0:
        invalidate_files_cache()

    return {
        "deleted_count": deleted_count,
        "deleted_bytes": deleted_bytes,
        "deleted_size_str": format_bytes(deleted_bytes)
    }
