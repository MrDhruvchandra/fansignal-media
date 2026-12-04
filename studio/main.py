import hmac
import json
import logging
import re
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request as HttpRequest
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from . import company, retention
from .config import MEDIA, PORT, ROOT, cloud_limit, enabled, setting
from .fresh_media import FreshPhotoUnavailable
from .creation import StudioError, cloud_ready, create_draft, ffmpeg, render
from .editorial_media import credited_caption
from .models import Approval, Draft, Pause, Request, Schedule, VIDEO_ASSETS, PUBLISH_FORMATS
from .publishing import (
    YOUTUBE_LIMIT_MESSAGE, YOUTUBE_RESUME_KEY, PublishUncertain, YouTubeUploadLimit,
    connection_ready, deliver, media_signature, pace_youtube_queue, youtube_resume_at,
)
from .store import db, initialize, paused, timestamp

LOG = logging.getLogger(__name__)
FILES = {"post.jpg", "cover.jpg", *VIDEO_ASSETS.values()}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "testserver"}


def claim(conn, table, state, pending, key_columns, constraint="", arguments=()):
    row = conn.execute(
        f"SELECT * FROM {table} WHERE state IN ({','.join('?' for _ in pending)}) {constraint}",
        (*pending, *arguments),
    ).fetchone()
    if row:
        key = " AND ".join(f"{column}=?" for column in key_columns)
        conn.execute(f"UPDATE {table} SET state=?, error=NULL, updated_at=? WHERE {key}",
                     (state, timestamp(), *(row[column] for column in key_columns)))
    return row


def next_job():
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if paused(conn):
            return None
        if enabled("ENABLE_PUBLISHING"):
            now = timestamp()
            company.hold_outdated_editions(conn, now)
            recent_cutoff = (datetime.fromisoformat(now) - company.RESEARCH_INTERVAL).isoformat(timespec="seconds")
            delivery = claim(conn, "delivery", "publishing", ("scheduled",),
                ("content_id", "platform"), """
                AND due_at<=? AND (platform<>'youtube' OR ? IS NULL)
                AND EXISTS (SELECT 1 FROM content WHERE id=delivery.content_id AND state='approved')
                AND NOT EXISTS (
                    SELECT 1 FROM campaign WHERE content_id=delivery.content_id AND daily_key IS NULL
                    AND NOT EXISTS (SELECT 1 FROM campaign_event
                        WHERE campaign_id=campaign.id AND detail=?)
                )
                AND (
                    NOT EXISTS (SELECT 1 FROM campaign WHERE content_id=delivery.content_id AND daily_key IS NOT NULL)
                    OR NOT EXISTS (
                        SELECT 1 FROM delivery AS recent JOIN campaign ON campaign.content_id=recent.content_id
                        WHERE recent.platform=delivery.platform AND recent.state='published'
                        AND campaign.daily_key IS NOT NULL AND recent.updated_at>?
                    )
                )
                ORDER BY due_at, rowid LIMIT 1""",
                (now, youtube_resume_at(conn, now), company.APPROVAL_EVENT, recent_cutoff))
            if delivery:
                content = conn.execute("SELECT * FROM content WHERE id=?", (delivery["content_id"],)).fetchone()
                return content, delivery
        content = claim(conn, "content", "generating", ("queued",), ("id",),
                        "ORDER BY updated_at LIMIT 1")
        return (content, None) if content else None


