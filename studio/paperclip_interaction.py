"""Local Paperclip Process adapter for FanSignal's editorial agents."""

import argparse
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from . import company, paperclip
from .config import DATA, PORT, ROOT, setting
from .store import db, paused


CREATE = re.compile(r"^(?:please\s+)?(?:(?:can|could|would) you\s+)?(?:make|create|draft|produce|prepare)\b", re.I)
MEDIA_FORMAT = re.compile(r"\b(shorts?|reels?|video|(?:instagram |image )?post)\b", re.I)
HELP = 'Describe what you want to make, for example, "Create a Short about Elton John’s first US number one."'


def local_origin(value):
    parsed = urlsplit(value.rstrip("/"))
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username or parsed.password or parsed.path not in {"", "/api"} or parsed.query or parsed.fragment):
        raise ValueError("The interactive adapter needs a loopback Paperclip URL.")
    return f"http://{parsed.netloc}"


def studio_link(content_id=None):
    origin = setting("PAPERCLIP_CALLBACK_ORIGIN", f"http://127.0.0.1:{PORT}").rstrip("/")
    fragment = f"review/{content_id}" if content_id else "studio"
    return f"[Open FanSignal]({origin}/#{fragment})"


def content_brief(text):
    format_match = MEDIA_FORMAT.search(text)
    if (not CREATE.match(text) or not format_match or len(text) > 1800
            or not re.search(r"\b(?:about|covering|on)\s+\w", text[format_match.end():], re.I)
            or re.search(r"\blong[- ]form\b", text[:format_match.start()], re.I)):
        return None
    format_name = "post" if format_match.group().lower().endswith("post") else "vertical"
    return company.Campaign(prompt=text, format=format_name, review=True)


def queue_brief(brief, issue, message_id=None):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if message_id:
            existing = conn.execute("SELECT id FROM campaign WHERE paperclip_message_id=?", (message_id,)).fetchone()
        else:
            existing = conn.execute("SELECT id FROM campaign WHERE issue_id=?", (issue["id"],)).fetchone()
        if existing:
            return existing["id"]
        campaign_id = company.insert_campaign(conn, brief)
        if message_id:
            conn.execute("UPDATE campaign SET paperclip_message_id=? WHERE id=?", (message_id, campaign_id))
        else:
            conn.execute("UPDATE campaign SET issue_id=?,issue_label=? WHERE id=?",
                         (issue["id"], issue["identifier"], campaign_id))
        return campaign_id


def campaign_status(job=None):
    with db() as conn:
        if job is None:
            job = conn.execute("""SELECT * FROM campaign WHERE state NOT IN ('complete','skipped','cancelled')
                                  ORDER BY created_at DESC LIMIT 1""").fetchone()
        controls = company.current_controls(conn)
        autopilot = controls["daily"] and not paused(conn)
    if job:
        label = job["issue_label"] or "A FanSignal campaign"
        stage = paperclip.STAGES[job["stage"]][0]
        detail = job["review_reason"] or job["error"]
        state = job["state"].replace("_", " ")
        reply = f"{label} is {state} at the {stage} stage."
        return f"{reply} {detail or ''}\n\n{studio_link(job['content_id'])}".strip()
    status = "Autopilot is enabled." if autopilot else "Autopilot is paused."
    return f"No campaigns are in progress. {status} {studio_link()}"


def task_reply(issue, context, message, job):
    if job:
        return campaign_status(job)
    if issue.get("conversationAgentId"):
        if not message:
            return None
        brief = content_brief(message["body"].strip())
        if brief and context.get("interactionMode") not in {"ask", "plan"}:
            queue_brief(brief, issue, message["id"])
            return f"I queued your draft for production. It will need your approval in FanSignal. {studio_link()}"
        if re.search(r"\b(status|queue|working|campaigns?|progress|schedule)\b", message["body"], re.I):
            return campaign_status()
        return f"I can check the production queue or start a new draft. {HELP}"
    if issue.get("originKind") != "manual" or not issue.get("createdByUserId"):
        return None
    brief_text = message["body"] if message else (issue.get("description") or issue["title"])
    brief = content_brief(brief_text.strip())
    if brief:
        queue_brief(brief, issue)
        return f"I linked {issue['identifier']} to FanSignal. The draft will need your approval. {studio_link()}"
    return HELP


