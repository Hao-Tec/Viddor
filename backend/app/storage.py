import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set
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

_SUB_LANG_NAMES = {
    "en": "English",
    "eng": "English",
    "en-us": "English (US)",
    "en-gb": "English (UK)",
    "en-orig": "English",
    "english": "English",
    "ar": "Arabic",
    "ara": "Arabic",
    "arabic": "Arabic",
    "es": "Spanish",
    "spa": "Spanish",
    "spanish": "Spanish",
    "fr": "French",
    "fra": "French",
    "fre": "French",
    "french": "French",
    "de": "German",
    "deu": "German",
    "ger": "German",
    "german": "German",
    "pt": "Portuguese",
    "por": "Portuguese",
    "pb": "Portuguese (BR)",
    "pt-br": "Portuguese (BR)",
    "portuguese": "Portuguese",
    "it": "Italian",
    "ita": "Italian",
    "italian": "Italian",
    "ru": "Russian",
    "rus": "Russian",
    "russian": "Russian",
    "ja": "Japanese",
    "jpn": "Japanese",
    "japanese": "Japanese",
    "ko": "Korean",
    "kor": "Korean",
    "korean": "Korean",
    "zh": "Chinese",
    "zho": "Chinese",
    "chi": "Chinese",
    "chinese": "Chinese",
    "hi": "Hindi",
    "hin": "Hindi",
    "hindi": "Hindi",
    "tr": "Turkish",
    "tur": "Turkish",
    "turkish": "Turkish",
    "pl": "Polish",
    "pol": "Polish",
    "polish": "Polish",
    "nl": "Dutch",
    "nld": "Dutch",
    "dut": "Dutch",
    "dutch": "Dutch",
    "sv": "Swedish",
    "swe": "Swedish",
    "swedish": "Swedish",
    "he": "Hebrew",
    "heb": "Hebrew",
    "hebrew": "Hebrew",
    "fa": "Persian",
    "fas": "Persian",
    "per": "Persian",
    "persian": "Persian",
    "uk": "Ukrainian",
    "ukr": "Ukrainian",
    "ukrainian": "Ukrainian",
    "vi": "Vietnamese",
    "vie": "Vietnamese",
    "vietnamese": "Vietnamese",
    "id": "Indonesian",
    "ind": "Indonesian",
    "indonesian": "Indonesian",
}

_SRT_CUE_RE = re.compile(r'\d{1,2}:\d{2}:\d{2}[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[.,]\d{3}')
_SRT_TS_NORM_RE = re.compile(r'\b(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\b')


def _is_valid_companion_subtitle_name(video_stem: str, subtitle_file: str) -> bool:
    """Validates a subtitle filename strictly stays within the video's companion namespace."""
    if not subtitle_file or "/" in subtitle_file or "\\" in subtitle_file or ".." in subtitle_file:
        return False
    if Path(subtitle_file).name != subtitle_file:
        return False
    if not subtitle_file.lower().endswith(".vtt"):
        return False
    return subtitle_file == f"{video_stem}.vtt" or subtitle_file.startswith(f"{video_stem}.")


