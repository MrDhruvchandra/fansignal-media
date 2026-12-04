import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from studio import company, creation, main, paperclip_interaction, pop_history, store
from studio.research import evidence_library


APPROVAL = {"facts": True, "original": True, "rights": True}


class PaperclipHandoffTests(unittest.TestCase):
    job = {"id": "job", "stage": "strategy", "issue_id": "task", "attempts": 0, "payload": "{}"}
    config = {"agents": {"strategy": "strategist"}}

    def test_assignment_records_the_studio_follow_up_before_waking_the_agent(self):
        with patch.object(company.paperclip, "request", side_effect=[
            {"assigneeAgentId": "researcher", "executionRunId": None}, {}, {"status": "queued"},
        ]) as request:
            self.assertTrue(company.paperclip.assign(self.config, self.job))
        change, wake = request.call_args_list[1:]
        update = change.kwargs["json"]
        self.assertEqual(update["status"], "in_progress")
        self.assertEqual(update["assigneeAgentId"], "strategist")
        self.assertEqual(update["executionPolicy"]["monitor"]["serviceName"], company.paperclip.CAMPAIGN_MONITOR)
        self.assertEqual(wake.kwargs["json"]["payload"]["issueId"], "task")

    def test_assignment_waits_for_the_previous_agent_to_finish(self):
        with patch.object(company.paperclip, "request", return_value={
            "assigneeAgentId": "researcher", "executionRunId": "research-run",
        }) as request:
            self.assertFalse(company.paperclip.assign(self.config, self.job))
        request.assert_called_once_with("GET", "/issues/task")


