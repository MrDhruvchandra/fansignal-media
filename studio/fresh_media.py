import hashlib
import html
import json
import logging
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
    "Shakira": "Q34424",
    "Michael Jackson": "Q2831",
    "BTS": "Q13580495",
    "BLACKPINK": "Q25056945",
    "Ella Fitzgerald": "Q1768",
    "Frank Sinatra": "Q40912",
    "Meryl Streep": "Q873",
    "Michael J. Fox": "Q395274",
    "Ray Charles": "Q544387",
    "Steven Spielberg": "Q8877",
    "Tom Cruise": "Q37079",
    "Cristiano Ronaldo": "Q11571",
    "Lionel Messi": "Q615",
    "Serena Williams": "Q11459",
    "Lewis Hamilton": "Q9673",
    "Max Verstappen": "Q2239218",
    "Fernando Alonso": "Q10514",
}
LICENSE = re.compile(r"https://creativecommons\.org/(?:licenses/by/(?:2\.0|2\.5|3\.0|4\.0)|publicdomain/zero/1\.0)/?")
IMAGE_HOSTS = {"upload.wikimedia.org", "thumb.wikimedia.org"}
NON_PHOTO_TITLES = re.compile(
    r"\b(with|and|poster|cover|logo|wax|statue|album|drawing|fan|fans|fan art|"
    r"impersonator|lookalike|collage|crop|cropped)\b", re.I)
COMMONS_SEARCH_PAGES = 4
PHOTO_LIMIT = 5 * 1024 * 1024
PHOTO_LOCK = Lock()
RESERVED = {}
LOG = logging.getLogger(__name__)


class FreshPhotoUnavailable(RuntimeError):
    pass


def text_value(metadata, name):
    value = metadata.get(name, {}).get("value", "")
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", value)).split())


def name_words(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def searchable_subject(subject):
    """Allow a specific subject to be searched even when it has no preset QID."""
    return (isinstance(subject, str) and 2 <= len(subject.strip()) <= 80
            and bool(re.fullmatch(r"[\w .’'-]+", subject, re.UNICODE))
            and bool(name_words(subject)))


def commons_candidates(subject, client):
    if not searchable_subject(subject):
        return
    # Category enumeration remains available when Commons text search is overloaded.
    categories = {
        "Carlos Sainz": [f"Carlos Sainz, Jr. in {year}" for year in range(2026, 2017, -1)],
        "Charles Leclerc": [f"Charles Leclerc in {year}" for year in range(2026, 2017, -1)],
        "Elton John": [f"Elton John in {year}" for year in range(2026, 1999, -1)],
        **{name: [f"{name} in {year}" for year in range(2026, 1999, -1)]
           for name in ("Jenson Button", "George Russell", "Fernando Alonso", "Felipe Massa",
                        "David Coulthard", "Daniel Ricciardo", "Ella Fitzgerald", "Robert Downey Jr.")},
    }
    for category in categories.get(subject, []):
        try:
            response = client.get(COMMONS_API, params={
                "action": "query", "generator": "categorymembers", "gcmtitle": "Category:" + category,
                "gcmtype": "file", "gcmlimit": 50, "prop": "imageinfo", "iiprop": "url|extmetadata|mime|size",
                "iiextmetadatafilter": "Artist|LicenseUrl|DateTimeOriginal|ImageDescription",
                "iiurlwidth": 960, "format": "json", "formatversion": 2,
            })
            response.raise_for_status()
            for page in response.json().get("query", {}).get("pages", []):
                info = (page.get("imageinfo") or [{}])[0]
                description = text_value(info.get("extmetadata", {}), "ImageDescription")
                title = page.get("title", "")
                words = name_words(subject)
                if words not in name_words(title + " " + description):
                    continue
                photo = commons_photo(page, "")
                if photo:
                    yield photo
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            continue
    query = (f"haswbstatement:P180={SUBJECTS[subject]}" if subject in SUBJECTS
             else f'"{subject.strip()}"')
    params = {
        "action": "query", "generator": "search",
        "gsrsearch": f"{query} filetype:bitmap",
        "gsrnamespace": 6, "gsrlimit": 36, "prop": "imageinfo", "iiprop": "url|extmetadata|mime|size",
        "iiextmetadatafilter": "Artist|LicenseUrl|DateTimeOriginal",
        "iiurlwidth": 960, "format": "json", "formatversion": 2,
    }
    subject_words = f" {name_words(subject)} "
    seen = set()
    following = {}
    for _ in range(COMMONS_SEARCH_PAGES):
        response = client.get(COMMONS_API, params={**params, **following})
        response.raise_for_status()
        data = response.json()
        if data.get("error"):
            raise ValueError("Wikimedia Commons rejected the photo search.")
        for page in data.get("query", {}).get("pages", []):
            photo = commons_photo(page, subject_words)
            if photo and photo[0] not in seen:
                seen.add(photo[0])
                yield photo
        following = data.get("continue")
        if not following:
            break


def commons_photo(page, subject_words):
    title = page.get("title", "").removeprefix("File:")
    words = name_words(title)
    if subject_words not in f" {words} " or NON_PHOTO_TITLES.search(words):
        return None
    images = page.get("imageinfo")
    if not images:
        return None
    info = images[0]
    if info.get("mime") != "image/jpeg" or min(info.get("width", 0), info.get("height", 0)) < 600:
        return None
    metadata = info.get("extmetadata", {})
    license_url = text_value(metadata, "LicenseUrl")
    artist = text_value(metadata, "Artist")
    if not LICENSE.fullmatch(license_url) or not 2 <= len(artist) <= 140:
        return None
    page_url = info.get("descriptionurl", "")
    image_url = info.get("thumburl", "")
    image = urlparse(image_url)
    source = urlparse(page_url)
    if (image.scheme != "https" or image.netloc not in IMAGE_HOSTS or
            source.scheme != "https" or source.netloc != "commons.wikimedia.org"):
        return None
    year = re.match(r"(19\d{2}|20\d{2})", text_value(metadata, "DateTimeOriginal"))
    label = "ARCHIVE PHOTO" + (" · " + year.group() if year else "")
    credit = f'Photo: {artist}, "{title}" (reframed). {page_url} {license_url}'
    return photo_path_name(page_url), image_url, label, credit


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
def select_photos(folder, title, subject, count, require_fresh=False, minimum=1):
    subject = subject or next((name for name in SUBJECTS if re.search(
        r"\b" + re.escape(name) + r"\b", title, re.I)), None)
    curated = photos_for(subject or title)
    with PHOTO_LOCK:
        if not (require_fresh or subject or curated):
            selections = []
        else:
            prior_credits, prior_digests = visual_history(folder)
            selections = attempt_selection(folder, subject, curated, prior_credits, prior_digests, count)
            if len(selections) < minimum:
                message = ("No unused, credited photo was available for this story." if minimum == 1 else
                           f"Long-form production requires {minimum} unused credited photos for this story.")
                raise FreshPhotoUnavailable(message)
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
    if not searchable_subject(subject) or len(chosen) >= count:
        return chosen

    cache = folder.parent.parent / "editorial-assets" / "commons"
    cache.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=8, headers={"User-Agent": USER_AGENT}) as client:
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
        except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError) as error:
            LOG.warning("Wikimedia Commons photo search interrupted for %s (%s).", subject, type(error).__name__)
    return chosen


