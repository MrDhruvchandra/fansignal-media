import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

if (ROOT / ".env").is_file():
    for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and key and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("'\x22"))


def setting(key, default=""):
    return os.environ.get(key) or default


def enabled(key):
    return setting(key) == "1"


def cloud_limit():
    return max(0, int(setting("CLOUD_DRAFTS_PER_MONTH", "0")))


default_data = ROOT / "data"
if os.name == "nt" and setting("LOCALAPPDATA"):
    default_data = Path(setting("LOCALAPPDATA")) / "AgenticContentStudio"
DATA = (ROOT / setting("STUDIO_DATA", str(default_data))).resolve()
MEDIA = DATA / "media"
PORT = int(setting("STUDIO_PORT", "8765"))
