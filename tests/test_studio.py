import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from studio import creation, main, publishing, store
from studio.models import Draft


EXAMPLE = {
    "brand": "Dhruv Labs",
    "topic": "A sharper video hook",
    "brief": "Show the result first.\nExplain one concrete technique.",
    "format": "post",
    "sources": ["https://example.org/reference"],
}
APPROVAL = {"facts": True, "original": True, "rights": True}


class YouTubePublishingTests(unittest.TestCase):
    def test_youtube_upload_uses_the_correct_file_from_a_database_row(self):
        draft = Draft(title="Archive story", caption="A verified archive story.", scenes=["Chapter one"], hashtags=[])
        with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as conn:
            folder = Path(tmp) / "draft"
            folder.mkdir()
            conn.row_factory = sqlite3.Row
            for format_name, filename in (("vertical", "short.mp4"), ("long-form", "long.mp4")):
                with self.subTest(format=format_name):
                    video = filename.encode()
                    (folder / filename).write_bytes(video)
                    record = conn.execute("SELECT 'draft' AS id, ? AS format, ? AS qa",
                                          (format_name, '{"facts":true,"rights":true,"original":true}')).fetchone()

                    def request(call):
                        if call.method == "POST":
                            self.assertEqual(int(call.headers["X-Upload-Content-Length"]), len(video))
                            return httpx.Response(200, headers={"Location": "https://www.googleapis.com/upload/mock"})
                        self.assertEqual(call.method, "PUT")
                        self.assertEqual(call.read(), video)
                        return httpx.Response(200, json={"id": "uploaded"})

                    with patch.object(publishing, "MEDIA", Path(tmp)), \
                            patch.object(publishing, "google_headers", return_value={}), \
                            httpx.Client(transport=httpx.MockTransport(request)) as client:
                        self.assertEqual(publishing.youtube(client, record, draft, draft.caption), "uploaded")

    def test_revoked_refresh_token_reports_reconnection_before_upload(self):
        def oauth(request):
            self.assertEqual(request.url.host, "oauth2.googleapis.com")
            return httpx.Response(400, json={"error": "invalid_grant"})

        with httpx.Client(transport=httpx.MockTransport(oauth)) as client:
            with self.assertRaisesRegex(creation.StudioError, "Reconnect the channel"):
                publishing.youtube(client, {"id": "draft", "format": "vertical"}, SimpleNamespace(upload_sound=None), "")


class StudioTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name)
        media = data / "media"
        self.enterContext(patch.object(store, "DATA", data))
        for module in (store, main, creation):
            self.enterContext(patch.object(module, "MEDIA", media))
        self.enterContext(patch.dict(os.environ, {
            "ENABLE_PUBLISHING": "0", "PAPERCLIP_SECRET": "p" * 40,
            "INSTAGRAM_MEDIA_SECRET": "m" * 40,
        }))
        self.client = self.enterContext(TestClient(main.app))

    def wait_for(self, content_id, condition):
        for _ in range(160):
            result = self.client.get(f"/api/content/{content_id}").json()
            if condition(result):
                return result
            time.sleep(0.15)
        self.fail(f"Job did not reach the expected state: {result}")

    def generate(self, **overrides):
        response = self.client.post("/api/content", json={**EXAMPLE, **overrides})
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def test_edit_render_download_and_approval(self):
        draft = self.generate()
        endpoint = f"/api/content/{draft['id']}"
        self.assertEqual(self.client.post(endpoint + "/schedule", json={"platforms": ["instagram"]}).status_code, 409)
        item = self.wait_for(draft["id"], lambda item: item["state"] != "queued" and item["state"] != "generating")
        self.assertEqual(item["state"], "review", item)
        self.assertEqual(item["sources"], EXAMPLE["sources"])
        response = self.client.get(item["preview"])
        self.assertEqual(response.status_code, 200)
        from io import BytesIO
        self.assertEqual(Image.open(BytesIO(response.content)).size, (1080, 1350))
        updated = {**item["draft"], "scenes": ["Replace this with a stronger hook."]}
        self.assertEqual(self.client.put(endpoint, json=updated).status_code, 202)
        self.wait_for(draft["id"], lambda item: item["state"] == "review")
        self.assertEqual(self.client.post(endpoint + "/approve", json={**APPROVAL, "rights": False}).status_code, 422)
        approved = self.client.post(endpoint + "/approve", json=APPROVAL)
        self.assertEqual(approved.json()["state"], "approved")
        self.assertEqual(self.client.put(endpoint, json=updated).status_code, 409)

    def test_paperclip_auth_replay_and_pause(self):
        url = "/api/paperclip"
        payload = {**EXAMPLE, "runId": "test-run"}
        self.assertEqual(self.client.post(url, json=payload).status_code, 401)
        self.assertEqual(self.client.post("/api/automation/pause", json={"paused": True}).status_code, 200)
        headers = {"Authorization": "Bearer " + "p" * 40}
        first = self.client.post(url, json=payload, headers=headers).json()
        second = self.client.post(url, json=payload, headers=headers).json()
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["state"], "queued")
        self.client.post("/api/automation/pause", json={"paused": False})
        self.wait_for(first["id"], lambda item: item["state"] == "review")

    def test_schedule_and_prevent_duplicate_delivery(self):
        draft = self.generate()
        self.wait_for(draft["id"], lambda item: item["state"] == "review")
        endpoint = f"/api/content/{draft['id']}"
        self.client.post(endpoint + "/approve", json=APPROVAL)
        config = {"ENABLE_PUBLISHING": "1"}
        with patch.dict(os.environ, config), patch.object(main, "connection_ready", return_value=True), \
                patch.object(main, "deliver", return_value="media-id") as deliver:
            scheduled = self.client.post(endpoint + "/schedule", json={"platforms": ["instagram"]})
            self.assertEqual(scheduled.status_code, 202, scheduled.text)
            item = self.wait_for(draft["id"], lambda item: item["deliveries"][0]["state"] == "published")
            self.assertEqual(item["deliveries"][0]["remote_id"], "media-id")
            self.assertEqual(self.client.post(endpoint + "/schedule", json={"platforms": ["instagram"]}).status_code, 409)
            deliver.assert_called_once()

    def test_youtube_limit_defers_delivery_without_a_duplicate_attempt(self):
        draft = self.generate(format="post")
        self.wait_for(draft["id"], lambda item: item["state"] == "review")
        self.client.post(f"/api/content/{draft['id']}/approve", json=APPROVAL)
        with store.db() as conn:
            record = conn.execute("SELECT * FROM content WHERE id=?", (draft["id"],)).fetchone()
            now = store.timestamp()
            conn.execute("""INSERT INTO delivery (content_id,platform,state,due_at,updated_at)
                VALUES (?,'youtube','publishing',?,?)""", (draft["id"], now, now))
        with patch.object(main, "deliver", side_effect=main.YouTubeUploadLimit("YouTube daily limit")):
            main.run_delivery(record, "youtube")
        with store.db() as conn:
            delivery = conn.execute("SELECT state,due_at FROM delivery WHERE content_id=?", (draft["id"],)).fetchone()
            resume = main.youtube_resume_at(conn, now)
        self.assertEqual(delivery["state"], "scheduled")
        self.assertEqual(delivery["due_at"], resume)
        with patch.dict(os.environ, {"ENABLE_PUBLISHING": "1"}):
            self.assertIsNone(main.next_job())

    def test_french_video_requires_narration(self):
        draft = creation.Draft(title="Un fait culturel", caption="En français.",
                               scenes=["Une scène en français."], hashtags=[])
        record = {"id": "fr-test", "format": "vertical", "brand": "FanSignal", "voice_language": "fr-FR"}
        with patch.object(creation, "ffmpeg", return_value="ffmpeg"), \
                patch.object(creation.studio_audio, "ensemble", return_value=(None, None, None)), \
                patch.object(creation, "soundtrack", return_value=(None, None)):
            with self.assertRaisesRegex(creation.StudioError, "French voice-over could not be generated"):
                creation.render(record, draft)

    def test_video_captions_keep_words_in_order_at_readable_lengths(self):
        scene = "In 1987, the first single hit number one. Then came Dirty Diana."
        cards = creation.caption_frames(scene, 8)
        self.assertEqual(" ".join(text for text, _ in cards), scene)
        self.assertTrue(all(len(text) <= 33 and len(text.split()) <= 5 for text, _ in cards))
        self.assertAlmostEqual(sum(hold for _, hold in cards), 8)
        song = "“The Way You Make Me Feel”"
        cards = creation.caption_frames(f"Then came {song} on the Billboard Hot 100.", 4)
        self.assertIn(song, [text for text, _ in cards])
        self.assertFalse(any(text.endswith(" on") for text, _ in cards))

    def test_manual_youtube_schedule_respects_cooldown_and_keeps_later_dates(self):
        item = self.generate(format="post")
        self.wait_for(item["id"], lambda draft: draft["state"] == "review")
        path = f"/api/content/{item['id']}"
        self.client.post(path + "/approve", json=APPROVAL)
        resume = "2035-01-01T00:00:00+00:00"
        later = "2035-01-02T00:00:00+00:00"
        with store.db() as conn:
            conn.execute("UPDATE content SET format='vertical' WHERE id=?", (item["id"],))
            conn.execute("INSERT INTO settings VALUES (?,?)", (main.YOUTUBE_RESUME_KEY, resume))
            conn.execute("INSERT INTO settings VALUES ('paused','1')")
        with patch.dict(os.environ, {"ENABLE_PUBLISHING": "1"}), \
                patch.object(main, "connection_ready", return_value=True):
            first = self.client.post(path + "/schedule", json={"platforms": ["youtube"]})
            self.assertEqual(first.status_code, 202, first.text)
            self.assertEqual(first.json()["deliveries"][0]["due_at"], resume)
            self.assertEqual(first.json()["deliveries"][0]["error"], main.YOUTUBE_LIMIT_MESSAGE)
            second = self.client.post(path + "/schedule", json={"platforms": ["youtube"], "due_at": later})
            self.assertEqual(second.status_code, 202, second.text)
            self.assertEqual(second.json()["deliveries"][0]["due_at"], later)
            self.assertIsNone(second.json()["deliveries"][0]["error"])

    @unittest.skipUnless(creation.ffmpeg(), "FFmpeg is required for a video smoke test")
    def test_vertical_asset_and_signed_media(self):
        draft = self.generate(format="vertical", brief="Show the finished result.")
        item = self.wait_for(draft["id"], lambda item: item["state"] in {"review", "failed"})
        self.assertEqual(item["state"], "review", item)
        response = self.client.get(item["asset"], headers={"Range": "bytes=0-63"})
        self.assertEqual(response.status_code, 206)
        self.assertIn(b"ftyp", response.content)
        path = f"/published-media/{draft['id']}/short.mp4"
        expires = int(time.time()) + 120
        signature = main.media_signature(draft["id"], "short.mp4", expires)
        self.assertEqual(self.client.head(path, params={"expires": expires, "signature": signature}).status_code, 200)
        self.assertEqual(self.client.head(path, params={"expires": expires, "signature": "wrong"}).status_code, 404)

    @unittest.skipUnless(creation.ffmpeg(), "FFmpeg is required for a video smoke test")
    def test_upload_sound_bypasses_default_audio(self):
        item = self.generate(format="vertical", brief="Show the finished result.")
        self.wait_for(item["id"], lambda draft: draft["state"] == "review")
        endpoint = f"/api/content/{item['id']}"
        draft = self.client.get(endpoint).json()["draft"]
        draft["upload_sound"] = "Track to add in the Shorts editor"
        with patch.object(creation.studio_audio, "ensemble") as ensemble, \
                patch.object(creation, "music_for") as catalog:
            response = self.client.put(endpoint, json=draft)
            self.assertEqual(response.status_code, 202, response.text)
            result = self.wait_for(item["id"], lambda draft: draft["state"] in {"review", "failed"})
            self.assertEqual(result["state"], "review", result)
            ensemble.assert_not_called()
            catalog.assert_not_called()

    def test_private_routes_reject_external_origin(self):
        self.assertEqual(self.client.get("/", headers={"host": "example.org"}).status_code, 403)
        self.assertEqual(self.client.post("/api/content", headers={"Origin": "https://example.org"}, json=EXAMPLE).status_code, 403)


if __name__ == "__main__":
    unittest.main()
