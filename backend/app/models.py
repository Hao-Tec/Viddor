from pydantic import BaseModel, Field
from typing import List, Optional

class DownloadRequest(BaseModel):
    urls: List[str]
    quality: str = Field(default="best", description="best, 2160, 1440, 1080, 720, 480, audio-mp3, audio-m4a")
    format_container: str = Field(default="mp4", description="mp4, mkv, webm, mp3, m4a")
    download_playlist: bool = Field(default=False, description="Whether to download entire playlist or single video")
    embed_subtitles: bool = True
    embed_thumbnail: bool = True
    cookies_enabled: bool = True
    player_client: Optional[str] = Field(default="default", description="android, ios, web, default")
    custom_referer: Optional[str] = Field(default=None, description="Optional Referer header for protected streams")

class JobInfo(BaseModel):
    id: str
    url: str
    title: str = "Fetching details..."
    status: str = "queued"  # queued, downloading, merging, paused, completed, failed, cancelled
    progress: float = 0.0
    speed: str = "0 KiB/s"
    eta: str = "--:--"
    total_bytes_str: str = "--"
    filename: Optional[str] = None
    filepath: Optional[str] = None
    part_filepath: Optional[str] = None
    can_preview: bool = False
    thumbnail: Optional[str] = None
    error: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None
    request_params: Optional[dict] = None

class CookieStatus(BaseModel):
    present: bool
    size_bytes: int = 0
    domains: List[str] = []
    detected_services: List[str] = []
    domains_count: int = 0
    youtube_ready: bool = False
    last_modified: Optional[str] = None

class StorageInfo(BaseModel):
    total_disk_bytes: int
    used_disk_bytes: int
    free_disk_bytes: int
    downloads_bytes: int
    total_files: int
    total_disk_str: str
    used_disk_str: str
    free_disk_str: str
    downloads_size_str: str
    percent_used: float
    percent_downloads: float

class FileItem(BaseModel):
    name: str
    relative_path: str
    size: int
    size_str: str
    modified: str
    is_video: bool
    is_audio: bool
    mime_type: str
    thumbnail_url: Optional[str] = None
