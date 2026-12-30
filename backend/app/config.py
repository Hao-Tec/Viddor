import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Check if running inside docker or locally
IN_DOCKER = os.path.exists("/.dockerenv") or os.environ.get("RUNNING_IN_DOCKER") == "true"

DOWNLOAD_DIR = Path(os.environ.get("DOWNLOAD_DIR", "/downloads" if IN_DOCKER else str(BASE_DIR / "downloads"))).resolve()
DATA_DIR = Path(os.environ.get("DATA_DIR", "/app/data" if IN_DOCKER else str(BASE_DIR / "data"))).resolve()
COOKIES_FILE = DATA_DIR / "cookies.txt"
CONFIG_FILE = DATA_DIR / "config.json"
QUEUE_FILE = DATA_DIR / "queue.json"

DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)

PORT = int(os.environ.get("PORT", 8080))
HOST = os.environ.get("HOST", "0.0.0.0")
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT", 3))
ALLOWED_ORIGINS = [
    o.strip().rstrip("/")
    for o in os.environ.get("ALLOWED_ORIGINS", "").split(",")
    if o.strip()
]
ALLOW_PRIVATE_URLS = os.environ.get("ALLOW_PRIVATE_URLS", "false").strip().lower() in ("1", "true", "yes")
# Optional Basic Auth password or "user:password" to lock Viddor dashboard on LAN/VPS
VIDDOR_AUTH = os.environ.get("VIDDOR_AUTH", "").strip()
