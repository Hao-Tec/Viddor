import re
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import List, Optional, Union

class DownloadRequest(BaseModel):
    urls: Optional[List[str]] = Field(default=None)
    url: Optional[str] = Field(default=None)
    quality: str = Field(default="best", description="best, 2160, 1440, 1080, 720, 480, audio-mp3, audio-m4a")
    format_container: str = Field(default="mp4", description="mp4, mkv, webm, mp3, m4a")
    download_playlist: bool = Field(default=False, description="Whether to download entire playlist or single video")
    embed_subtitles: bool = True
    embed_thumbnail: bool = True
    cookies_enabled: bool = True
    player_client: Optional[str] = Field(default="default", description="android, ios, web, default")
    custom_referer: Optional[str] = Field(default=None, description="Optional Referer header for protected streams")
    referer: Optional[str] = Field(default=None, description="Alias for custom_referer")
    turbo_mode: bool = Field(default=False, description="Use aria2c 16-connection turbo accelerator")
    start_time: Optional[str] = Field(default=None, description="Optional clip start timestamp (HH:MM:SS or SS)")
    end_time: Optional[str] = Field(default=None, description="Optional clip end timestamp (HH:MM:SS or SS)")
    category: Optional[str] = Field(default=None, description="Optional subfolder / collection category name")
    sponsorblock_remove: bool = Field(default=False, description="Remove sponsored / promotional segments via SponsorBlock")
    embed_chapters: bool = Field(default=True, description="Embed chapter marks into video file")
    allow_duplicate: bool = Field(default=False, description="Whether to allow downloading duplicate copy")
    subtitle_urls: Optional[List[str]] = Field(default=None, description="Optional external subtitle track URLs (.vtt/.srt)")
    custom_title: Optional[str] = Field(default=None, description="Optional custom video title / filename override")

    @model_validator(mode='before')
    @classmethod
    def normalize_incoming_data(cls, data):
        if isinstance(data, dict):
            # Normalize 'url' -> 'urls'
            if 'url' in data and data['url'] and not data.get('urls'):
                data['urls'] = [data['url']]
            elif isinstance(data.get('urls'), str):
                data['urls'] = [data['urls']]
            # Normalize 'referer' -> 'custom_referer'
            if 'referer' in data and data['referer'] and not data.get('custom_referer'):
                data['custom_referer'] = data['referer']
            # Normalize string subtitle_urls to list
            if isinstance(data.get('subtitle_urls'), str):
                data['subtitle_urls'] = [data['subtitle_urls']]
        return data

    @field_validator('start_time', 'end_time', mode='before')
    @classmethod
    def validate_timestamp(cls, v):
        if not v:
            return None
        v_str = str(v).strip()
        if not v_str:
            return None
        # Must match HH:MM:SS, MM:SS, or integer seconds
        if not re.match(r'^(?:(?:(?:\d{1,2}):)?([0-5]?\d):)?([0-5]?\d)$|^\d+$', v_str):
            raise ValueError(f"Invalid timestamp '{v_str}'. Must be formatted as HH:MM:SS, MM:SS, or seconds (numbers only).")
        return v_str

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
    relative_path: Optional[str] = None
    part_filepath: Optional[str] = None
    can_preview: bool = False
    thumbnail: Optional[str] = None
    error: Optional[str] = None
    warning: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None
    token_expires_at: Optional[int] = None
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
    all_files_count: Optional[int] = None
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
    subtitle_url: Optional[str] = None
    category: Optional[str] = None

class InspectRequest(BaseModel):
    url: str
    cookies_enabled: bool = True
    player_client: Optional[str] = "default"
    custom_referer: Optional[str] = None

class MediaFormatInfo(BaseModel):
    format_id: str
    ext: str
    resolution: Optional[str] = None
    height: Optional[int] = None
    vcodec: Optional[str] = None
    acodec: Optional[str] = None
    filesize_str: Optional[str] = None
    fps: Optional[float] = None
    tbr: Optional[float] = None
    note: Optional[str] = None

class DetectedStream(BaseModel):
    index: int
    url: str
    title: str
    media_type: str  # hls, video, audio, embed
    note: Optional[str] = None

class InspectResponse(BaseModel):
    id: str
    url: str
    title: str
    uploader: Optional[str] = None
    channel: Optional[str] = None
    duration: Optional[int] = None
    duration_str: Optional[str] = None
    thumbnail: Optional[str] = None
    description: Optional[str] = None
    extractor: Optional[str] = None
    is_playlist: bool = False
    playlist_count: Optional[int] = None
    formats: List[MediaFormatInfo] = []
    has_multiple_streams: bool = False
    detected_streams: List[DetectedStream] = []

class CategoryCreateRequest(BaseModel):
    name: str

class DuplicateCheckRequest(BaseModel):
    urls: List[str]

class ExistingFileInfo(BaseModel):
    filename: str
    filepath: str
    relative_path: str
    size_str: str
    modified: str
    category: Optional[str] = None
    original_url: Optional[str] = None

class DuplicateCheckResponse(BaseModel):
    has_duplicates: bool
    duplicates: List[ExistingFileInfo] = []

class MoveFileRequest(BaseModel):
    relative_path: str
    target_category: Optional[str] = None

class CookiesTextRequest(BaseModel):
    text: str = Field(default="")
    merge: bool = True


class JobRefreshLinkRequest(BaseModel):
    url: str
    custom_referer: Optional[str] = None
    subtitle_urls: Optional[List[str]] = None


class RenameFileRequest(BaseModel):
    relative_path: str
    new_name: str


class OnlineSubtitleDownloadRequest(BaseModel):
    path: str
    url: str
    label: Optional[str] = None
    lang: Optional[str] = None
