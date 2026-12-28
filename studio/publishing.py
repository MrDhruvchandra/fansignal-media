import hashlib
import hmac
import re
import time
from datetime import datetime
from urllib.parse import quote, urlparse

import httpx

from .config import MEDIA, enabled, setting
from .creation import StudioError
from .editorial_media import credited_caption, media_credits
from .models import Approval, Draft, VIDEO_ASSETS


class PublishUncertain(StudioError):
    pass


class YouTubeUploadLimit(StudioError):
    pass


YOUTUBE_LIMIT_MESSAGE = "YouTube's daily upload limit was reached. The studio will retry after 24 hours."
YOUTUBE_RESUME_KEY = "youtube_upload_resume_at"


def youtube_resume_at(conn, now):
    row = conn.execute("SELECT value FROM settings WHERE key=? AND value>?", (YOUTUBE_RESUME_KEY, now)).fetchone()
    return row["value"] if row else None


def pace_youtube_queue(conn, earliest, interval):
    # Only automatic editions use the two-hour cadence. Manual uploads keep their requested times.
    last = conn.execute("""SELECT max(delivery.updated_at) FROM delivery
        JOIN campaign ON campaign.content_id=delivery.content_id
        WHERE delivery.platform='youtube' AND delivery.state='published'
        AND campaign.daily_key IS NOT NULL""").fetchone()[0]
    available = datetime.fromisoformat(earliest)
    if last:
        available = max(available, datetime.fromisoformat(last) + interval)
    waiting = conn.execute("""SELECT delivery.content_id, delivery.due_at FROM delivery
        JOIN campaign ON campaign.content_id=delivery.content_id
        JOIN content ON content.id=delivery.content_id
        WHERE content.state='approved' AND delivery.platform='youtube' AND delivery.state='scheduled'
        AND campaign.daily_key IS NOT NULL ORDER BY delivery.rowid""").fetchall()
    for content_id, due in waiting:
        requested = datetime.fromisoformat(due)
        slot = max(available, requested)
        if slot > requested:
            conn.execute("UPDATE delivery SET due_at=? WHERE content_id=? AND platform='youtube'",
                         (slot.isoformat(timespec="seconds"), content_id))
        available = slot + interval


def check_youtube_upload_limit(response):
    if response.status_code not in {400, 403, 429}:
        return
    try:
        reasons = response.json()["error"]["errors"]
        limited = any(entry.get("reason") == "uploadLimitExceeded" for entry in reasons)
    except (KeyError, ValueError, TypeError, AttributeError):
        return
    if limited:
        raise YouTubeUploadLimit(YOUTUBE_LIMIT_MESSAGE)


def connection_ready(platform):
    if platform == "youtube":
        return bool(all(setting(key) for key in (
            "YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN",
        )) and setting("YOUTUBE_MADE_FOR_KIDS") in {"0", "1"}
            and setting("YOUTUBE_PRIVACY", "private") in {"private", "unlisted", "public"})
    base = urlparse(setting("INSTAGRAM_PUBLIC_MEDIA_BASE"))
    return bool(setting("INSTAGRAM_ACCESS_TOKEN")
                and re.fullmatch(r"[0-9]+", setting("INSTAGRAM_USER_ID"))
                and re.fullmatch(r"v[0-9]+\.[0-9]+", setting("INSTAGRAM_API_VERSION"))
                and base.scheme == "https" and base.hostname and not base.username
                and not base.query and not base.fragment
                and len(setting("INSTAGRAM_MEDIA_SECRET")) >= 32)


def media_signature(content_id, filename, expires):
    key = setting("INSTAGRAM_MEDIA_SECRET").encode()
    value = f"{content_id}/{filename}/{expires}".encode()
    return hmac.new(key, value, hashlib.sha256).hexdigest()


def instagram_media_url(content_id, filename):
    expires = int(time.time()) + 7200
    base = setting("INSTAGRAM_PUBLIC_MEDIA_BASE").rstrip("/")
    return (f"{base}/published-media/{content_id}/{filename}"
            f"?expires={expires}&signature={media_signature(content_id, filename, expires)}")


def google_headers(client, refresh_token=None):
    response = client.post("https://oauth2.googleapis.com/token", data={
        "client_id": setting("YOUTUBE_CLIENT_ID"),
        "client_secret": setting("YOUTUBE_CLIENT_SECRET"),
        "refresh_token": refresh_token or setting("YOUTUBE_REFRESH_TOKEN"),
        "grant_type": "refresh_token",
    })
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def final_response(call, platform):
    try:
        response = call()
        response.raise_for_status()
        remote_id = response.json().get("id")
        if not remote_id:
            raise ValueError("No remote ID")
        return str(remote_id)
    except httpx.HTTPStatusError as error:
        if platform == "YouTube":
            check_youtube_upload_limit(error.response)
        if error.response.status_code in {400, 401, 403, 404, 413, 415, 422, 429}:
            raise StudioError(f"{platform} rejected the upload (HTTP {error.response.status_code}).") from error
        raise PublishUncertain(f"Check {platform} for an upload before trying again.") from error
    except (httpx.RequestError, ValueError, AttributeError) as error:
        raise PublishUncertain(f"Check {platform} for an upload before trying again.") from error


