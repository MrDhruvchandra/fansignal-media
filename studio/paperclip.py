import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .config import DATA, PORT, setting


STAGES = {
    "research": ("Audience Researcher", "researcher", "Gather regional demand and source references."),
    "strategy": ("Programming Strategist", "pm", "Assign a market, topic, and original editorial angle."),
    "product_manager": ("Product Manager", "pm", "Use channel performance to choose verified fallback topics and guide creative tests. Track growth signals. Report revenue and cost only when measured."),
    "writer": ("Script Agent", "researcher", "Write reels and Shorts around documented source material."),
    "production": ("Executive Producer", "ceo", "Render branded video, narration, and image posts."),
    "editorial": ("Standards Editor", "qa", "Check sources and rights, and route exceptions to the dashboard."),
    "publishing": ("Distribution Agent", "general", "Schedule approved output to YouTube and Instagram."),
    "analytics": ("Audience Analyst", "researcher", "Refresh views and use performance in future programming."),
}


APPROVAL_MONITOR = "FanSignal approval"
CAMPAIGN_MONITOR = "FanSignal campaign"


class PaperclipError(Exception):
    pass


def base_url():
    return setting("PAPERCLIP_URL", "http://127.0.0.1:3100").rstrip("/")


def configuration():
    path = DATA / "paperclip-company.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if len(value.get("secret", "")) >= 32 and STAGES.keys() - {"product_manager"} <= value["agents"].keys():
            return value
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def request(method, path, **kwargs):
    token = setting("PAPERCLIP_BOARD_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        response = httpx.request(method, base_url() + "/api" + path, headers=headers, timeout=8, **kwargs)
        response.raise_for_status()
        return response.json() if response.content else None
    except httpx.HTTPStatusError as error:
        raise PaperclipError(f"Paperclip {method} {path} returned HTTP {error.response.status_code}.") from error
    except (httpx.RequestError, ValueError) as error:
        raise PaperclipError("Paperclip is unavailable. Check the local Paperclip server.") from error


def configure_visual_default(agent_id):
    path = f"/agents/{agent_id}/instructions-bundle"
    entry = request("GET", path).get("entryFile") or "AGENTS.md"
    try:
        current = request("GET", path + "/file", params={"path": entry})
    except PaperclipError as error:
        cause = error.__cause__
        if not isinstance(cause, httpx.HTTPStatusError) or cause.response.status_code != 404:
            raise
        current = {}
    original = current.get("content", "")
    begin = "<!-- fansignal-cinematic-default -->"
    end = "<!-- /fansignal-cinematic-default -->"
    profile = Path(__file__).with_name("visual-production.md").read_text(encoding="utf-8").strip()
    block = f"{begin}\n{profile}\n{end}"
    prefix, marker, suffix = original.partition(begin)
    if marker and end in suffix:
        merged = prefix + block + suffix.partition(end)[2]
    else:
        merged = (original.rstrip() + "\n\n" if original else "") + block + "\n"
    if merged != original:
        revision = (current.get("revision") or {}).get("id")
        request("PUT", path + "/file", json={"path": entry, "content": merged, "baseRevisionId": revision})


def provision():
    name = setting("COMPANY_NAME", "FanSignal Media")
    callback = setting("PAPERCLIP_CALLBACK_ORIGIN", f"http://127.0.0.1:{PORT}").rstrip("/")
    base = urlparse(base_url())
    if base.hostname not in {"127.0.0.1", "localhost", "::1"} and not setting("PAPERCLIP_BOARD_TOKEN"):
        raise PaperclipError("Configure an authenticated session for a remote Paperclip server.")
    path = DATA / "paperclip-company.json"
    DATA.mkdir(parents=True, exist_ok=True)
    previous = configuration() or {}
    secret = previous.get("secret") or secrets.token_urlsafe(36)
    companies = request("GET", "/companies")
    company = next((row for row in companies if row["name"] == name), None)
    if company is None:
        company = request("POST", "/companies", json={
            "name": name,
            "description": "Research and publish original pop-culture fan content in the US, UK, Australia, France, and Canada.",
        })
    company_id = company["id"]
    if company.get("requireBoardApprovalForNewAgents"):
        request("PATCH", f"/companies/{company_id}", json={"requireBoardApprovalForNewAgents": False})
    agents_path = f"/companies/{company_id}/agents"
    existing = {agent["name"]: agent for agent in request("GET", agents_path)}
    roster = {}
    order = ("production", *(stage for stage in STAGES if stage != "production"))
    for stage in order:
        agent_name, role, description = STAGES[stage]
        props = {
            "name": agent_name, "role": role, "title": agent_name, "capabilities": description,
            "adapterType": "http", "adapterConfig": {
                "url": f"{callback}/api/company/agents/{stage}",
                "method": "POST", "timeoutMs": 10000,
                "headers": {"Authorization": f"Bearer {secret}"},
            },
            "runtimeConfig": {"heartbeat": {"enabled": True, "wakeOnAssignment": True,
                                            "wakeOnDemand": True, "intervalSec": 0}},
        }
        if stage != "production":
            props["reportsTo"] = roster["production"]
        if agent_name in existing:
            agent = request("PATCH", "/agents/" + existing[agent_name]["id"], json=props)
        else:
            agent = request("POST", agents_path, json=props)
        roster[stage] = agent["id"]
    configure_visual_default(roster["production"])
    result = {"id": company_id, "name": name, "agents": roster, "secret": secret, "url": base_url()}
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(result, indent=2), encoding="utf-8")
    pending.replace(path)
    return result


