import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import company, creation, main, pop_history, store
from studio.research import evidence_library


APPROVAL = {"facts": True, "original": True, "rights": True}


class CompanyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.enterContext(patch.object(store, "DATA", root))
        for module in (store, main, creation, company):
            self.enterContext(patch.object(module, "MEDIA", root / "media"))
        self.enterContext(patch.dict(os.environ, {"COMPANY_DAILY": "0", "ENABLE_PUBLISHING": "0"}))
        self.config = {"id": "test-company", "url": "http://localhost:3100", "secret": "w" * 40,
                       "agents": {stage: f"agent-{stage}" for stage in company.STAGES}}
        self.enterContext(patch.object(company.paperclip, "configuration", return_value=self.config))
        self.enterContext(patch.object(company.paperclip, "prepare_issue",
                                       side_effect=lambda _config, job: ("issue-" + job["id"], "FAN-1")))
        self.enterContext(patch.object(company.paperclip, "finish"))
        self.enterContext(patch.object(company, "work"))
        self.enterContext(patch.object(company, "gather", return_value=(evidence_library(), [], [])))
        self.enterContext(patch.object(company, "ai_json", return_value=None))
        self.assignment = self.enterContext(patch.object(company.paperclip, "assign", side_effect=self.wake))
        self.client = self.enterContext(TestClient(main.app))

    def wake(self, config, job):
        stage = job["stage"]
        payload = {"agentId": config["agents"][stage], "runId": f"{job['id']}-{stage}-{job['attempts']}",
                   "context": {"taskId": job["issue_id"]}}
        self.assertEqual(self.client.post(f"/api/company/agents/{stage}", json=payload).status_code, 401)
        auth = {"Authorization": "Bearer " + config["secret"]}
        result = self.client.post(f"/api/company/agents/{stage}", json=payload, headers=auth)
        self.assertEqual(result.json(), {"accepted": True})
        self.assertEqual(self.client.post(f"/api/company/agents/{stage}", json=payload,
                                         headers=auth).json(), {"accepted": False})

    def advance(self, identity, state):
        for _ in range(20):
            company.tick(self.config)
            status = self.client.get("/api/studio").json()
            row = next(row for row in status["company"]["campaigns"] if row["id"] == identity)
            if row["state"] == state:
                return row
        self.fail(f"Campaign did not reach {state}: {row}")

    def test_paperclip_pipeline_autopilot_and_france(self):
        with store.db() as conn:
            identity = company.insert_campaign(
                conn, company.Campaign(format="post", region="FR", beat="k-pop"),
                "2026-01-01T00:00:00+00:00")
        job = self.advance(identity, "waiting_connection")
        self.assertEqual(job["issue_label"], "FAN-1")
        draft = self.client.get(f"/api/content/{job['content_id']}").json()
        self.assertEqual(draft["state"], "approved")
        self.assertIn("Page de fans non officielle", draft["draft"]["caption"])
        self.assertEqual(self.client.get(draft["asset"]).status_code, 200)
        roles = [call.args[1]["stage"] for call in self.assignment.call_args_list]
        self.assertEqual(roles, list(company.STAGES)[:6])

    def test_manual_review_resumes_distribution(self):
        response = self.client.post("/api/company/campaigns", json={
            "format": "post", "prompt": "Make a Reel about Michael Jackson Thriller", "review": False,
        })
        identity = response.json()["id"]
        job = self.advance(identity, "waiting_approval")
        path = f"/api/content/{job['content_id']}"
        draft = self.client.get(path).json()
        self.assertEqual(draft["deliveries"], [])
        self.assertEqual(self.assignment.call_args_list[-1].args[1]["stage"], "editorial")
        self.assertEqual(self.client.post(path + "/approve", json=APPROVAL).json()["state"], "approved")
        with patch.dict(os.environ, {"ENABLE_PUBLISHING": "1"}), \
                patch.object(company, "connection_ready", return_value=True), \
                patch.object(main, "deliver", return_value="remote-test"):
            scheduled = self.advance(identity, "waiting_delivery")
            self.assertEqual(scheduled["stage"], "publishing")
            deliveries = self.client.get(path).json()["deliveries"]
            self.assertEqual([row["platform"] for row in deliveries], ["instagram"])

    def test_dashboard_pop_history_is_tagged_and_still_requires_approval(self):
        def render(record, _draft):
            folder = company.MEDIA / record["id"]
            folder.mkdir(exist_ok=True)
            (folder / "short.mp4").write_bytes(bytes(2048))
            self.assertEqual(record["series"], "pop-history")
            return True

        with patch.object(company, "photos_for", return_value=[object()]), \
                patch.object(company, "render", side_effect=render):
            identity = self.client.post("/api/company/campaigns", json={"series": "pop-history", "region": "FR"}).json()["id"]
            job = self.advance(identity, "waiting_approval")
        self.assertEqual(job["series"], "pop-history")
        draft = self.client.get(f"/api/content/{job['content_id']}").json()
        self.assertEqual(draft["state"], "review")
        self.assertEqual(draft["campaign"]["series"], "pop-history")
        self.assertIn(pop_history.FRENCH_NAME, draft["draft"]["caption"])
        self.assertEqual(draft["deliveries"], [])
        self.assertTrue(draft["sources"])

    def test_series_in_scheduled_rotation_keeps_explicit_beat_and_rejects_invalid_requests(self):
        self.assertEqual(self.client.post("/api/company/campaigns", json={
            "series": "pop-history", "format": "post",
        }).status_code, 422)
        with store.db() as conn:
            identity = company.insert_campaign(conn, company.Campaign(beat="k-pop"), "2026-01-01T00:00:00+00:00")
            job = dict(conn.execute("SELECT * FROM campaign WHERE id=?", (identity,)).fetchone())
        facts = {"candidates": evidence_library()}
        with patch.object(company, "photos_for", return_value=[object()]):
            company.strategy(job, facts)
        self.assertEqual(facts["episode_id"], "pop-history-bts-hot100")
        with store.db() as conn:
            saved = conn.execute("SELECT series, forced_review FROM campaign WHERE id=?", (identity,)).fetchone()
        self.assertEqual(tuple(saved), ("pop-history", 0))

    def test_automatic_youtube_queue_preserves_order_and_spacing_during_cooldown(self):
        resume = "2035-01-01T00:00:00+00:00"
        approved = '{"title":"A test edition","caption":"A fact","scenes":["A fact"],"hashtags":[]}'
        identities = []
        with store.db() as conn:
            conn.execute("INSERT INTO settings VALUES (?,?)", (main.YOUTUBE_RESUME_KEY, resume))
            conn.execute("INSERT INTO settings VALUES ('paused','1')")
        with patch.dict(os.environ, {"ENABLE_PUBLISHING": "1"}), \
                patch.object(company, "connection_ready", side_effect=lambda platform: platform == "youtube"):
            for hour in (0, 2, 4, 6):
                slot = f"2034-12-31T{hour:02}:00:00+00:00"
                with store.db() as conn:
                    identity = company.insert_campaign(conn, company.Campaign(), slot)
                    now = store.timestamp()
                    conn.execute("""INSERT INTO content
                        (id,brand,topic,format,provider,brief,sources,state,created_at,updated_at,draft)
                        VALUES (?,'FanSignal','Test','vertical','company','Test','[]','approved',?,?,?)""",
                        (identity, now, now, approved))
                    conn.execute("UPDATE campaign SET content_id=? WHERE id=?", (identity, identity))
                company.publishing({"id": identity, "content_id": identity, "daily_key": slot, "format": "vertical"}, {})
                if hour == 0:
                    held = identity
                    with store.db() as conn:
                        conn.execute("UPDATE content SET state='review' WHERE id=?", (held,))
                else:
                    identities.append(identity)
        with store.db() as conn:
            rows = conn.execute("SELECT content_id,due_at FROM delivery WHERE content_id<>? ORDER BY due_at",
                                (held,)).fetchall()
            record = conn.execute("SELECT * FROM content WHERE id=?", (identities[0],)).fetchone()
        self.assertEqual([tuple(row) for row in rows], list(zip(identities, [
            resume, "2035-01-01T02:00:00+00:00", "2035-01-01T04:00:00+00:00",
        ])))
        with patch.object(main, "deliver", return_value="video-id"), \
                patch.object(main, "timestamp", return_value="2035-01-01T00:05:00+00:00"):
            main.run_delivery(record, "youtube")
        with store.db() as conn:
            remaining = conn.execute("SELECT due_at FROM delivery WHERE state='scheduled' AND content_id<>? ORDER BY due_at",
                                     (held,)).fetchall()
            self.assertEqual(conn.execute("SELECT due_at FROM delivery WHERE content_id=?", (held,)).fetchone()[0], resume)
        self.assertEqual([row[0] for row in remaining], ["2035-01-01T02:05:00+00:00", "2035-01-01T04:05:00+00:00"])

    def test_scheduled_editions_are_idempotent_per_two_hour_slot(self):
        controls = self.client.put("/api/company/controls", json={"daily": True, "mode": "autopilot"})
        self.assertTrue(controls.json()["daily"])
        with store.db() as conn:
            conn.execute("INSERT INTO settings VALUES (?,?)",
                         (main.YOUTUBE_RESUME_KEY, "2035-01-01T02:00:00+00:00"))
        for when in ("2026-01-01T00:15:00+00:00", "2026-01-01T01:59:59+00:00",
                     "2026-01-01T02:00:00+00:00"):
            with patch.object(company, "timestamp", return_value=when):
                company.tick(self.config)
        with patch.object(company, "timestamp", return_value="2026-01-01T02:00:00+00:00"):
            state = self.client.get("/api/studio").json()
        self.assertEqual(state["company"]["next_research_at"], "2026-01-01T04:00:00+00:00")
        slots = {row["daily_key"] for row in state["company"]["campaigns"]}
        self.assertEqual(slots, {"2026-01-01T00:00:00+00:00", "2026-01-01T02:00:00+00:00"})


if __name__ == "__main__":
    unittest.main()
