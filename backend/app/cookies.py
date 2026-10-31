import os
from datetime import datetime
from pathlib import Path
from .config import COOKIES_FILE
from .models import CookieStatus

def get_cookies_status() -> CookieStatus:
    if not COOKIES_FILE.exists() or COOKIES_FILE.stat().st_size == 0:
        return CookieStatus(present=False, size_bytes=0, domains=[], youtube_ready=False)
    
    try:
        size = COOKIES_FILE.stat().st_size
        mtime = datetime.fromtimestamp(COOKIES_FILE.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        domains = set()
        has_youtube = False
        
        with open(COOKIES_FILE, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) >= 1:
                    domain = parts[0].strip()
                    if domain:
                        domains.add(domain)
                        if "youtube.com" in domain or "google.com" in domain:
                            has_youtube = True
                            
        return CookieStatus(
            present=True,
            size_bytes=size,
            domains=sorted(list(domains))[:10],
            youtube_ready=has_youtube,
            last_modified=mtime
        )
    except Exception as e:
        return CookieStatus(present=False, size_bytes=0, domains=[], youtube_ready=False)

def save_cookies_text(text: str) -> CookieStatus:
    COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    # Normalize line endings to UNIX format
    cleaned_text = "\n".join(line for line in text.splitlines()) + "\n"
    with open(COOKIES_FILE, "w", encoding="utf-8") as f:
        f.write(cleaned_text)
    return get_cookies_status()

def delete_cookies() -> bool:
    if COOKIES_FILE.exists():
        try:
            COOKIES_FILE.unlink()
            return True
        except Exception:
            return False
    return True