def provision_product_manager():
    config = configuration()
    if not config:
        raise PaperclipError("Provision the FanSignal company first.")
    name, role, description = STAGES["product_manager"]
    path = f"/companies/{config['id']}/agents"
    previous = next((row for row in request("GET", path) if row["name"] == name), None)
    callback = setting("PAPERCLIP_CALLBACK_ORIGIN", f"http://127.0.0.1:{PORT}").rstrip("/")
    props = {
        "name": name, "title": name, "role": role, "capabilities": description,
        "reportsTo": config["agents"]["production"],
        "adapterType": "http", "adapterConfig": {
            "url": f"{callback}/api/company/agents/product_manager", "method": "POST", "timeoutMs": 10000,
            "headers": {"Authorization": f"Bearer {config['secret']}"},
        },
        "runtimeConfig": {"heartbeat": {"enabled": True, "intervalSec": 0,
                                        "wakeOnAssignment": True, "wakeOnDemand": True}},
    }
    agent = request("PATCH", "/agents/" + previous["id"], json=props) if previous else request("POST", path, json=props)
    config["agents"]["product_manager"] = agent["id"]
    pending = DATA / "paperclip-company.pending"
    pending.write_text(json.dumps(config, indent=2), encoding="utf-8")
    pending.replace(DATA / "paperclip-company.json")
    return agent


def prepare_issue(config, job):
    path = f"/companies/{config['id']}/issues"
    marker = f"FanSignal {job['id']}"
    # Recover an issue created before a network timeout without creating a duplicate.
    existing = request("GET", path, params={"q": marker})
    issue = next((item for item in existing if item.get("title", "").startswith(marker)), None)
    if not issue:
        issue = request("POST", path, json={
            "title": marker + " · " + ("Scheduled edition" if job["daily_key"] else "Dashboard request"),
            "description": "Studio campaign " + job["id"] + ". Editorial review and publishing are tracked in the studio.",
            "status": "backlog", "priority": "medium",
        })
    return issue["id"], issue.get("identifier") or issue["id"]


def assignment_key(job):
    key = f"fansignal-{job['id']}-{job['stage']}-{job['attempts']}"
    generation = job.get("dispatch_generation", 0)
    if generation:
        key += f"-retry-{generation}"
    round_number = len(json.loads(job["payload"]).get("photo_failures", []))
    return f"{key}-photo-{round_number}" if round_number else key


def monitor_update(issue, service):
    policy = issue.get("executionPolicy") or {}
    monitor = policy.get("monitor") or {}
    if issue.get("assigneeUserId") or (monitor and monitor.get("serviceName") not in {
        APPROVAL_MONITOR, CAMPAIGN_MONITOR,
    }):
        return {}
    check_at = datetime.now(timezone.utc) + timedelta(hours=1)
    note = ("Check the draft's approval state in the FanSignal dashboard."
            if service == APPROVAL_MONITOR else "Check the FanSignal campaign's current stage.")
    return {"executionPolicy": {**policy, "monitor": {
        "kind": "external_service", "serviceName": service,
        "nextCheckAt": check_at.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "notes": note,
    }}}


def assign(config, job):
    agent = config["agents"][job["stage"]]
    path = f"/issues/{job['issue_id']}"
    issue = request("GET", path)
    if issue.get("assigneeAgentId") != agent and (issue.get("executionRunId") or issue.get("checkoutRunId")):
        return False
    update = {"status": "in_progress", "assigneeAgentId": agent, **monitor_update(issue, CAMPAIGN_MONITOR)}
    request("PATCH", path, json=update)
    wake = request("POST", f"/agents/{agent}/wakeup", json={
        "source": "on_demand", "triggerDetail": "system",
        "payload": {"issueId": job["issue_id"]}, "reason": "FanSignal editorial assignment",
        "idempotencyKey": assignment_key(job),
    })
    if wake and wake.get("status") == "skipped" and wake.get("reason") == "execution_reconciliation_required":
        raise PaperclipError("Paperclip requires reconciliation of the previous agent run before it can start this stage.")
    return True


def finish(issue_id, status, note=None):
    if not issue_id:
        return
    path = f"/issues/{issue_id}"
    update = {"status": status}
    if note:
        update["comment"] = note
    if status in {"in_progress", "in_review"}:
        issue = request("GET", path)
        if issue.get("assigneeAgentId"):
            service = APPROVAL_MONITOR if status == "in_review" else CAMPAIGN_MONITOR
            update.update(monitor_update(issue, service))
    request("PATCH", path, json=update)


if __name__ == "__main__":
    print("Paperclip company ready: " + provision()["name"])