def run_generation(record):
    try:
        record = dict(record)
        if record["provider"] == "company":
            with db() as conn:
                campaign = conn.execute("SELECT region,beat,series FROM campaign WHERE content_id=?", (record["id"],)).fetchone()
            if campaign:
                record.update({"voice_language": company.MARKETS[campaign["region"]][2],
                               "visual_style": campaign["beat"], "market": campaign["region"],
                               "series": campaign["series"]})
        if record["draft"]:
            draft, model = Draft.model_validate_json(record["draft"]), record["model"]
        else:
            draft, model = create_draft(record)
            with db() as conn:
                conn.execute("UPDATE content SET draft=?, model=? WHERE id=?",
                             (draft.model_dump_json(), model, record["id"]))
        render(record, draft)
        state, error = "review", None
    except (StudioError, FreshPhotoUnavailable) as exception:
        state, error = "failed", str(exception)
    except Exception:
        LOG.exception("Draft generation failed")
        state, error = "failed", "Generation could not finish. Check the studio logs."
    with db() as conn:
        conn.execute("UPDATE content SET state=?, error=?, updated_at=? WHERE id=?",
                     (state, error, timestamp(), record["id"]))


def run_delivery(record, platform):
    remote_id = None
    try:
        remote_id = deliver(record, platform)
        state, error = "published", None
    except YouTubeUploadLimit as exception:
        now = timestamp()
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            resume = max(company.after(24 * 3600), youtube_resume_at(conn, now) or now)
            conn.execute("""INSERT INTO settings (key,value) VALUES (?,?)
                ON CONFLICT(key) DO UPDATE SET value=max(settings.value,excluded.value)""",
                (YOUTUBE_RESUME_KEY, resume))
            conn.execute("""UPDATE delivery SET state='scheduled',due_at=max(due_at,?),error=?,updated_at=?
                WHERE platform='youtube' AND
                (state='scheduled' OR (content_id=? AND state='publishing'))""",
                (resume, str(exception), now, record["id"]))
            pace_youtube_queue(conn, resume, company.RESEARCH_INTERVAL)
        return
    except PublishUncertain as exception:
        state, error = "uncertain", str(exception)
    except StudioError as exception:
        state, error = "failed", str(exception)
    except Exception as exception:
        LOG.error("Unexpected publishing error for %s (%s)", platform, type(exception).__name__)
        state, error = "uncertain", "Check the platform for an upload before trying again."
    with db() as conn:
        now = timestamp()
        conn.execute("""UPDATE delivery SET state=?, error=?, remote_id=?, updated_at=?
                        WHERE content_id=? AND platform=?""",
                     (state, error, remote_id, now, record["id"], platform))
        if state == "published" and platform == "youtube":
            pace_youtube_queue(conn, now, company.RESEARCH_INTERVAL)


def worker(stop):
    while not stop.is_set():
        try:
            job = next_job()
            if job:
                content, delivery = job
                if delivery:
                    run_delivery(content, delivery["platform"])
                else:
                    run_generation(content)
                continue
        except Exception:
            LOG.error("Worker could not update the job queue")
        stop.wait(1)


@asynccontextmanager
async def lifespan(_app):
    initialize()
    company.initialize()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = timestamp()
        resume = youtube_resume_at(conn, now)
        if resume:
            conn.execute("""UPDATE delivery SET due_at=?,error=?
                WHERE platform='youtube' AND state='scheduled' AND due_at<?""",
                (resume, YOUTUBE_LIMIT_MESSAGE, resume))
        pace_youtube_queue(conn, resume or now, company.RESEARCH_INTERVAL)
    stop = threading.Event()
    threads = [threading.Thread(target=target, args=(stop,), daemon=True) for target in (worker, company.work)]
    for thread in threads:
        thread.start()
    yield
    stop.set()
    for thread in threads:
        thread.join(timeout=2)