def run_agent(stage):
    run_id = str(UUID(os.environ["PAPERCLIP_RUN_ID"]))
    config = paperclip.configuration()
    agent_id = os.environ["PAPERCLIP_AGENT_ID"]
    if not config or config["agents"].get(stage) != agent_id:
        raise ValueError("This Paperclip agent is outside FanSignal's configured editorial roster.")
    origin = local_origin(os.environ["PAPERCLIP_API_URL"])
    headers = {"Authorization": f"Bearer {os.environ['PAPERCLIP_API_KEY']}", "X-Paperclip-Run-Id": run_id}
    with httpx.Client(base_url=origin + "/api/", headers=headers, timeout=8, trust_env=False) as client:
        run = client.get(f"heartbeat-runs/{run_id}").raise_for_status().json()
        if run["agentId"] != agent_id or run["companyId"] != config["id"]:
            raise ValueError("Paperclip run ownership changed.")
        context = run.get("contextSnapshot") or {}
        issue_ref = context.get("taskId") or context.get("issueId") or run.get("issueId")
        if not issue_ref:
            return
        issue_id = str(UUID(issue_ref))
        with db() as conn:
            job = conn.execute("SELECT * FROM campaign WHERE issue_id=?", (issue_id,)).fetchone()
        comment_id = context.get("wakeCommentId") or context.get("commentId")
        if job and job["stage"] == stage and job["state"] == "awaiting_agent":
            company.authenticated_wake(stage, company.Wake(
                runId=run_id, agentId=agent_id, context={"issueId": issue_id}), f"Bearer {config['secret']}")
        if job and job["stage"] == stage and context.get("wakeReason") == "issue_monitor_due":
            if job["state"] == "waiting_approval" and context.get("serviceName") == paperclip.APPROVAL_MONITOR:
                paperclip.finish(issue_id, "in_review")
            if job["state"] in {"awaiting_agent", "ready", "running", "waiting_delivery"} and (
                context.get("serviceName") == paperclip.CAMPAIGN_MONITOR
            ):
                paperclip.finish(issue_id, "in_progress")
        if job and not comment_id:
            return
        issue = client.get(f"issues/{issue_id}").raise_for_status().json()
        if issue["companyId"] != config["id"]:
            raise ValueError("Paperclip task belongs to a different company.")
        message = None
        if comment_id:
            comments = client.get(f"issues/{issue_id}/comments").raise_for_status().json()
            message = next((item for item in comments if item["id"] == comment_id and item.get("authorUserId")), None)
            if not message:
                return
            if any(item.get("createdByRunId") == run_id and item.get("authorAgentId") == agent_id for item in comments):
                return
        if issue.get("conversationAgentId") and issue["conversationAgentId"] != agent_id:
            return
        reply = task_reply(issue, context, message, job)
        if reply:
            client.post(f"issues/{issue_id}/comments", json={
                "body": reply, "clientRequestId": comment_id or run_id,
            }).raise_for_status()


def configure(stages):
    config = paperclip.configuration()
    if not config:
        raise ValueError("Provision the FanSignal agents first.")
    local_origin(paperclip.base_url())
    settings = {
        "STUDIO_DATA": str(DATA),
        "PYTHONPATH": os.pathsep.join(filter(None, (str(ROOT), setting("PYTHONPATH")))),
        "STUDIO_PORT": str(PORT),
        "PAPERCLIP_CALLBACK_ORIGIN": setting("PAPERCLIP_CALLBACK_ORIGIN", f"http://127.0.0.1:{PORT}"),
    }
    for stage in stages:
        agent_id = config["agents"][stage]
        paperclip.request("PATCH", f"/agents/{agent_id}", json={"adapterType": "process", "adapterConfig": {
            "command": str(Path(sys.executable).resolve()),
            "args": ["-X", "utf8", "-B", "-m", "studio.paperclip_interaction", stage],
            "cwd": str(ROOT), "timeoutSec": 30, "env": settings,
        }})
        print(f"Configured {paperclip.STAGES[stage][0]}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["configure", *company.STAGES])
    parser.add_argument("stages", nargs="*")
    args = parser.parse_args()
    if args.operation == "configure":
        if set(args.stages) - set(company.STAGES):
            parser.error("Unknown FanSignal stage.")
        configure(args.stages or company.STAGES)
    elif args.stages:
        parser.error("An agent run accepts one stage.")
    else:
        run_agent(args.operation)