def _subtitle_track_metadata(video_path: Path, sub_path: Path) -> dict:
    """Builds client-facing metadata for a companion WebVTT track."""
    stem = video_path.stem
    name = sub_path.name
    if name == f"{stem}.vtt":
        raw_suffix = ""
    elif name.startswith(f"{stem}."):
        raw_suffix = name[len(stem) + 1 : -4]
    else:
        raw_suffix = sub_path.stem

    low_suf = raw_suffix.strip().lower()
    lang = "und"
    label = "Default"
    if raw_suffix:
        norm_key = low_suf.replace("_", "-").strip(" .-")
        if norm_key in _SUB_LANG_NAMES:
            label = _SUB_LANG_NAMES[norm_key]
            lang = norm_key.split("-")[0][:3] if len(norm_key) <= 7 else norm_key[:2]
        else:
            # Check trailing language token (e.g. "2021.BluRay.en" or "Custom - Arabic")
            tokens = [t for t in re.split(r'[\s._-]+', low_suf) if t]
            matched_name = None
            for tok in reversed(tokens):
                if tok in _SUB_LANG_NAMES:
                    matched_name = _SUB_LANG_NAMES[tok]
                    lang = tok[:2] if len(tok) >= 2 else "und"
                    break
            clean_label = raw_suffix.replace("_", " ").replace(".", " ").strip()
            clean_label = re.sub(r'\s+', ' ', clean_label)
            if matched_name and len(tokens) == 1:
                label = matched_name
            else:
                label = clean_label or matched_name or "Custom"
                if lang == "und" and matched_name:
                    lang = next((t[:2] for t in reversed(tokens) if t in _SUB_LANG_NAMES), "und")
    else:
        lang = "en"
        label = "English"

    st = sub_path.stat()
    rel_sub = sub_path.resolve().relative_to(DOWNLOAD_DIR.resolve()).as_posix()
    return {
        "filename": name,
        "label": label,
        "lang": lang,
        "url": f"/api/files/raw/{quote(rel_sub, safe='/')}?v={int(st.st_mtime)}",
        "size": st.st_size,
    }


def list_web_subtitles(filepath: Path) -> List[dict]:
    """Lists all non-empty companion WebVTT subtitle tracks for a media file."""
    stem = filepath.stem
    parent = filepath.parent
    matches: List[Path] = []
    try:
        prefix = stem + "."
        for item in parent.iterdir():
            if not item.is_file() or item.suffix.lower() != ".vtt":
                continue
            if item.name == f"{stem}.vtt" or item.name.startswith(prefix) or item.stem == stem:
                try:
                    if item.stat().st_size > 0:
                        matches.append(item)
                except OSError:
                    continue
    except Exception:
        return []

    def _sort_key(p: Path):
        low = p.name.lower()
        is_exact = 0 if p.name == f"{stem}.vtt" else 1
        is_eng = 0 if (re.search(r'[._\s-](en|eng|en-us|en-gb|en-orig|english)[._\s-]', low) or p.name == f"{stem}.vtt") else 1
        return (min(is_exact, is_eng), is_exact, low)

    matches.sort(key=_sort_key)
    tracks: List[dict] = []
    for p in matches:
        try:
            tracks.append(_subtitle_track_metadata(filepath, p))
        except Exception:
            continue
    return tracks


def find_existing_web_subtitles(filepath: Path, subtitle_file: Optional[str] = None) -> Optional[Path]:
    """
    Rapidly finds existing companion WebVTT subtitles (.vtt) without executing FFmpeg.
    If subtitle_file is provided, resolves that exact validated companion track.
    """
    stem = filepath.stem
    parent = filepath.parent
    try:
        if subtitle_file is not None and subtitle_file.strip() != "":
            req_name = subtitle_file.strip()
            if not _is_valid_companion_subtitle_name(stem, req_name):
                return None
            cand = (parent / req_name).resolve()
            if cand.parent != parent.resolve():
                return None
            if cand.exists() and cand.is_file() and cand.stat().st_size > 0:
                return cand
            return None

        # Check direct companion .vtt
        direct_vtt = filepath.with_suffix(".vtt")
        if direct_vtt.exists() and direct_vtt.stat().st_size > 0:
            return direct_vtt

        prefix = stem + "."
        candidates = []
        for item in parent.iterdir():
            if item.is_file() and item.suffix.lower() == ".vtt":
                if item.name == f"{stem}.vtt" or item.name.startswith(prefix) or item.stem == stem:
                    if item.stat().st_size > 0:
                        candidates.append(item)
        if candidates:
            candidates.sort(key=lambda p: (0 if ("en" in p.name.lower() or "english" in p.name.lower()) else 1, p.name.lower()))
            return candidates[0]
    except Exception:
        pass
    return None