app = FastAPI(title="Agentic Content Studio", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")


@app.middleware("http")
async def protect_local(request, call_next):
    if not request.url.path.startswith("/published-media/"):
        host = request.headers.get("host", "")
        name = host.rsplit(":", 1)[0] if ":" in host and not host.endswith("]") else host
        if name not in LOCAL_HOSTS:
            return JSONResponse({"detail": "Open the studio on localhost."}, 403)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if ((origin and origin not in {f"http://{host}", f"https://{host}"})
                    or request.headers.get("sec-fetch-site") == "cross-site"):
                return JSONResponse({"detail": "Requests must originate from this studio."}, 403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


def lookup(conn, content_id):
    record = conn.execute("SELECT * FROM content WHERE id=?", (content_id,)).fetchone()
    if not record:
        raise HTTPException(404, "Draft not found.")
    return record


def serialize(conn, row):
    result = dict(row)
    for field in ("draft", "sources", "qa"):
        if result[field]:
            result[field] = json.loads(result[field])
    result.pop("source_run")
    result.pop("brief")
    result["deliveries"] = [dict(value) for value in conn.execute(
        "SELECT * FROM delivery WHERE content_id=? ORDER BY platform", (row["id"],))]
    campaign = conn.execute("SELECT id, state, beat, region, review_reason, series, error FROM campaign WHERE content_id=?",
                            (row["id"],)).fetchone()
    if campaign:
        result["campaign"] = dict(campaign)
        # A failed render is retained so a replacement can reuse the draft. Show the campaign's outcome.
        if row["state"] == "failed" and not result["deliveries"]:
            if campaign["state"] == "skipped":
                result.update(state="skipped", error=campaign["error"] or row["error"])
            elif campaign["state"] in {"queued", "awaiting_agent", "ready", "running"}:
                result.update(state="retrying", error=None)
    if row["state"] in {"review", "approved", "rejected"}:
        base = f"/media/{row['id']}"
        video = VIDEO_ASSETS.get(row["format"])
        result["preview"] = f"{base}/cover.jpg" if video else f"{base}/post.jpg"
        result["asset"] = f"{base}/{video}" if video else result["preview"]
        if result["draft"]:
            draft = result["draft"]
            caption = (draft["caption"] + "\n\n" + " ".join(draft["hashtags"])).strip()
            result["publish_caption"] = credited_caption(row["id"], caption)
    return result


def enqueue(payload, source_run=None):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if source_run:
            exists = conn.execute("SELECT * FROM content WHERE source_run=?", (source_run,)).fetchone()
            if exists:
                return serialize(conn, exists)
        content_id, now = uuid4().hex, timestamp()
        conn.execute("""INSERT INTO content
                       (id, source_run, brand, topic, format, provider, brief, sources, state, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)""",
                     (content_id, source_run, payload.brand, payload.topic, payload.format,
                      payload.provider, payload.brief, json.dumps([str(url) for url in payload.sources]), now, now))
        return serialize(conn, lookup(conn, content_id))


@app.get("/")
def index():
    return FileResponse(ROOT / "web/index.html")


@app.get("/api/studio")
def status():
    with db() as conn:
        records = [serialize(conn, row) for row in conn.execute("SELECT * FROM content ORDER BY created_at DESC, rowid DESC")]
        usage = conn.execute("SELECT calls FROM cloud_usage WHERE month=?", (timestamp()[:7],)).fetchone()
        return {
            "content": records, "paused": paused(conn), "ffmpeg": bool(ffmpeg()),
            "ollama_model": setting("OLLAMA_MODEL", "qwen3:8b"), "cloud": cloud_ready(),
            "cloud_used": usage["calls"] if usage else 0, "cloud_limit": cloud_limit(),
            "publishing_enabled": enabled("ENABLE_PUBLISHING"),
            "youtube_upload_resume_at": youtube_resume_at(conn, timestamp()),
            "connections": {platform: connection_ready(platform) for platform in ("youtube", "instagram")},
            "youtube_privacy": setting("YOUTUBE_PRIVACY", "private"),
            "company": company.snapshot(conn),
            "retention": retention.snapshot(conn),
        }


@app.post("/api/company/campaigns", status_code=202)
def company_campaign(payload: company.Campaign):
    return company.create(payload)


@app.put("/api/company/controls")
def company_controls(payload: company.Controls):
    return company.set_controls(payload)


@app.post("/api/company/campaigns/{campaign_id}/retry", status_code=202)
def retry_company_campaign(campaign_id: str):
    if not company.retry(campaign_id):
        raise HTTPException(409, "Retries require a blocked campaign with a known delivery outcome or an unpublished edition skipped during photo selection.")
    return {"id": campaign_id}


@app.head("/api/company/agents/{stage}")
def company_agent_probe(stage: str):
    if stage not in company.STAGES:
        raise HTTPException(404)
    return JSONResponse({}, status_code=200)


@app.post("/api/company/agents/{stage}", status_code=202)
def company_agent_wake(stage: str, payload: company.Wake, request: HttpRequest):
    accepted = company.authenticated_wake(stage, payload, request.headers.get("authorization", ""))
    if accepted is None:
        raise HTTPException(401, "Paperclip agent authentication failed.")
    return {"accepted": accepted}


@app.post("/api/content", status_code=202)
def create(payload: Request):
    return enqueue(payload)


class PaperclipRequest(Request):
    runId: str = Field(min_length=1, max_length=150)


@app.head("/api/paperclip")
def paperclip_probe():
    return JSONResponse({}, status_code=200)


@app.post("/api/paperclip", status_code=202)
def paperclip(payload: PaperclipRequest, request: HttpRequest):
    secret = setting("PAPERCLIP_SECRET")
    supplied = request.headers.get("authorization", "")
    if len(secret) < 32 or not hmac.compare_digest(supplied.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401, "Paperclip authentication failed.")
    return enqueue(payload, payload.runId)


@app.get("/api/content/{content_id}")
def detail(content_id: str):
    with db() as conn:
        return serialize(conn, lookup(conn, content_id))


@app.put("/api/content/{content_id}", status_code=202)
def edit(content_id: str, payload: Draft):
    with db() as conn:
        if lookup(conn, content_id)["format"] == "long-form":
            raise HTTPException(409, "Use the campaign’s Retry action for long-form production.")
        change = conn.execute("""UPDATE content SET state='queued', error=NULL, draft=?, updated_at=?
                                 WHERE id=? AND state IN ('review', 'failed')""",
                              (payload.model_dump_json(), timestamp(), content_id))
        if not change.rowcount:
            raise HTTPException(409, "Only drafts in review or failed drafts can be edited.")
        return serialize(conn, lookup(conn, content_id))


@app.post("/api/content/{content_id}/retry", status_code=202)
def retry(content_id: str):
    with db() as conn:
        lookup(conn, content_id)
        change = conn.execute("""UPDATE content SET state='queued', error=NULL, updated_at=?
                                 WHERE id=? AND state='failed' AND provider<>'company'""", (timestamp(), content_id))
        if not change.rowcount:
            raise HTTPException(409, "Only failed drafts can be retried.")
        return serialize(conn, lookup(conn, content_id))


@app.post("/api/content/{content_id}/approve")
def approve(content_id: str, payload: Approval):
    with db() as conn:
        lookup(conn, content_id)
        now = timestamp()
        change = conn.execute("""UPDATE content SET state='approved', qa=?, approved_at=?, updated_at=?
                                 WHERE id=? AND state='review'""",
                              (payload.model_dump_json(), now, now, content_id))
        if not change.rowcount:
            raise HTTPException(409, "Only rendered drafts in review can be approved.")
        campaign = conn.execute("SELECT id FROM campaign WHERE content_id=?", (content_id,)).fetchone()
        if campaign:
            company.event(conn, campaign["id"], "editorial", company.APPROVAL_EVENT)
        return serialize(conn, lookup(conn, content_id))


@app.post("/api/content/{content_id}/reject")
def reject(content_id: str):
    if not company.reject(content_id):
        raise HTTPException(409, "Only company drafts waiting for approval can be declined.")
    return {"id": content_id}


@app.post("/api/content/{content_id}/schedule", status_code=202)
def schedule(content_id: str, payload: Schedule):
    due = timestamp()
    if payload.due_at:
        try:
            value = datetime.fromisoformat(payload.due_at)
            if value.tzinfo is None:
                raise ValueError
            due = value.astimezone(timezone.utc).isoformat(timespec="seconds")
        except ValueError as error:
            raise HTTPException(422, "Use an ISO date and time with a time zone.") from error
    platforms = sorted(set(payload.platforms))
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        record = lookup(conn, content_id)
        if record["state"] != "approved":
            raise HTTPException(409, "Approve this draft before scheduling it.")
        if Draft.model_validate_json(record["draft"]).upload_sound:
            raise HTTPException(409, "Add the sound in the platform's upload editor before posting.")
        now = timestamp()
        resume = youtube_resume_at(conn, now)
        for platform in platforms:
            if record["format"] not in PUBLISH_FORMATS[platform]:
                raise HTTPException(422, f"{platform.title()} does not support this studio format.")
            if not enabled("ENABLE_PUBLISHING") or not connection_ready(platform):
                raise HTTPException(409, f"Enable publishing and configure {platform.title()} first.")
            hold = resume if platform == "youtube" else None
            platform_due = max(due, hold) if hold else due
            result = conn.execute("""INSERT INTO delivery
                                     (content_id, platform, state, due_at, updated_at, error)
                                     VALUES (?, ?, 'scheduled', ?, ?, ?)
                                     ON CONFLICT(content_id, platform) DO UPDATE
                                     SET state='scheduled', due_at=excluded.due_at,
                                         updated_at=excluded.updated_at, error=excluded.error
                                     WHERE delivery.state IN ('failed', 'scheduled', 'cancelled')""",
                                  (content_id, platform, platform_due, now,
                                   YOUTUBE_LIMIT_MESSAGE if hold and due < hold else None))
            if not result.rowcount:
                raise HTTPException(409, f"Check the existing {platform.title()} delivery before rescheduling.")
        if "youtube" in platforms:
            pace_youtube_queue(conn, resume or now, company.RESEARCH_INTERVAL)
        return serialize(conn, record)


@app.delete("/api/content/{content_id}/schedule/{platform}")
def cancel(content_id: str, platform: str):
    with db() as conn:
        change = conn.execute("""UPDATE delivery SET state='cancelled', updated_at=?
                                 WHERE content_id=? AND platform=? AND state='scheduled'""",
                              (timestamp(), content_id, platform))
        if not change.rowcount:
            raise HTTPException(409, "Only scheduled deliveries can be cancelled.")
        return serialize(conn, lookup(conn, content_id))


@app.post("/api/automation/pause")
def pause(payload: Pause):
    with db() as conn:
        conn.execute("""INSERT INTO settings VALUES ('paused', ?)
                        ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                     ("1" if payload.paused else "0",))
    return payload


@app.post("/api/analytics/refresh")
def refresh_metrics():
    updated, errors = company.refresh_delivery_metrics(force=True)
    return {"updated": updated, "errors": errors, "retention_updated": retention.refresh(force=True)}


def media_file(content_id, filename):
    if not re.fullmatch(r"[a-f0-9]{32}", content_id) or filename not in FILES:
        raise HTTPException(404)
    path = MEDIA / content_id / filename
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


@app.api_route("/media/{content_id}/{filename}", methods=["GET", "HEAD"])
def preview(content_id: str, filename: str):
    return media_file(content_id, filename)


@app.api_route("/published-media/{content_id}/{filename}", methods=["GET", "HEAD"])
def published_media(content_id: str, filename: str, expires: int, signature: str):
    if (len(setting("INSTAGRAM_MEDIA_SECRET")) < 32 or expires < time.time()
            or not hmac.compare_digest(signature.encode(), media_signature(content_id, filename, expires).encode())):
        raise HTTPException(404)
    return media_file(content_id, filename)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=PORT, access_log=False)
