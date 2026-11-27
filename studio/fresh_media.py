import hashlib
import html
import json
import re
from contextlib import contextmanager
from io import BytesIO
from threading import Lock
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageOps

from .editorial_media import Photo, media_credits, photos_for

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "FanSignalMedia/1.0 (https://www.youtube.com/@fansignalmedia)"
SUBJECTS = {
    "Taylor Swift": "Q26876",
    "Elton John": "Q2808",
    "Robert Downey Jr": "Q165219",
    "Michael Jackson": "Q2831",
    "BTS": "Q13580495",
    "BLACKPINK": "Q23839597",
}
LICENSE = re.compile(r"https://creativecommons\.org/(?:licenses/by/(?:2\.0|2\.5|3\.0|4\.0)|publicdomain/zero/1\.0)/?")
IMAGE_HOSTS = {"upload.wikimedia.org", "thumb.wikimedia.org"}
PHOTO_LIMIT = 5 * 1024 * 1024
PHOTO_LOCK = Lock()
RESERVED = {}


class FreshPhotoUnavailable(RuntimeError):
    pass


def text_value(metadata, name):
    value = metadata.get(name, {}).get("value", "")
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", value)).split())


def commons_candidates(subject, client):
    response = client.get(COMMONS_API, params={
        "action": "query", "generator": "search",
        "gsrsearch": f'haswbstatement:P180={SUBJECTS[subject]} intitle:"{subject}" filetype:bitmap',
        "gsrnamespace": 6, "gsrlimit": 24, "prop": "imageinfo", "iiprop": "url|extmetadata|mime|size",
        "iiextmetadatafilter": "Artist|LicenseShortName|LicenseUrl|DateTimeOriginal",
        "iiurlwidth": 960, "format": "json", "formatversion": 2,
    })
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", [])
    for page in pages:
        title = page["title"].removeprefix("File:")
        if re.search(r"\b(with|and|poster|cover|logo|wax|statue|album|drawing|fan art|high res version)\b", title, re.I):
            continue
        if re.search(r"\b" + re.escape(subject) + r"\b", title, re.I) is None:
            continue
        info = page["imageinfo"][0]
        if info.get("mime") != "image/jpeg" or min(info.get("width", 0), info.get("height", 0)) < 600:
            continue
        metadata = info.get("extmetadata", {})
        license_url = text_value(metadata, "LicenseUrl")
        artist = text_value(metadata, "Artist")
        if not LICENSE.fullmatch(license_url) or not 2 <= len(artist) <= 140:
            continue
        page_url = info.get("descriptionurl", "")
        image_url = info.get("thumburl", "")
        image = urlparse(image_url)
        source = urlparse(page_url)
        if (image.scheme != "https" or image.netloc not in IMAGE_HOSTS or
                source.scheme != "https" or source.netloc != "commons.wikimedia.org"):
            continue
        year = re.match(r"(19\d{2}|20\d{2})", text_value(metadata, "DateTimeOriginal"))
        label = "ARCHIVE PHOTO" + (" · " + year.group() if year else "")
        credit = f'Photo: {artist}, "{title}" (reframed). {page_url} {license_url}'
        yield photo_path_name(page_url), image_url, label, credit


def photo_path_name(source_url):
    return hashlib.sha256(source_url.encode()).hexdigest() + ".jpg"


def download_photo(client, url, destination):
    data = bytearray()
    with client.stream("GET", url) as response:
        response.raise_for_status()
        for piece in response.iter_bytes():
            data.extend(piece)
            if len(data) > PHOTO_LIMIT:
                raise ValueError("The Wikimedia image exceeds the media size limit.")
    with Image.open(BytesIO(data)) as bitmap:
        if bitmap.format != "JPEG" or bitmap.width * bitmap.height > 12_000_000:
            raise ValueError("The Wikimedia image is not a supported photograph.")
        bitmap = ImageOps.exif_transpose(bitmap).convert("RGB")
        bitmap.thumbnail((1280, 1280))
        partial = destination.with_suffix(".part")
        bitmap.save(partial, format="JPEG", quality=92)
        partial.replace(destination)


def fingerprint(path):
    with Image.open(path) as photo:
        grid = ImageOps.exif_transpose(photo).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        bits = 0
        for row in range(8):
            for col in range(8):
                bits = (bits << 1) | (grid.getpixel((col, row)) > grid.getpixel((col + 1, row)))
    return f"{bits:016x}"


def resemblance(digest, previous):
    return any((int(digest, 16) ^ int(other, 16)).bit_count() <= 6 for other in previous)


def visual_history(folder):
    credits, digests = set(), set()
    for other in folder.parent.iterdir():
        if not other.is_dir() or other == folder:
            continue
        # Credits from older renders conservatively count as prior use.
        try:
            values = json.loads((other / "media-credits.json").read_text(encoding="utf-8"))
            credits.update(value for value in values if isinstance(value, str) and value.startswith(("Photo:", "Photos:")))
        except (OSError, ValueError, TypeError):
            pass
        try:
            values = json.loads((other / "visuals.json").read_text(encoding="utf-8"))
            digests.update(value for value in values if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{16}", value))
        except (OSError, ValueError, TypeError):
            pass
    for active in RESERVED.values():
        digests.update(active)
    return credits, digests


@contextmanager
def select_photos(folder, title, subject, count, require_fresh=False):
    subject = subject or next((name for name in SUBJECTS if re.search(
        r"\b" + re.escape(name) + r"\b", title, re.I)), None)
    curated = photos_for(subject or title)
    with PHOTO_LOCK:
        if not (require_fresh or subject or curated):
            selections = []
        else:
            prior_credits, prior_digests = visual_history(folder)
            selections = attempt_selection(folder, subject, curated, prior_credits, prior_digests, count)
            if not selections:
                raise FreshPhotoUnavailable("No unused, credited photo was available for this story.")
            RESERVED[folder] = [digest for _, digest in selections]
    try:
        yield [photo for photo, _ in selections]
        if selections:
            pending = folder / "visuals.tmp"
            pending.write_text(json.dumps([digest for _, digest in selections]), encoding="utf-8")
            pending.replace(folder / "visuals.json")
    finally:
        with PHOTO_LOCK:
            RESERVED.pop(folder, None)


def attempt_selection(folder, subject, curated, previous_credits, previous_digests, count):
    chosen = []

    def consider(photo):
        if photo.credit in previous_credits:
            return
        try:
            digest = fingerprint(photo.path)
        except (OSError, ValueError):
            return
        if not resemblance(digest, previous_digests) and not resemblance(digest, (key for _, key in chosen)):
            chosen.append((photo, digest))

    for photo in curated:
        consider(photo)
        if len(chosen) >= count:
            break
    if subject not in SUBJECTS or len(chosen) >= count:
        return chosen

    cache = folder.parent.parent / "editorial-assets" / "commons"
    cache.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=5, headers={"User-Agent": USER_AGENT}) as client:
        try:
            for name, url, label, credit in commons_candidates(subject, client):
                if credit in previous_credits:
                    continue
                path = cache / name
                try:
                    if not path.is_file():
                        download_photo(client, url, path)
                    consider(Photo(path, label, credit))
                except (httpx.HTTPError, OSError, ValueError, Image.DecompressionBombError):
                    continue
                if len(chosen) >= count:
                    break
        except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError):
            pass
    return chosen

