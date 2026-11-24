import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, HttpUrl, UrlConstraints

from .config import DATA, MEDIA


ASSETS = DATA / "editorial-assets"
REAGAN_GALLERY = (
    "https://www.reaganlibrary.gov/archives/audiovisual/"
    "white-house-photo-collection-galleries/meeting-celebrities"
)
STARTER_MEDIA = {
    "jackson-south-lawn.jpg": (
        "https://www.reaganlibrary.gov/public/2021-09/C21797-24A_0.jpg?yNqh4mPZMCxZoURymVI4WcJVMFvDyzFE="
    ),
    "jackson-reception.jpg": "https://www.reaganlibrary.gov/sites/default/files/2025-05/40-whpo-c21807-30.jpg",
    "funk-game-loop.mp3": "https://incompetech.com/music/royalty-free/mp3-royaltyfree/Funk%20Game%20Loop.mp3",
}
CreditUrl = Annotated[HttpUrl, UrlConstraints(max_length=200)]


@dataclass(frozen=True)
class Photo:
    path: Path
    label: str
    credit: str


class LicensedPhoto(BaseModel):
    subject: str = Field(min_length=1, max_length=80)
    file: str = Field(pattern=r"^[\w .-]+\.(jpg|jpeg|png)$", max_length=120)
    label: str = Field(min_length=1, max_length=48)
    credit: str = Field(min_length=1, max_length=160)
    source_url: CreditUrl
    license_url: CreditUrl


class LicensedTrack(BaseModel):
    file: str = Field(pattern=r"^[\w .-]+\.(mp3|wav|m4a)$", max_length=120)
    credit: str = Field(min_length=1, max_length=180)
    license_url: CreditUrl
    regions: list[str] = Field(default_factory=list)
    trend_url: CreditUrl | None = None
    trending_until: date | None = None


def catalog(filename, model):
    try:
        entries = json.loads((DATA / filename).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return
    for item in entries if isinstance(entries, list) else []:
        try:
            yield model.model_validate(item)
        except ValueError:
            continue


def photos_for(title):
    photos = []
    for row in catalog("photo-library.json", LicensedPhoto):
        path = ASSETS / row.file
        if re.search(rf"\b{re.escape(row.subject)}\b", title, re.IGNORECASE) and path.is_file():
            credit = f"Photo: {row.credit} (reframed). {row.source_url} {row.license_url}"
            photos.append(Photo(path, row.label, credit))
    if photos:
        return photos[:2]
    if re.search(r"\bMichael Jackson\b", title, re.IGNORECASE):
        credit = ("Photos: White House Photo Office, C21797-24A and C21807-30, "
                  f"courtesy Ronald Reagan Library (US public domain), reframed. {REAGAN_GALLERY}")
        for filename in ("jackson-south-lawn.jpg", "jackson-reception.jpg"):
            path = ASSETS / filename
            if path.is_file():
                photos.append(Photo(path, "WHITE HOUSE ARCHIVE · 1984", credit))
    return photos


def music_for(region):
    tracks = []
    today = datetime.now(timezone.utc).date()
    for track in catalog("music-library.json", LicensedTrack):
        path = DATA / "music" / track.file
        if path.is_file() and (not track.regions or region in track.regions):
            trending = bool(track.trend_url and track.trending_until and track.trending_until >= today)
            tracks.append((trending, path, track))
    if tracks:
        trending, path, track = max(tracks, key=lambda item: item[0])
        credit = f"Music: {track.credit} (edited). {track.license_url}"
        if trending:
            credit += f" Trend source: {track.trend_url}"
        return path, credit
    fallback = ASSETS / "funk-game-loop.mp3"
    if fallback.is_file():
        return fallback, (
            'Music: "Funk Game Loop" by Kevin MacLeod (CC BY 4.0), excerpt and mix. '
            "https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1100839 "
            "https://creativecommons.org/licenses/by/4.0/"
        )
    return None, None


def write_credits(folder, credits):
    path = folder / "media-credits.json"
    if credits:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(credits, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    else:
        path.unlink(missing_ok=True)


def media_credits(content_id):
    try:
        credits = json.loads((MEDIA / content_id / "media-credits.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(credits, list) or not all(isinstance(credit, str) for credit in credits):
        return []
    return credits


def credited_caption(content_id, caption, limit=2200):
    credits = media_credits(content_id)
    block = "\n\n".join(credits)
    return f"{caption[:max(0, limit - len(block) - 2)].rstrip()}\n\n{block}" if block else caption


def install_starter_media():
    from io import BytesIO

    import httpx
    from PIL import Image, ImageOps

    ASSETS.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=25, follow_redirects=True) as client:
        for filename, url in STARTER_MEDIA.items():
            target = ASSETS / filename
            if target.is_file():
                continue
            response = client.get(url)
            response.raise_for_status()
            temporary = target.with_suffix(".tmp")
            try:
                if target.suffix == ".jpg":
                    with Image.open(BytesIO(response.content)) as source:
                        photo = ImageOps.exif_transpose(source).convert("RGB")
                        photo.thumbnail((1600, 1800), Image.Resampling.LANCZOS)
                        photo.save(temporary, "JPEG", quality=93, optimize=True)
                elif response.content.startswith(b"ID3"):
                    temporary.write_bytes(response.content)
                else:
                    raise ValueError("The music provider did not return the expected MP3.")
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    install_starter_media()