def youtube(client, record, draft, caption):
    if draft.upload_sound:
        raise StudioError("Add the sound and upload this Short in the YouTube app.")
    path = MEDIA / record["id"] / VIDEO_ASSETS[record["format"]]
    try:
        headers = google_headers(client)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 400:
            try:
                reason = error.response.json().get("error")
            except (AttributeError, ValueError):
                reason = None
            if reason == "invalid_grant":
                raise StudioError("YouTube authorization expired or was revoked. Reconnect the channel, then retry this upload.") from error
        raise
    qa = Approval.model_validate_json(record["qa"])
    size = path.stat().st_size
    response = client.post(
        "https://www.googleapis.com/upload/youtube/v3/videos",
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={**headers, "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"},
        json={
            "snippet": {"title": draft.title, "description": credited_caption(record["id"], caption),
                        "tags": [tag[1:] for tag in draft.hashtags], "categoryId": "22"},
            "status": {"privacyStatus": setting("YOUTUBE_PRIVACY", "private"),
                       "selfDeclaredMadeForKids": setting("YOUTUBE_MADE_FOR_KIDS") == "1",
                       "containsSyntheticMedia": qa.synthetic_media},
        },
    )
    check_youtube_upload_limit(response)
    response.raise_for_status()
    upload_url = response.headers.get("Location", "")
    parsed = urlparse(upload_url)
    if parsed.scheme != "https" or parsed.hostname != "www.googleapis.com":
        raise StudioError("YouTube did not provide an expected upload endpoint.")
    with path.open("rb") as video:
        return final_response(lambda: client.put(upload_url,
            headers={**headers, "Content-Type": "video/mp4", "Content-Length": str(size)},
            content=iter(lambda: video.read(256 * 1024), b"")), "YouTube")


def instagram_url(path):
    return f"https://graph.instagram.com/{setting('INSTAGRAM_API_VERSION')}/{path}"


def instagram_headers():
    return {"Authorization": f"Bearer {setting('INSTAGRAM_ACCESS_TOKEN')}"}


def instagram(client, record, caption):
    headers = instagram_headers()
    account = setting("INSTAGRAM_USER_ID")
    reel = record["format"] == "vertical"
    filename = "short.mp4" if reel else "post.jpg"
    url = instagram_media_url(record["id"], filename)
    media = {"video_url": url, "media_type": "REELS", "share_to_feed": "true"} if reel else {"image_url": url}
    response = client.post(instagram_url(f"{account}/media"), headers=headers,
                           data={"caption": credited_caption(record["id"], caption), **media})
    response.raise_for_status()
    container = quote(str(response.json()["id"]), safe="")
    for attempt in range(15):
        response = client.get(instagram_url(container), headers=headers, params={"fields": "status_code"})
        response.raise_for_status()
        status = response.json()["status_code"]
        if status == "FINISHED":
            break
        if status != "IN_PROGRESS":
            raise StudioError(f"Instagram could not prepare the media ({status}).")
        if attempt < 14:
            time.sleep(4)
    else:
        raise StudioError("Instagram is still processing the media. No publish request was sent.")
    return final_response(lambda: client.post(
        instagram_url(f"{account}/media_publish"), headers=headers, data={"creation_id": container},
    ), "Instagram")


def has_editorial_visual(content_id):
    return any(credit.startswith(("Photo:", "Photos:", "Video:")) for credit in media_credits(content_id))


def deliver(record, platform):
    if not enabled("ENABLE_PUBLISHING") or not connection_ready(platform):
        raise StudioError("Publishing is disabled or this connection needs configuration.")
    if record["format"] in VIDEO_ASSETS and not has_editorial_visual(record["id"]):
        raise StudioError("Video needs a credited photo or licensed video clip before publishing.")
    draft = Draft.model_validate_json(record["draft"])
    if draft.upload_sound:
        raise StudioError("This video needs its sound added in the platform's upload editor.")
    caption = (draft.caption + "\n\n" + " ".join(draft.hashtags)).strip()
    try:
        with httpx.Client(timeout=httpx.Timeout(100, connect=10)) as client:
            if platform == "youtube":
                return youtube(client, record, draft, caption)
            return instagram(client, record, caption)
    except httpx.HTTPStatusError as error:
        raise StudioError(f"{platform.title()} setup or media preparation returned HTTP {error.response.status_code}.") from error
    except (httpx.RequestError, OSError, KeyError, ValueError) as error:
        raise StudioError(f"{platform.title()} setup or media preparation failed.") from error


def metrics(platform, remote_id):
    with httpx.Client(timeout=15) as client:
        if platform == "youtube":
            response = client.get("https://www.googleapis.com/youtube/v3/videos",
                headers=google_headers(client), params={"id": remote_id, "part": "statistics"})
            response.raise_for_status()
            stats = response.json()["items"][0]["statistics"]
            views = int(stats["viewCount"]) if "viewCount" in stats else None
            likes = int(stats["likeCount"]) if "likeCount" in stats else None
            return views, likes, f"https://www.youtube.com/watch?v={quote(remote_id, safe='')}"
        response = client.get(instagram_url(quote(remote_id, safe="")), headers=instagram_headers(),
                              params={"fields": "like_count,permalink"})
        response.raise_for_status()
        data = response.json()
        url = data.get("permalink") or ""
        permalink = url if re.fullmatch(r"https://(?:www\.)?instagram\.com/(?:reel|p)/[\w-]+/?", url) else None
        views = None
        try:
            insight = client.get(instagram_url(quote(remote_id, safe="") + "/insights"),
                                 headers=instagram_headers(), params={"metric": "views"})
            if insight.is_success:
                values = next((item.get("values", []) for item in insight.json().get("data", [])
                               if item.get("name") == "views"), [])
                if values and isinstance(values[-1].get("value"), int):
                    views = values[-1]["value"]
        except (httpx.RequestError, ValueError, AttributeError):
            pass
        return views, data.get("like_count"), permalink
