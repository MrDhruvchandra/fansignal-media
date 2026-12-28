import unittest
from unittest.mock import patch

from studio import publishing
from studio.creation import StudioError


class VisualPublishPolicyTests(unittest.TestCase):
    def test_graphics_only_video_is_rejected_before_upload(self):
        record = {"id": "example", "format": "vertical"}
        with patch.object(publishing, "enabled", return_value=True), \
                patch.object(publishing, "connection_ready", return_value=True), \
                patch.object(publishing, "media_credits", return_value=["Original motion graphics: Studio"]), \
                patch.object(publishing.httpx, "Client") as client:
            with self.assertRaisesRegex(StudioError, "credited photo or licensed video"):
                publishing.deliver(record, "youtube")
            client.assert_not_called()

    def test_photo_and_video_credits_are_recognized(self):
        for credit in ("Photo: photographer", "Photos: photographer", "Video: creator"):
            with self.subTest(credit=credit), patch.object(publishing, "media_credits", return_value=[credit]):
                self.assertTrue(publishing.has_editorial_visual("example"))


if __name__ == "__main__":
    unittest.main()
