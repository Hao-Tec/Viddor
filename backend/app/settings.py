import json
import os
import re
import threading
from pathlib import Path
from typing import Optional
from pydantic import BaseModel, Field, field_validator
from .config import CONFIG_FILE, MAX_CONCURRENT

_SPEED_LIMIT_RE = re.compile(r"^\d+(?:\.\d+)?[KMG]?$", re.IGNORECASE)
_SETTINGS_LOCK = threading.Lock()
_CACHED_SETTINGS: Optional["AppSettings"] = None


class AppSettings(BaseModel):
    max_concurrent: int = Field(default=MAX_CONCURRENT, ge=1, le=8)
    speed_limit: str = Field(default="", max_length=16)
    default_quality: str = Field(default="best", max_length=24)
    default_category: str = Field(default="", max_length=32)
    autoplay_next: bool = True

    @field_validator("speed_limit")
    @classmethod
    def validate_speed_limit(cls, v: str) -> str:
        s = (v or "").strip().upper()
        if not s or s in ("0", "UNLIMITED", "NONE"):
            return ""
        if not _SPEED_LIMIT_RE.match(s):
            raise ValueError("Speed limit must be like 2M, 5M, 500K, or empty for unlimited.")
        return s

    @field_validator("default_category")
    @classmethod
    def validate_default_category(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            return ""
        return "".join(c for c in s if c.isalnum() or c in (" ", "_", "-")).strip()[:32]


def load_settings(force_reload: bool = False) -> AppSettings:
    global _CACHED_SETTINGS
    with _SETTINGS_LOCK:
        if _CACHED_SETTINGS is not None and not force_reload:
            return _CACHED_SETTINGS
        if CONFIG_FILE.exists() and CONFIG_FILE.stat().st_size > 0:
            try:
                raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    _CACHED_SETTINGS = AppSettings(**raw)
                    return _CACHED_SETTINGS
            except Exception:
                pass
        _CACHED_SETTINGS = AppSettings()
        return _CACHED_SETTINGS


def save_settings(new_settings: AppSettings) -> AppSettings:
    global _CACHED_SETTINGS
    with _SETTINGS_LOCK:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
        payload = json.dumps(new_settings.model_dump(), indent=2)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, CONFIG_FILE)
        _CACHED_SETTINGS = new_settings
        return new_settings