def _decode_subtitle_bytes(raw_bytes: bytes) -> str:
    """Decodes uploaded subtitle bytes supporting UTF-16 BOM, UTF-8/BOM, and cp1252/latin-1."""
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw_bytes.decode("utf-16", errors="replace").lstrip("\ufeff")
    try:
        return raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return raw_bytes.decode("cp1252")
        except UnicodeDecodeError:
            return raw_bytes.decode("latin-1", errors="replace")


def normalize_uploaded_subtitle_to_vtt(raw_bytes: bytes, orig_filename: str = "") -> bytes:
    """
    Validates uploaded .vtt, .srt, .ass/.ssa, or plain-text subtitle bytes and converts
    them into clean UTF-8 WebVTT for HTML5 playback.
    """
    if not raw_bytes or len(raw_bytes.strip()) < 10:
        raise ValueError("Uploaded subtitle file is empty or too short.")

    ext = Path(orig_filename or "").suffix.lower()

    if ext in (".ass", ".ssa"):
        try:
            proc = subprocess.run(
                ["ffmpeg", "-y", "-f", "ass", "-i", "-", "-f", "webvtt", "-"],
                input=raw_bytes,
                capture_output=True,
                timeout=15,
            )
            if proc.returncode != 0 or not proc.stdout:
                raise ValueError("Could not convert ASS/SSA subtitle file to WebVTT.")
            text = proc.stdout.decode("utf-8", errors="replace").lstrip("\ufeff")
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            if "-->" not in text:
                raise ValueError("Converted ASS/SSA file contains no subtitle cues.")
            if not text.lstrip().upper().startswith("WEBVTT"):
                text = "WEBVTT\n\n" + text.lstrip("\n")
            return text.encode("utf-8")
        except subprocess.TimeoutExpired:
            raise ValueError("Timed out converting ASS/SSA subtitle file.")
        except FileNotFoundError:
            raise ValueError("FFmpeg is not available to convert ASS/SSA subtitle files.")

    text = _decode_subtitle_bytes(raw_bytes).replace("\r\n", "\n").replace("\r", "\n")
    head_low = text[:512].lstrip(" \t\n").lower()
    if head_low.startswith(("<!doctype", "<html")):
        raise ValueError("Uploaded file appears to be HTML rather than a subtitle file.")

    if head_low.startswith("webvtt"):
        if "-->" not in text:
            raise ValueError("WebVTT file contains no valid timing cues.")
        return text.encode("utf-8")

    if _SRT_CUE_RE.search(text[:8192]) or "-->" in text:
        normalized = _SRT_TS_NORM_RE.sub(
            lambda m: f"{int(m.group(1)):02d}:{m.group(2)}:{m.group(3)}.{m.group(4)}",
            text,
        )
        if not _VTT_CUE_LINE_RE.search("\n".join(line.strip() for line in normalized.splitlines())):
            # Fallback check across normalized lines
            has_cue = any(_VTT_CUE_LINE_RE.match(ln.strip()) for ln in normalized.splitlines())
            if not has_cue:
                raise ValueError("No valid subtitle timing cues found in file.")
        return ("WEBVTT\n\n" + normalized.lstrip("\n")).encode("utf-8")

    raise ValueError("Unsupported or invalid subtitle format. Upload a .vtt, .srt, .ass, or .ssa file.")


