import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Set
from .config import DOWNLOAD_DIR
from .models import StorageInfo, FileItem

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv", ".ts"}
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".opus", ".flac", ".aac", ".ogg"}
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS

def ensure_video_thumbnail(filepath: Path) -> Optional[Path]:
    """
    Ensures a companion thumbnail exists for a video file.
    If none exists or existing thumbnail is corrupted (< 1KB),
    generates a clean frame snapshot at 1s using FFmpeg.
    """
    try:
        for ext in [".jpg", ".webp", ".png", ".jpeg"]:
            candidate = filepath.with_suffix(ext)
            if candidate.exists() and candidate.stat().st_size > 1024:
                return candidate

        # Generate a clean thumbnail frame at 1s via FFmpeg
        target_thumb = filepath.with_suffix(".jpg")
        cmd = [
            "ffmpeg", "-y",
            "-ss", "00:00:01",
            "-i", str(filepath),
            "-frames:v", "1",
            "-q:v", "2",
            str(target_thumb)
        ]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        if res.returncode == 0 and target_thumb.exists() and target_thumb.stat().st_size > 1024:
            return target_thumb
    except Exception:
        pass
    return None

def format_bytes(size: float) -> str:
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if abs(size) < 1024.0:
            return f"{size:3.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"

def get_storage_info() -> StorageInfo:
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    
    # Disk usage for the volume containing DOWNLOAD_DIR
    total, used, free = shutil.disk_usage(DOWNLOAD_DIR)
    
    # Calculate size used by Viddor downloads
    downloads_bytes = 0
    total_files = 0
    for root, _, files in os.walk(DOWNLOAD_DIR):
        for f in files:
            fp = os.path.join(root, f)
            try:
                stat = os.stat(fp)
                downloads_bytes += stat.st_size
                total_files += 1
            except OSError:
                pass
                
    percent_used = round((used / total) * 100, 2) if total > 0 else 0.0
    percent_downloads = round((downloads_bytes / total) * 100, 2) if total > 0 else 0.0
    
    return StorageInfo(
        total_disk_bytes=total,
        used_disk_bytes=used,
        free_disk_bytes=free,
        downloads_bytes=downloads_bytes,
        total_files=total_files,
        total_disk_str=format_bytes(total),
        used_disk_str=format_bytes(used),
        free_disk_str=format_bytes(free),
        downloads_size_str=format_bytes(downloads_bytes),
        percent_used=percent_used,
        percent_downloads=percent_downloads
    )

def list_downloaded_files() -> List[FileItem]:
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    items: List[FileItem] = []
    
    for root, _, files in os.walk(DOWNLOAD_DIR):
        for file in files:
            filepath = Path(root) / file
            suffix = filepath.suffix.lower()
            if suffix not in MEDIA_EXTENSIONS:
                continue
                
            try:
                stat = filepath.stat()
                rel_path = filepath.relative_to(DOWNLOAD_DIR).as_posix()
                is_video = suffix in VIDEO_EXTENSIONS
                is_audio = suffix in AUDIO_EXTENSIONS
                
                # Check for companion thumbnail (or auto-generate snapshot for videos)
                stem = filepath.stem
                thumb_url = None
                thumb_file = None
                for ext in [".jpg", ".webp", ".png", ".jpeg"]:
                    thumb_candidate = filepath.with_suffix(ext)
                    if thumb_candidate.exists() and thumb_candidate.stat().st_size > 1024:
                        thumb_file = thumb_candidate
                        break

                if not thumb_file and is_video:
                    thumb_file = ensure_video_thumbnail(filepath)

                if thumb_file and thumb_file.exists():
                    thumb_rel = thumb_file.relative_to(DOWNLOAD_DIR).as_posix()
                    thumb_url = f"/api/files/raw/{thumb_rel}"
                        
                mime = "video/mp4" if suffix == ".mp4" else \
                       "video/webm" if suffix == ".webm" else \
                       "video/x-matroska" if suffix == ".mkv" else \
                       "audio/mpeg" if suffix == ".mp3" else \
                       "audio/mp4" if suffix == ".m4a" else "application/octet-stream"
                
                # Determine category from subfolder
                category = None
                if filepath.parent != DOWNLOAD_DIR:
                    category = filepath.parent.relative_to(DOWNLOAD_DIR).as_posix()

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
                    category=category
                ))
            except Exception:
                continue
                
    # Sort newest first
    items.sort(key=lambda x: x.modified, reverse=True)
    return items

