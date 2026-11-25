"""Comparable first-week measurements for Shorts published by the studio."""

import json
from datetime import datetime, timedelta, timezone
from threading import Lock
from zoneinfo import ZoneInfo

import httpx

from .config import setting
from .publishing import connection_ready, google_headers
from .store import db, timestamp


PACIFIC = ZoneInfo("America/Los_Angeles")
WINDOWS = (1, 7)
COLUMNS = ("engagedViews", "averageViewPercentage", "subscribersGained")
REPORT_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
REFRESH_LOCK = Lock()
STATUS_KEY = "youtube_retention_status"


def targets(conn, now):
    cutoff = (now - timedelta(days=120)).isoformat(timespec="seconds")
    today = now.astimezone(PACIFIC).date()
    rows = conn.execute("""SELECT delivery.content_id, delivery.remote_id, delivery.updated_at,
                                 window.days, retention.checked_at
                          FROM delivery JOIN content ON content.id=delivery.content_id
                          CROSS JOIN (SELECT 1 AS days UNION ALL SELECT 7) AS window
                          LEFT JOIN youtube_retention AS retention
                             ON retention.content_id=delivery.content_id AND retention.days=window.days
                          WHERE delivery.platform='youtube' AND delivery.state='published'
                            AND delivery.remote_id IS NOT NULL AND content.format='vertical'
                            AND delivery.updated_at>=? AND retention.engaged_views IS NULL
                            AND (retention.checked_at IS NULL OR retention.checked_at<?)
                          ORDER BY retention.checked_at, delivery.updated_at, window.days""",
                        (cutoff, (now - timedelta(days=1)).isoformat(timespec="seconds")))
    for row in rows:
        start = datetime.fromisoformat(row["updated_at"]).astimezone(PACIFIC).date()
        end = start + timedelta(days=row["days"] - 1)
        # YouTube can truncate a request at its newest available date. Allow three days for reporting.
        if end <= today - timedelta(days=3):
            yield row, start, end


def report(client, headers, video, start, end):
    response = client.get(REPORT_URL, headers=headers, params={
        "ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat(),
        "metrics": ",".join(COLUMNS), "filters": f"video=={video}",
    })
    response.raise_for_status()
    data = response.json()
    if not data.get("rows"):
        return None, None, None
    values = dict(zip((column["name"] for column in data["columnHeaders"]), data["rows"][0]))
    return int(values["engagedViews"]), float(values["averageViewPercentage"]), int(values["subscribersGained"])


def failure_message(error):
    if isinstance(error, httpx.HTTPStatusError):
        response = error.response
        try:
            details = response.json().get("error", {})
            reasons = {item.get("reason") for section in ("errors", "details") for item in details.get(section, [])}
        except (ValueError, TypeError, AttributeError):
            reasons = set()
        if reasons.intersection({"SERVICE_DISABLED", "accessNotConfigured"}):
            return "Enable the YouTube Analytics API in the Google Cloud project used by FanSignal."
        if response.status_code in {401, 403} and not reasons.intersection({"quotaExceeded", "rateLimitExceeded"}):
            return "Authorize YouTube Analytics read access for the connected YouTube channel."
    return "YouTube Analytics is temporarily unavailable. Saved reports are still visible."


def refresh_reports(conn, jobs):
    with httpx.Client(timeout=5) as client:
        headers = google_headers(client, setting("YOUTUBE_ANALYTICS_REFRESH_TOKEN") or None)
        updated = 0
        for row, start, end in jobs:
            try:
                metrics = report(client, headers, row["remote_id"], start, end)
            except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError) as exc:
                return updated, failure_message(exc)
            conn.execute("""INSERT INTO youtube_retention
                         (content_id, days, checked_at, engaged_views, average_view_percentage, subscribers_gained)
                         VALUES (?, ?, ?, ?, ?, ?)
                         ON CONFLICT(content_id, days) DO UPDATE SET checked_at=excluded.checked_at,
                             engaged_views=excluded.engaged_views,
                             average_view_percentage=excluded.average_view_percentage,
                             subscribers_gained=excluded.subscribers_gained""",
                         (row["content_id"], row["days"], timestamp(), *metrics))
            conn.commit()
            updated += int(metrics[0] is not None)
    return updated, None


def refresh(force=False):
    if not connection_ready("youtube") or not REFRESH_LOCK.acquire(blocking=False):
        return 0
    try:
        now = datetime.now(timezone.utc)
        with db() as conn:
            saved = conn.execute("SELECT value FROM settings WHERE key=?", (STATUS_KEY,)).fetchone()
            if (not force and saved
                    and datetime.fromisoformat(json.loads(saved["value"])["checked_at"]) > now - timedelta(hours=6)):
                return 0
            jobs = list(targets(conn, now))[:8]
            if not jobs:
                return 0
            try:
                updated, error = refresh_reports(conn, jobs)
            except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError) as exc:
                updated, error = 0, failure_message(exc)
            conn.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",
                         (STATUS_KEY, json.dumps({"checked_at": timestamp(), "error": error})))
            return updated
    finally:
        REFRESH_LOCK.release()


def snapshot(conn):
    today = datetime.now(timezone.utc).astimezone(PACIFIC).date()
    status_row = conn.execute("SELECT value FROM settings WHERE key=?", (STATUS_KEY,)).fetchone()
    deliveries = conn.execute("""SELECT content.id, content.topic, content.draft, delivery.updated_at AS published_at,
                                       campaign.series, campaign.beat
                                FROM delivery JOIN content ON delivery.content_id=content.id
                                LEFT JOIN campaign ON campaign.content_id=content.id
                                WHERE delivery.platform='youtube' AND delivery.state='published'
                                AND content.format='vertical' ORDER BY delivery.updated_at DESC LIMIT 100""").fetchall()
    reports = {}
    if deliveries:
        keys = [row["id"] for row in deliveries]
        for row in conn.execute(f"""SELECT * FROM youtube_retention WHERE content_id
                                  IN ({','.join('?' for _ in keys)})""", keys):
            reports.setdefault(row["content_id"], {})[row["days"]] = dict(row)
    posts = []
    for row in deliveries:
        days = reports.get(row["id"], {})
        first = datetime.fromisoformat(row["published_at"]).astimezone(PACIFIC).date()
        windows = {}
        for length in WINDOWS:
            saved = days.get(length)
            if saved and saved["engaged_views"] is not None:
                windows[length] = {key: saved[key] for key in
                                   ("engaged_views", "average_view_percentage", "subscribers_gained")}
            else:
                windows[length] = {"pending": first + timedelta(days=length + 2) > today or not saved}
        draft = json.loads(row["draft"]) if row["draft"] else {}
        posts.append({"id": row["id"], "title": draft.get("title", row["topic"]), "series": row["series"],
                      "beat": row["beat"], "published_at": row["published_at"], "windows": windows})
    return {"posts": posts, **(json.loads(status_row["value"]) if status_row else {})}
