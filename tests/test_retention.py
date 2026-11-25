import tempfile
import unittest
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from unittest.mock import patch

import httpx

from studio import company, product, retention, store


class RetentionTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DATA", Path(folder)))
        self.enterContext(patch.object(store, "MEDIA", Path(folder) / "media"))
        store.initialize()
        company.initialize()
        with store.db() as conn:
            conn.execute("""INSERT INTO content
                (id, brand, topic, format, provider, brief, sources, state, created_at, updated_at)
                VALUES ('short', 'FanSignal', 'Archive edition', 'vertical', 'template', 'brief', '[]',
                        'approved', '2026-11-10', '2026-11-10')""")
            conn.execute("""INSERT INTO delivery (content_id, platform, state, due_at, remote_id, updated_at)
                VALUES ('short', 'youtube', 'published', '2026-11-10', 'test-123456',
                        '2026-11-11T02:00:00+00:00')""")

    def test_windows_use_pacific_release_date_and_wait_for_reporting(self):
        with store.db() as conn:
            now = datetime(2026, 11, 17, 15, tzinfo=timezone.utc)
            only_day, = retention.targets(conn, now)
            self.assertEqual([d.isoformat() for d in only_day[1:]], ["2026-11-10", "2026-11-10"])
            now = datetime(2026, 11, 20, 15, tzinfo=timezone.utc)
            day, week = retention.targets(conn, now)
            self.assertEqual([d.isoformat() for d in week[1:]], ["2026-11-10", "2026-11-16"])

    def test_saves_provider_metrics_by_column_name_and_preserves_pending(self):
        def youtube(request):
            self.assertEqual(request.url.params["filters"], "video==test-123456")
            self.assertEqual(request.url.params["metrics"], ",".join(retention.COLUMNS))
            return httpx.Response(200, json={
                "columnHeaders": [{"name": name} for name in ("subscribersGained", "engagedViews", "averageViewPercentage")],
                "rows": [[0, 55, 102.7]],
            })

        with store.db() as conn:
            now = datetime(2026, 11, 20, 15, tzinfo=timezone.utc)
            jobs = list(islice(retention.targets(conn, now), 1))
            client = httpx.Client(transport=httpx.MockTransport(youtube))
            with patch.object(retention.httpx, "Client", return_value=client), patch.object(retention, "google_headers"):
                updated, error = retention.refresh_reports(conn, jobs)
            self.assertEqual(updated, 1)
            self.assertIsNone(error)
            report = retention.snapshot(conn)["posts"][0]["windows"]
            self.assertEqual(report[1], {"engaged_views": 55, "average_view_percentage": 102.7,
                                         "subscribers_gained": 0})
            self.assertEqual(report[7], {"pending": True})

    def test_service_disabled_is_reported_before_authentication_advice(self):
        request = httpx.Request("GET", retention.REPORT_URL)
        response = httpx.Response(403, request=request, json={"error": {"details": [{"reason": "SERVICE_DISABLED"}]}})
        self.assertIn("Enable the YouTube Analytics API", retention.failure_message(
            httpx.HTTPStatusError("Forbidden", request=request, response=response)))


class ProductTests(unittest.TestCase):
    def test_submit_rejects_main_before_accessing_credentials(self):
        with patch.object(product, "repository", return_value="owner/fansignal"), \
                patch.object(product, "git", return_value="main"), patch.object(product, "credential") as credential:
            with self.assertRaisesRegex(RuntimeError, "codex/product-"):
                product.submit(Path.cwd(), "Feature", "Review this change.")
            credential.assert_not_called()

    def test_submit_pushes_one_branch_and_opens_draft_against_main(self):
        def git(_workspace, *args, **kwargs):
            if args[0] == "push":
                self.assertEqual(args, ("push", "origin", "HEAD:refs/heads/codex/product-feature"))
            return {"branch": "codex/product-feature", "status": "", "rev-list": "1", "push": ""}[args[0]]

        def github(request):
            if request.method == "POST":
                import json
                payload = json.loads(request.content)
                self.assertTrue(payload["draft"])
                self.assertEqual(payload["head"], "codex/product-feature")
                self.assertEqual(payload["base"], "main")
                return httpx.Response(201, json={"html_url": "https://github.com/owner/fansignal/pull/1"})
            if request.url.path.endswith("/pulls"):
                return httpx.Response(200, json=[])
            return httpx.Response(200, json={"private": True, "permissions": {"push": True}})

        client = httpx.Client(base_url="https://api.github.com/repos/owner/fansignal",
                              transport=httpx.MockTransport(github))
        with patch.object(product, "repository", return_value="owner/fansignal"), \
                patch.object(product, "git", side_effect=git), patch.object(product, "credential", return_value="test-token"), \
                patch.object(product.httpx, "Client", return_value=client):
            self.assertEqual(product.submit(Path.cwd(), "Feature", "Review this change."),
                             "https://github.com/owner/fansignal/pull/1")