def delete_downloaded_file(relative_path: str) -> bool:
    try:
        clean_rel = relative_path.lstrip("/\\")
        target = (DOWNLOAD_DIR / clean_rel).resolve()
        # Prevent directory traversal
        target.relative_to(DOWNLOAD_DIR.resolve())
            
        if target.exists() and target.is_file():
            parent = target.parent
            stem = target.stem
            prefix = stem + "."

            # Delete target media file
            target.unlink()

            # Delete all companions starting with the same stem (thumbnails, subtitles, parts, etc.)
            for item in parent.iterdir():
                if item.is_file() and item != target:
                    if item.name.startswith(prefix) or item.stem == stem:
                        try:
                            item.unlink()
                        except Exception:
                            pass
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
        clean_rel = relative_path.lstrip("/\\")
        source = (DOWNLOAD_DIR / clean_rel).resolve()
        source.relative_to(DOWNLOAD_DIR.resolve())
        if not source.exists() or not source.is_file():
            return False

        if target_category and target_category.strip():
            safe_cat = "".join(c for c in target_category.strip() if c.isalnum() or c in " ._-").strip()[:32]
            dest_dir = (DOWNLOAD_DIR / safe_cat).resolve()
        else:
            dest_dir = DOWNLOAD_DIR.resolve()

        dest_dir.relative_to(DOWNLOAD_DIR.resolve())
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / source.name

        # Prevent overwriting another existing file in destination
        if dest_file.exists() and dest_file != source:
            stem = source.stem
            ext = source.suffix
            counter = 1
            while (dest_dir / f"{stem} ({counter}){ext}").exists():
                counter += 1
            dest_file = dest_dir / f"{stem} ({counter}){ext}"

        parent = source.parent
        stem = source.stem
        prefix = stem + "."

        # Move the main file
        shutil.move(str(source), str(dest_file))

        # Move any companion files (thumbnails, subtitles, info json)
        COMPANION_EXTS = {".jpg", ".jpeg", ".webp", ".png", ".srt", ".vtt", ".ttml", ".info.json"}
        for item in parent.iterdir():
            if item.is_file() and item != source:
                if (item.name.startswith(prefix) or item.stem == stem) and item.suffix.lower() in COMPANION_EXTS:
                    try:
                        dest_companion = dest_dir / item.name
                        shutil.move(str(item), str(dest_companion))
                    except Exception:
                        pass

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
    IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".webp", ".png"}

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

            # 1. Any temporary or incomplete part file
            if suffix in TEMP_EXTENSIONS or ".part" in name_lower or ".temp" in name_lower:
                should_delete = True

            # 2. Standalone subtitle files: ONLY delete if orphaned (no matching media file on disk)
            elif suffix in SUBTITLE_EXTENSIONS:
                stem = file_path.stem
                has_media = any(m == stem or stem.startswith(m) or m.startswith(stem) for m in media_stems)
                if not has_media:
                    should_delete = True

            # 3. Orphaned thumbnails with no matching media file
            elif suffix in IMAGE_EXTENSIONS:
                stem = file_path.stem
                has_media = any(m == stem or stem.startswith(m) or m.startswith(stem) for m in media_stems)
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

    return {
        "deleted_count": deleted_count,
        "deleted_bytes": deleted_bytes,
        "deleted_size_str": format_bytes(deleted_bytes)
    }
