import os
from datetime import datetime
from pathlib import Path
from typing import List, Set, Tuple, Dict
from .config import COOKIES_FILE
from .models import CookieStatus

KNOWN_SERVICES = [
    ("YouTube", ["youtube.com", "googlevideo.com", "google.com", "youtu.be"]),
    ("Bilibili", ["bilibili.com", "bilibili.tv", "bilivideo.com"]),
    ("Instagram", ["instagram.com"]),
    ("TikTok", ["tiktok.com", "byteoversea.com", "ibytedtos.com"]),
    ("Twitter/X", ["twitter.com", "x.com", "twimg.com"]),
    ("Facebook", ["facebook.com", "fbcdn.net"]),
    ("Twitch", ["twitch.tv"]),
    ("Reddit", ["reddit.com"]),
    ("Crunchyroll", ["crunchyroll.com", "vrv.co"]),
    ("Vimeo", ["vimeo.com"]),
    ("Patreon", ["patreon.com"]),
    ("SoundCloud", ["soundcloud.com"]),
    ("Dailymotion", ["dailymotion.com"]),
    ("Niconico", ["nicovideo.jp"]),
    ("Weibo", ["weibo.com", "weibo.cn"]),
    ("Douyin", ["douyin.com"]),
    ("Pinterest", ["pinterest.com"]),
    ("Threads", ["threads.net"]),
    ("VK", ["vk.com"]),
    ("Spotify", ["spotify.com"]),
]

def extract_cookie_domains_and_services(file_path: Path) -> Tuple[Set[str], Set[str]]:
    domains: Set[str] = set()
    services: Set[str] = set()
    
    if not file_path.exists():
        return domains, services

    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            # Handle curl / yt-dlp HttpOnly prefix
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_"):]
            elif line.startswith("#"):
                continue
                
            parts = line.split("\t")
            if len(parts) >= 1:
                raw_domain = parts[0].strip()
                if not raw_domain:
                    continue
                clean_domain = raw_domain.lstrip(".").lower()
                domains.add(clean_domain)
                
                matched = False
                for service_name, patterns in KNOWN_SERVICES:
                    for pat in patterns:
                        if pat in clean_domain:
                            services.add(service_name)
                            matched = True
                            break
                    if matched:
                        break

    # If no known service recognized, surface the primary domain names
    if not services and domains:
        for d in sorted(domains)[:3]:
            services.add(d)

    return domains, services

def get_cookies_status() -> CookieStatus:
    if not COOKIES_FILE.exists() or COOKIES_FILE.stat().st_size == 0:
        return CookieStatus(
            present=False,
            size_bytes=0,
            domains=[],
            detected_services=[],
            domains_count=0,
            youtube_ready=False
        )
    
    try:
        size = COOKIES_FILE.stat().st_size
        mtime = datetime.fromtimestamp(COOKIES_FILE.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        domains, services = extract_cookie_domains_and_services(COOKIES_FILE)
        
        has_youtube = "YouTube" in services
        
        return CookieStatus(
            present=True,
            size_bytes=size,
            domains=sorted(list(domains))[:15],
            detected_services=sorted(list(services)),
            domains_count=len(domains),
            youtube_ready=has_youtube,
            last_modified=mtime
        )
    except Exception:
        return CookieStatus(
            present=False,
            size_bytes=0,
            domains=[],
            detected_services=[],
            domains_count=0,
            youtube_ready=False
        )

def _is_valid_netscape_cookie_line(line: str) -> bool:
    """Returns True if line is a valid 7-column Netscape HTTP cookie entry."""
    if not line:
        return False
    if line.startswith("#") and not line.startswith("#HttpOnly_"):
        return False
    parts = line.split("\t")
    if len(parts) < 7:
        return False
    domain = parts[0]
    if domain.startswith("#HttpOnly_"):
        domain = domain[len("#HttpOnly_"):]
    if not domain or " " in domain:
        return False
    if parts[1].upper() not in ("TRUE", "FALSE"):
        return False
    if not parts[2]:
        return False
    if parts[3].upper() not in ("TRUE", "FALSE"):
        return False
    exp = parts[4].strip()
    if exp and not exp.isdigit():
        return False
    if not parts[5]:
        return False
    return True


def merge_netscape_cookies(existing_text: str, new_text: str) -> str:
    cookies_map: Dict[Tuple[str, str, str], str] = {}
    keys_order: List[Tuple[str, str, str]] = []

    def parse_and_accumulate(text: str):
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not _is_valid_netscape_cookie_line(line):
                continue
            parts = line.split("\t")
            domain = parts[0]
            clean_domain = domain
            if clean_domain.startswith("#HttpOnly_"):
                clean_domain = clean_domain[len("#HttpOnly_"):]
            clean_domain = clean_domain.lstrip(".").lower()
            path = parts[2]
            name = parts[5]
            key = (clean_domain, path, name)
            if key not in cookies_map:
                keys_order.append(key)
            cookies_map[key] = line

    if existing_text:
        parse_and_accumulate(existing_text)
    if new_text:
        parse_and_accumulate(new_text)

    header = "# Netscape HTTP Cookie File\n# Multi-platform authentication cookies managed by Viddor\n\n"
    merged_lines = [cookies_map[k] for k in keys_order]
    return header + "\n".join(merged_lines) + "\n"

def _has_cookie_entries(text: str) -> bool:
    """Returns True if text contains at least one valid 7-column Netscape cookie line."""
    for raw_line in text.splitlines():
        if _is_valid_netscape_cookie_line(raw_line.strip()):
            return True
    return False

def save_cookies_text(text: str, merge: bool = True) -> CookieStatus:
    if not isinstance(text, str) or not _has_cookie_entries(text):
        raise ValueError("No valid cookie entries found. Export cookies in Netscape cookies.txt format.")

    COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    
    if merge and COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0:
        try:
            with open(COOKIES_FILE, "r", encoding="utf-8", errors="ignore") as f:
                existing_text = f.read()
            final_text = merge_netscape_cookies(existing_text, text)
        except Exception:
            final_text = merge_netscape_cookies("", text)
    else:
        final_text = merge_netscape_cookies("", text)

    temp_cookies = COOKIES_FILE.with_suffix(".tmp")
    with open(temp_cookies, "w", encoding="utf-8") as f:
        f.write(final_text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp_cookies, COOKIES_FILE)
    if os.name == "posix":
        try:
            dir_fd = os.open(str(COOKIES_FILE.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    return get_cookies_status()

def delete_cookies() -> bool:
    if COOKIES_FILE.exists():
        try:
            COOKIES_FILE.unlink()
            return True
        except Exception:
            return False
    return True