class PaperclipReviewTests(unittest.TestCase):
    def test_studio_approval_registers_an_external_review_check(self):
        policy = {"mode": "normal", "stages": [], "commentRequired": False}
        with patch.object(company.paperclip, "request", return_value={
            "assigneeAgentId": "editor", "executionPolicy": policy,
        }) as request:
            company.paperclip.finish("test-issue", "in_review", "Review this draft in FanSignal.")
        update = request.call_args.kwargs["json"]
        self.assertEqual(update["status"], "in_review")
        self.assertEqual(update["executionPolicy"]["monitor"]["serviceName"], company.paperclip.APPROVAL_MONITOR)
        self.assertFalse(update["executionPolicy"]["commentRequired"])
        self.assertNotIn("monitor", policy)

    def test_existing_review_check_is_preserved(self):
        with patch.object(company.paperclip, "request", return_value={
            "assigneeAgentId": "editor", "executionPolicy": {"monitor": {"serviceName": "Other service"}},
        }) as request:
            company.paperclip.finish("test-issue", "in_review")
        self.assertEqual(request.call_args.kwargs["json"], {"status": "in_review"})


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
        payload = {"agentId": config["agents"][stage], "runId": company.paperclip.assignment_key(job),
                   "context": {"taskId": job["issue_id"]}}
        self.assertEqual(self.client.post(f"/api/company/agents/{stage}", json=payload).status_code, 401)
        auth = {"Authorization": "Bearer " + config["secret"]}
        result = self.client.post(f"/api/company/agents/{stage}", json=payload, headers=auth)
        self.assertEqual(result.json(), {"accepted": True})
        self.assertEqual(self.client.post(f"/api/company/agents/{stage}", json=payload,
                                         headers=auth).json(), {"accepted": False})

    def advance(self, identity, state, ticks=20):
        for _ in range(ticks):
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
        recent = {"id": "bts-official", "beat": "k-pop", "subject": "BTS",
                  "kind": "Official update", "date": store.timestamp()[:10],
                  "url": "https://example.org/release", "en": "BTS announced a release.",
                  "fr": "BTS a annoncé une sortie."}
        with patch.object(company, "gather", return_value=([*evidence_library(), recent], [], [])):
            job = self.advance(identity, "waiting_connection")
        self.assertEqual(job["issue_label"], "FAN-1")
        draft = self.client.get(f"/api/content/{job['content_id']}").json()
        self.assertEqual(draft["state"], "approved")
        self.assertIn("Page de fans non officielle", draft["draft"]["caption"])
        self.assertEqual(self.client.get(draft["asset"]).status_code, 200)
        roles = [call.args[1]["stage"] for call in self.assignment.call_args_list]
        self.assertEqual(roles, list(company.STAGES)[:-1])

    def test_custom_fact_roundup_recovers_without_model_and_requires_approval(self):
        with store.db() as conn:
            identity = company.insert_campaign(conn, company.Campaign(prompt="create top 3 fact anout mj"))
            job = conn.execute("SELECT * FROM campaign WHERE id=?", (identity,)).fetchone()
        data = {"source": None, "market": "US", "language": "en"}
        self.assertIn("3 verified facts", company.writer(job, data))
        self.assertEqual(data["source"]["subject"], "Michael Jackson")
        self.assertEqual(len(set(data["draft"]["scenes"])), 3)
        self.assertTrue(data["source_urls"])
        self.assertTrue(data["flags"])

    def test_campaign_retry_uses_a_new_assignment_key_for_the_same_stage(self):
        with store.db() as conn:
            identity = company.insert_campaign(conn, company.Campaign())
            conn.execute("UPDATE campaign SET stage='strategy',state='blocked',attempts=5 WHERE id=?", (identity,))
            prior = dict(conn.execute("SELECT * FROM campaign WHERE id=?", (identity,)).fetchone())
        self.assertTrue(company.retry(identity))
        with store.db() as conn:
            retried = dict(conn.execute("SELECT * FROM campaign WHERE id=?", (identity,)).fetchone())
        self.assertEqual(retried["stage"], prior["stage"])
        self.assertEqual(retried["attempts"], 0)
        self.assertNotEqual(company.paperclip.assignment_key(retried),
                            company.paperclip.assignment_key({**prior, "attempts": 0}))

    def test_paperclip_board_task_links_one_review_only_campaign(self):
        issue = {"id": "board-task", "identifier": "FAN-72", "originKind": "manual",
                 "createdByUserId": "board-user", "description": "Create a Short about Elton John."}
        for _ in range(2):
            reply = paperclip_interaction.task_reply(issue, {}, None, None)
            self.assertIn("need your approval", reply)
        with store.db() as conn:
            campaigns = conn.execute("SELECT * FROM campaign").fetchall()
        self.assertEqual(len(campaigns), 1)
        self.assertEqual(campaigns[0]["issue_id"], issue["id"])
        self.assertEqual(campaigns[0]["forced_review"], 1)
        self.assertIsNone(campaigns[0]["daily_key"])
        self.assertIn("Audience Researcher", paperclip_interaction.campaign_status(campaigns[0]))

    def test_paperclip_interactive_adapter_configures_a_single_agent(self):
        with patch.object(company.paperclip, "request") as request:
            paperclip_interaction.configure(["production"])
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.args, ("PATCH", "/agents/agent-production"))
        adapter = request.call_args.kwargs["json"]
        self.assertEqual(adapter["adapterType"], "process")
        self.assertEqual(adapter["adapterConfig"]["args"][-2:], ["studio.paperclip_interaction", "production"])

    def test_paperclip_chat_answers_status_and_deduplicates_a_draft_request(self):
        chat = {"id": "chat", "conversationAgentId": "agent-production"}
        message = {"id": "msg-1", "body": "What are you working on?"}
        reply = paperclip_interaction.task_reply(chat, {}, message, None)
        self.assertIn("No campaigns are in progress", reply)
        message["body"] = "Create a Reel about Elton John."
        self.assertNotIn("queued", paperclip_interaction.task_reply(chat, {"interactionMode": "ask"}, message, None))
        for _ in range(2):
            self.assertIn("queued", paperclip_interaction.task_reply(chat, {}, message, None))
        with store.db() as conn:
            rows = conn.execute("SELECT issue_id, forced_review, paperclip_message_id FROM campaign").fetchall()
        self.assertEqual([tuple(row) for row in rows], [(None, 1, "msg-1")])

    def test_paperclip_chat_requires_a_clear_content_brief(self):
        for text in ("Hi", "Don't make a Short about BTS.", "Create a long-form video about BTS.",
                     "Create a video", "Should we make a Short about BTS?"):
            with self.subTest(text=text):
                self.assertIsNone(paperclip_interaction.content_brief(text))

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

    def test_archive_reuses_a_reference_page_for_a_different_fact(self):
        shared_url = "https://example.org/artist-history"
        fact = {"id": "first", "subject": "BLACKPINK", "kind": "History", "url": shared_url,
                "en": "Their debut was in 2016.", "fr": "Le groupe a débuté en 2016."}
        different = {**fact, "id": "second", "en": "They received honorary MBEs in 2023.",
                     "fr": "Le groupe a reçu des titres de MBE honoraires en 2023."}
        news = {**different, "id": "video", "kind": "Official update"}
        draft = {"scenes": [fact["en"]]}
        now = store.timestamp()
        with store.db() as conn:
            conn.execute("""INSERT INTO content (id,brand,topic,format,provider,brief,sources,state,created_at,updated_at,draft)
                VALUES ('previous','Studio','Previous','vertical','company','Previous',?,'approved',?,?,?)""",
                (json.dumps([shared_url]), now, now, json.dumps(draft)))
            found, _ = company.scheduled_story_candidates(conn, {"id": "new", "format": "vertical"},
                                                            [fact, different, news], [])
        self.assertEqual(found, [different])

    def test_recent_photo_failure_is_shared_and_expires(self):
        candidates = [{"id": subject, "subject": subject, "kind": "Official update", "url": f"https://example.org/{index}"}
                      for index, subject in enumerate(("Robert Downey Jr", "BLACKPINK"))]
        with store.db() as conn:
            previous = company.insert_campaign(conn, company.Campaign(), "2026-11-27T09:30:00+00:00")
            next_job = {"id": "new", "format": "vertical"}
            entry = {"subject": "Robert Downey Jr"}
            conn.execute("UPDATE campaign SET state='skipped',payload=? WHERE id=?",
                         (json.dumps({"photo_failures": [entry]}), previous))
            selected, blocked = company.scheduled_story_candidates(conn, next_job, candidates, [])
            self.assertEqual(selected, candidates[1:])
            self.assertEqual(blocked, {"Robert Downey Jr"})
            entry["at"] = company.after(-company.PHOTO_SUBJECT_COOLDOWN.total_seconds() - 60)
            conn.execute("UPDATE campaign SET payload=? WHERE id=?",
                         (json.dumps({"photo_failures": [entry]}), previous))
            selected, blocked = company.scheduled_story_candidates(conn, next_job, candidates, [])
            self.assertEqual(selected, candidates)
            self.assertEqual(blocked, set())

    def test_scheduled_short_replaces_story_when_fresh_photos_are_unavailable(self):
        with store.db() as conn:
            identity = company.insert_campaign(conn, company.Campaign(region="FR", beat="celebrity"),
                                               "2026-11-27T09:30:00+00:00")
        recent = {
            "id": "elton-news", "beat": "celebrity", "subject": "Elton John",
            "kind": "Official update", "date": store.timestamp()[:10],
            "url": "https://example.org/elton", "en": "Elton John released a concert recording.",
            "fr": "Elton John a publié un enregistrement de concert.",
        }
        archive = next(item for item in evidence_library() if item["id"] == "mj-bad-five-number-ones")
        rendered = []

        def render(record, _draft):
            rendered.append(record["subject"])
            self.assertTrue(record["require_fresh"])
            self.assertEqual(record["voice_language"], "fr")
            if record["subject"] == "Elton John":
                raise company.FreshPhotoUnavailable("No unused, credited photo was available for this story.")
            folder = company.MEDIA / record["id"]
            folder.mkdir(exist_ok=True)
            (folder / "short.mp4").write_bytes(bytes(2048))
            return True

        evidence = [recent, {**recent, "id": "elton-second-story", "url": "https://example.org/elton-2"}, archive]
        with patch.object(company, "gather", return_value=(evidence, [], [])), \
                patch.object(company, "render", side_effect=render), \
                patch.object(company, "media_credits", return_value=["Photo: New licensed photo"]):
            job = self.advance(identity, "waiting_connection", ticks=35)

        self.assertEqual(rendered, ["Elton John", "Michael Jackson"])
        self.assertEqual(job["content_id"], identity)
        self.assertEqual(job["region"], "FR")
        draft = self.client.get(f"/api/content/{identity}").json()
        self.assertEqual(draft["sources"], [archive["url"], *archive.get("story_sources", [])])
        self.assertEqual(draft["state"], "approved")
        self.assertIsNone(draft["error"])
        with store.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM content").fetchone()[0], 1)

    def test_scheduled_short_stops_after_bounded_photo_replacements(self):
        with store.db() as conn:
            identity = company.insert_campaign(conn, company.Campaign(beat="celebrity"),
                                               "2026-11-27T09:30:00+00:00")
        evidence = [{"id": f"story-{index}", "beat": "celebrity", "subject": subject,
                     "kind": "History", "url": f"https://example.org/{index}",
                     "en": "Verified archive fact.", "fr": "Fait d’archives vérifié."}
                    for index, subject in enumerate(("Elton John", "Michael Jackson", "Taylor Swift", "BTS"))]
        with patch.object(company, "gather", return_value=(evidence, [], [])), \
                patch.object(company, "render", side_effect=company.FreshPhotoUnavailable("No photo.")) as render:
            job = self.advance(identity, "skipped", ticks=45)
        self.assertEqual(render.call_count, 3)
        self.assertIn("after trying alternate stories", job["error"])
        draft = self.client.get(f"/api/content/{identity}").json()
        self.assertEqual(draft["state"], "skipped")
        self.assertEqual(draft["error"], job["error"])
        self.assertEqual(draft["deliveries"], [])
        library = self.client.get("/api/studio").json()["content"]
        self.assertEqual(next(item for item in library if item["id"] == identity)["state"], "skipped")

        self.assertTrue(company.retry(identity))
        with store.db() as conn:
            row = conn.execute("SELECT stage,payload FROM campaign WHERE id=?", (identity,)).fetchone()
        self.assertEqual(row["stage"], "research")
        self.assertEqual(len(json.loads(row["payload"])["photo_failures"]), 3)
        retrying = self.client.get(f"/api/content/{identity}").json()
        self.assertEqual(retrying["state"], "retrying")
        self.assertIsNone(retrying["error"])

    def test_long_form_fallback_reuses_the_scheduled_slot_after_a_photo_failure(self):
        company.set_controls(company.Controls(daily=False, long_form_fallback=True))
        with store.db() as conn:
            identity = company.insert_campaign(conn, company.Campaign(region="FR", beat="celebrity"),
                                               "2026-11-27T11:30:00+00:00")
        story = next(item for item in evidence_library() if item["id"] == "mj-bad-five-number-ones")
        formats = []

        def render(record, _draft):
            formats.append(record["format"])
            if record["format"] == "vertical":
                raise company.FreshPhotoUnavailable("No usable image.")
            self.assertEqual(record["voice_language"], "fr")
            self.assertGreater(sum(len(scene.split()) for scene in record["narration_scenes"]), 500)
            folder = company.MEDIA / record["id"]
            folder.mkdir(exist_ok=True)
            (folder / "long.mp4").write_bytes(bytes(2048))
            return True

        with patch.object(company, "gather", return_value=([story], [], [])), \
                patch.object(company, "render", side_effect=render), \
                patch.object(company, "media_credits", return_value=["Photo: New licensed photo"]):
            job = self.advance(identity, "waiting_connection", ticks=45)
        self.assertEqual(formats, ["vertical", "long-form"])
        self.assertEqual(job["content_id"], identity)
        self.assertEqual(job["format"], "long-form")
        self.assertEqual(job["daily_key"], "2026-11-27T11:30:00+00:00")

        with store.db() as conn:
            job = dict(conn.execute("SELECT * FROM campaign WHERE id=?", (identity,)).fetchone())
        with patch.object(company, "enabled", return_value=True), patch.object(company, "connection_ready", return_value=True):
            self.assertEqual(company.publishing(job, json.loads(job["payload"])), "Delivery queued for Youtube.")
        draft = self.client.get(f"/api/content/{identity}").json()
        self.assertEqual(draft["asset"], f"/media/{identity}/long.mp4")
        self.assertEqual(draft["state"], "approved")
        self.assertEqual([row["platform"] for row in draft["deliveries"]], ["youtube"])

    def test_verified_long_form_is_not_repeated_after_the_catalog_is_used(self):
        company.set_controls(company.Controls(daily=False, long_form_fallback=True))
        with store.db() as conn:
            for index, key in enumerate(company.long_form.EPISODES):
                previous = company.insert_campaign(conn, company.Campaign(), f"2026-11-27T0{index}:00:00+00:00")
                conn.execute("UPDATE campaign SET format='long-form',state='complete',source_key=? WHERE id=?",
                             (key, previous))
            identity = company.insert_campaign(conn, company.Campaign(), "2026-11-27T11:30:00+00:00")
        with patch.object(company, "gather", return_value=([], [], [])):
            job = self.advance(identity, "skipped")
        self.assertIn("No eligible Short or unused verified long-form", job["error"])
        self.assertIsNone(job["content_id"])

    def test_automatic_edition_skips_old_and_future_stories(self):
        self.assertEqual(self.client.post("/api/company/campaigns", json={
            "series": "pop-history", "format": "post",
        }).status_code, 422)
        with store.db() as conn:
            identity = company.insert_campaign(conn, company.Campaign(beat="k-pop"), "2026-01-01T00:00:00+00:00")
            job = dict(conn.execute("SELECT * FROM campaign WHERE id=?", (identity,)).fetchone())
        news = {"id": "bts-official", "beat": "k-pop", "subject": "BTS",
                "kind": "Official update", "url": "https://example.org/bts"}
        facts = {"candidates": [*evidence_library(), {**news, "date": "2025-12-01"},
                                {**news, "date": "2026-01-05"}]}
        with patch.object(company, "timestamp", return_value="2026-01-01T04:00:00+00:00"):
            facts["candidates"] = [item for item in facts["candidates"] if item["kind"] != "History"]
            company.strategy(job, facts)
            company.product_manager(job, facts)
        with store.db() as conn:
            saved = conn.execute("SELECT state, source_key, series FROM campaign WHERE id=?", (identity,)).fetchone()
        self.assertEqual(tuple(saved), ("skipped", None, None))

    def test_product_manager_uses_manual_post_views_for_history_and_rotates_marvel(self):
        with store.db() as conn:
            identity = company.insert_campaign(conn, company.Campaign(beat="celebrity"), "2026-11-27T00:00:00+00:00")
            for content_id, title, views in (("mj", "Michael Jackson · Time capsule", 1100), ("elton", "Elton John · Archive", 1800)):
                now = store.timestamp()
                conn.execute("""INSERT INTO content (id,brand,topic,format,provider,brief,sources,state,created_at,updated_at)
                    VALUES (?,'FanSignal',?,'vertical','template','Test','[]','approved',?,?)""", (content_id,title,now,now))
                conn.execute("""INSERT INTO delivery (content_id,platform,state,due_at,updated_at,views,measured_at)
                    VALUES (?,'youtube','published',?,?,?,?)""", (content_id,now,now,views,now))
            job = dict(conn.execute("SELECT * FROM campaign WHERE id=?", (identity,)).fetchone())
        ideas = [item for item in evidence_library() if item["id"] in {
            "mj-bad-five-number-ones", "elton-first-solo-uk-number-one", "marvel-doomsday-ticketing",
        }]
        data = {"market": "US", "language": "en", "fallback_candidates": ideas}
        with patch.object(company, "timestamp", return_value="2026-11-27T00:00:00+00:00"):
            company.product_manager(job, data)
        self.assertEqual(data["source"]["id"], "elton-first-solo-uk-number-one")
        self.assertEqual(data["product"]["kind"], "history")
        self.assertEqual(data["product"]["best_previous_subject_views"], 1800)
        with store.db() as conn:
            for hour in ("02", "04"):
                previous = company.insert_campaign(conn, company.Campaign(), f"2026-11-26T{hour}:00:00+00:00")
                conn.execute("""UPDATE campaign SET payload='{"product":{"kind":"history"}}' WHERE id=?""", (previous,))
        data = {"market": "US", "language": "en", "fallback_candidates": ideas}
        with patch.object(company, "timestamp", return_value="2026-11-27T00:00:00+00:00"):
            company.product_manager(job, data)
        self.assertEqual(data["source"]["id"], "marvel-doomsday-ticketing")
        self.assertEqual(data["product"]["kind"], "marvel")

    def test_sourced_short_builds_towards_a_verified_payoff_in_each_language(self):
        source = next(item for item in evidence_library() if item["id"] == "mj-bad-five-number-ones")
        for language in ("en", "fr"):
            with self.subTest(language=language):
                job = {"prompt": "", "format": "vertical", "user_sources": "[]"}
                data = {"source": source, "language": language}
                company.writer(job, data)
                draft = data["draft"]
                self.assertNotIn("Dirty Diana", draft["scenes"][0])
                self.assertIn("Dirty Diana", draft["scenes"][-2])
                self.assertIn("Smooth Criminal", draft["scenes"][-1])
                self.assertEqual(data["source_urls"], [source["url"], *source["story_sources"]])
                self.assertIn(source["story_sources"][0], draft["caption"])

    def test_single_fact_short_has_no_narrated_filler(self):
        source = next(item for item in evidence_library() if item["id"] == "mj-off-the-wall")
        draft, sources = company.source_short(source, "en")
        self.assertEqual(draft.scenes, [source["en"]])
        self.assertIn("Off the Wall", draft.title)
        self.assertEqual(sources, [source["url"]])

    def test_declining_a_held_draft_cancels_pending_uploads(self):
        identity = self.client.post("/api/company/campaigns", json={
            "format": "post", "prompt": "Make a Reel about Michael Jackson Thriller",
        }).json()["id"]
        self.advance(identity, "waiting_approval")
        now = store.timestamp()
        with store.db() as conn:
            conn.execute("""INSERT INTO delivery (content_id,platform,state,due_at,updated_at,error)
                VALUES (?,'youtube','scheduled',?,?,'Previous limit')""", (identity, now, now))
            conn.execute("""INSERT INTO delivery (content_id,platform,state,due_at,updated_at,remote_id)
                VALUES (?,'instagram','published',?,?,'existing-post')""", (identity, now, now))
        endpoint = f"/api/content/{identity}"
        response = self.client.post(endpoint + "/reject")
        self.assertEqual(response.status_code, 200, response.text)
        item = self.client.get(endpoint).json()
        self.assertEqual(item["state"], "rejected")
        self.assertEqual(item["campaign"]["state"], "cancelled")
        deliveries = {row["platform"]: row for row in item["deliveries"]}
        self.assertEqual(deliveries["youtube"]["state"], "cancelled")
        self.assertIsNone(deliveries["youtube"]["error"])
        self.assertEqual(deliveries["instagram"]["state"], "published")
        self.assertEqual(deliveries["instagram"]["remote_id"], "existing-post")

    def test_stale_automatic_upload_returns_to_review(self):
        now = "2026-01-11T00:00:00+00:00"
        with store.db() as conn:
            identity = company.insert_campaign(conn, company.Campaign(), "2026-01-01T00:00:00+00:00")
            conn.execute("""INSERT INTO content
                (id,brand,topic,format,provider,brief,sources,state,created_at,updated_at)
                VALUES (?,'FanSignal','Test','vertical','company','Test','[]','approved',?,?)""",
                (identity, now, now))
            conn.execute("""UPDATE campaign SET content_id=?,state='waiting_delivery',
                payload='{"source":{"kind":"Official update","date":"2026-01-01"}}' WHERE id=?""",
                (identity, identity))
            conn.execute("INSERT INTO delivery (content_id,platform,state,due_at,updated_at) VALUES (?,'youtube','scheduled',?,?)",
                         (identity, now, now))
            company.hold_outdated_editions(conn, now)
            self.assertEqual(conn.execute("SELECT state FROM content WHERE id=?", (identity,)).fetchone()[0], "review")
            self.assertEqual(conn.execute("SELECT state FROM campaign WHERE id=?", (identity,)).fetchone()[0], "waiting_approval")
            self.assertEqual(conn.execute("SELECT state FROM delivery WHERE content_id=?", (identity,)).fetchone()[0], "scheduled")
            # An explicit subsequent approval allows a historical upload once the operator has reviewed it.
            conn.execute("UPDATE content SET state='approved' WHERE id=?", (identity,))
            company.event(conn, identity, "editorial", company.APPROVAL_EVENT)
            company.hold_outdated_editions(conn, now)
            self.assertEqual(conn.execute("SELECT state FROM content WHERE id=?", (identity,)).fetchone()[0], "approved")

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