def save_uploaded_subtitle(
    video_path: Path,
    raw_bytes: bytes,
    orig_filename: str,
    label: Optional[str] = None,
) -> dict:
    """Normalizes and atomically saves an uploaded subtitle track beside video_path."""
    vtt_bytes = normalize_uploaded_subtitle_to_vtt(raw_bytes, orig_filename)

    raw_suffix = (label or "").strip()
    if not raw_suffix:
        orig_stem = Path(orig_filename or "").stem.strip()
        # Strip leading video stem so uploading "Dune.2021.srt" for "Dune.mp4" stays clean
        v_stem = video_path.stem
        if orig_stem.lower().startswith(v_stem.lower()):
            orig_stem = orig_stem[len(v_stem):].lstrip(" ._-")
        raw_suffix = orig_stem

    safe_suffix = re.sub(r'[^A-Za-z0-9 _.-]+', '', raw_suffix).strip(" ._-")[:36]
    if not safe_suffix:
        safe_suffix = "Custom"

    parent = video_path.parent
    stem = video_path.stem
    target_path = parent / f"{stem}.{safe_suffix}.vtt"
    counter = 2
    while target_path.exists():
        target_path = parent / f"{stem}.{safe_suffix} ({counter}).vtt"
        counter += 1

    tmp_path = target_path.with_name(target_path.name + ".tmp")
    with open(tmp_path, "wb") as f:
        f.write(vtt_bytes)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, target_path)
    if os.name == "posix":
        try:
            dir_fd = os.open(str(parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass

    invalidate_files_cache()
    return _subtitle_track_metadata(video_path, target_path)


def delete_web_subtitle(video_path: Path, subtitle_file: str) -> bool:
    """Deletes a specific validated companion WebVTT track beside video_path."""
    stem = video_path.stem
    parent = video_path.parent
    req_name = (subtitle_file or "").strip()
    if not _is_valid_companion_subtitle_name(stem, req_name):
        return False
    target = (parent / req_name).resolve()
    if target.parent != parent.resolve():
        return False
    if not target.exists() or not target.is_file():
        return False
    target.unlink()
    invalidate_files_cache()
    return True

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


_TEMP_MEDIA_RE = re.compile(
    r'(?:'
    r'\.part(?:-frag\d+)?(?:\.part)?$'
    r'|\.(?:temp|tmp|opt_temp)\.(?:mp4|mkv|webm|mov|m4a|mp3|ts|m4v)$'
    r'|_(?:faststart|fixed|web|tsfix)\.(?:mp4|mkv|webm|mov|m4v)$'
    r'|\.(?:f\d+|faudio[a-z0-9_-]*)\.(?:mp4|mkv|webm|m4a|mp3)$'
    r')',
    re.IGNORECASE,
)


def is_temp_artifact(filename: str) -> bool:
    """
    Returns True ONLY for actual yt-dlp/FFmpeg intermediate temp files.
    Never matches legitimate movies like `Dune.Part.Two.mp4` or `The.Tempest.mp4`.
    """
    return bool(_TEMP_MEDIA_RE.search(filename or ""))


def _belongs_to_stem(item_name: str, target_stem: str, sibling_media_stems: Set[str]) -> bool:
    """
    Checks whether a companion file belongs to `target_stem` using longest-stem ownership,
    preventing `Dune.mp4` from deleting/stealing `Dune.2021.vtt` or `Dune.Part.2.jpg`.
    """
    item_stem = Path(item_name).stem
    if item_stem == target_stem:
        return True
    if not item_name.startswith(target_stem + "."):
        return False
    t_len = len(target_stem)
    for other_stem in sibling_media_stems:
        if len(other_stem) > t_len and (item_stem == other_stem or item_name.startswith(other_stem + ".")):
            return False
    return True


def _collect_media_stems(directory: Path) -> Set[str]:
    """Returns stems of real (non-temp) media files directly inside `directory`."""
    stems: Set[str] = set()
    try:
        for p in directory.iterdir():
            if p.is_file() and p.suffix.lower() in MEDIA_EXTENSIONS and not is_temp_artifact(p.name):
                stems.add(p.stem)
    except OSError:
        pass
    return stems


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
                if Path(f).suffix.lower() in MEDIA_EXTENSIONS and not is_temp_artifact(f):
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

        sibling_media_stems = {
            Path(f).stem for f in files
            if Path(f).suffix.lower() in MEDIA_EXTENSIONS and not is_temp_artifact(f)
        }

        for file in files:
            suffix = Path(file).suffix.lower()
            if suffix not in MEDIA_EXTENSIONS:
                continue

            # Exclude intermediate yt-dlp & FFmpeg remux temporary files (never hide `.Part.` or `.Temp.` movies)
            if is_temp_artifact(file):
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

                # Instant in-memory check for companion web subtitles (.vtt), respecting longest-stem ownership and preferring English
                sub_url = None
                if is_video:
                    vtt_matches = [
                        c for c in file_set
                        if c.lower().endswith(".vtt") and (
                            c.lower() == f"{stem.lower()}.vtt" or _belongs_to_stem(c, stem, sibling_media_stems)
                        )
                    ]
                    if vtt_matches:
                        vtt_matches.sort(key=lambda n: (0 if ("en" in n.lower() or "english" in n.lower()) else 1, n))
                        sub_file = root_path / vtt_matches[0]
                        rel_sub = (rel_root / vtt_matches[0]).as_posix() if rel_root != Path(".") else vtt_matches[0]
                        try:
                            s_mtime = int(sub_file.stat().st_mtime)
                        except OSError:
                            s_mtime = int(stat.st_mtime)
                        sub_url = f"/api/files/raw/{quote(rel_sub, safe='/')}?v={s_mtime}"
                        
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
            sibling_media_stems = _collect_media_stems(parent)
            sibling_media_stems.discard(stem)

            # Delete target media file
            target.unlink()

            # Delete only safe non-media companions or temp/part artifacts owned exclusively by this stem
            delete_companion_exts = {
                ".jpg", ".jpeg", ".webp", ".png", ".img", ".image",
                ".vtt", ".srt", ".ttml", ".part", ".ytdl", ".tmp", ".temp", ".aria2"
            }
            for item in parent.iterdir():
                if item.is_file() and item != target:
                    if _belongs_to_stem(item.name, stem, sibling_media_stems):
                        low_name = item.name.lower()
                        sfx = item.suffix.lower()
                        is_temp_media = is_temp_artifact(item.name)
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
        sibling_media_stems = _collect_media_stems(parent)
        sibling_media_stems.discard(stem)

        # Move the main file
        shutil.move(str(source), str(dest_file))

        # Move companion files (thumbnails, subtitles, info json), renaming to match dest_file.stem on collision
        companion_exts = {".jpg", ".jpeg", ".webp", ".png", ".srt", ".vtt", ".ttml"}
        for item in parent.iterdir():
            if item.is_file() and item != source:
                sfx_low = item.suffix.lower()
                is_info_json = item.name.lower().endswith(".info.json")
                if _belongs_to_stem(item.name, stem, sibling_media_stems) and (sfx_low in companion_exts or is_info_json):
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

def rename_downloaded_file(relative_path: str, new_name: str) -> dict:
    """
    Renames a downloaded media file and all companion files owned exclusively by its stem
    (.vtt, .srt, .jpg, .webp, .png, .info.json). Preserves extension when omitted.
    """
    clean_rel = unquote(relative_path).lstrip("/\\")
    if not clean_rel:
        raise FileNotFoundError("Media file not found")
    root_dir = DOWNLOAD_DIR.resolve()
    source = (DOWNLOAD_DIR / clean_rel).resolve()
    source.relative_to(root_dir)
    if not source.exists() or not source.is_file():
        raise FileNotFoundError("Media file not found")

    raw_new = (new_name or "").strip()
    if not raw_new:
        raise ValueError("New filename cannot be empty.")
    if "/" in raw_new or "\\" in raw_new or ".." in raw_new:
        raise ValueError("Filename cannot contain path separators or '..'.")

    sanitized = "".join(c for c in raw_new if c.isalnum() or c in (" ", "_", "-", ".", "(", ")", "[", "]", "'", "&", ","))
    sanitized = re.sub(r"\.{2,}", ".", sanitized).strip(" .")[:140].strip(" .")
    if not sanitized:
        raise ValueError("Filename contains no valid characters.")

    orig_ext = source.suffix
    new_path_obj = Path(sanitized)
    if new_path_obj.suffix.lower() == orig_ext.lower():
        dest_name = sanitized
        dest_stem = new_path_obj.stem.strip(" .")
    elif new_path_obj.suffix.lower() in MEDIA_EXTENSIONS:
        # Keep original container extension so players don't break
        dest_stem = new_path_obj.stem.strip(" .")
        dest_name = f"{dest_stem}{orig_ext}"
    else:
        dest_stem = sanitized
        dest_name = f"{dest_stem}{orig_ext}"

    if not dest_stem:
        raise ValueError("Filename cannot be empty.")

    dest_file = source.parent / dest_name
    if dest_file == source:
        rel_same = source.relative_to(root_dir).as_posix()
        return {"name": source.name, "relative_path": rel_same, "renamed_companions": 0}
    if dest_file.exists():
        raise FileExistsError(f"A file named '{dest_name}' already exists in this folder.")

    parent = source.parent
    stem = source.stem
    sibling_media_stems = _collect_media_stems(parent)
    sibling_media_stems.discard(stem)

    source.rename(dest_file)

    renamed_companions = 0
    companion_exts = {".jpg", ".jpeg", ".webp", ".png", ".srt", ".vtt", ".ttml"}
    for item in list(parent.iterdir()):
        if item.is_file() and item != dest_file:
            sfx_low = item.suffix.lower()
            is_info_json = item.name.lower().endswith(".info.json")
            if _belongs_to_stem(item.name, stem, sibling_media_stems) and (sfx_low in companion_exts or is_info_json):
                if item.name.startswith(stem + "."):
                    comp_name = dest_stem + item.name[len(stem):]
                else:
                    comp_name = dest_stem + item.suffix
                dest_comp = parent / comp_name
                if not dest_comp.exists():
                    try:
                        item.rename(dest_comp)
                        renamed_companions += 1
                    except OSError:
                        pass

    invalidate_files_cache()
    rel_dest = dest_file.relative_to(root_dir).as_posix()
    return {"name": dest_file.name, "relative_path": rel_dest, "renamed_companions": renamed_companions}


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

    # Gather all existing non-temp media stems per directory
    media_stems_by_dir: Dict[str, Set[str]] = {}
    for root, _, files in os.walk(DOWNLOAD_DIR):
        dir_stems: Set[str] = set()
        for f in files:
            p = Path(root) / f
            if p.suffix.lower() in MEDIA_EXTENSIONS and not is_temp_artifact(f):
                dir_stems.add(p.stem)
        media_stems_by_dir[root] = dir_stems

    TEMP_EXTENSIONS = {".part", ".ytdl", ".temp", ".tmp", ".unknown_video", ".aria2", ".ttml"}
    SUBTITLE_EXTENSIONS = {".vtt", ".srt"}
    IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".webp", ".png", ".img", ".image"}

    for root, _, files in os.walk(DOWNLOAD_DIR):
        media_stems = media_stems_by_dir.get(root, set())
        for f in files:
            if f == ".gitkeep":
                continue
            file_path = Path(root) / f
            suffix = file_path.suffix.lower()

            # Skip active in-progress download files using exact stem/prefix matching
            if file_path.resolve() in active_resolved or file_path.name in active_names:
                continue
            if any(stem and (file_path.stem == stem or file_path.name.startswith(stem + ".")) for stem in active_stems):
                continue

            should_delete = False

            # 1. Any temporary, incomplete part, or interrupted FFmpeg remux file
            #    (never matches completed movies like `Dune.Part.Two.mp4` or `The.Tempest.mp4`)
            if suffix in TEMP_EXTENSIONS or is_temp_artifact(f):
                should_delete = True

            # 2. Standalone subtitle files: ONLY delete if orphaned (no matching media file in same folder)
            elif suffix in SUBTITLE_EXTENSIONS:
                stem = file_path.stem
                has_media = any(m == stem or stem.startswith(m + ".") for m in media_stems)
                if not has_media:
                    should_delete = True

            # 3. Orphaned thumbnails with no matching media file in same folder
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
