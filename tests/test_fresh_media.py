import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from studio import fresh_media
from studio.editorial_media import Photo


class FreshMediaTests(unittest.TestCase):
    def test_selects_unseen_photos_and_rejects_a_resized_copy(self):
        with tempfile.TemporaryDirectory() as fixture:
            root = Path(fixture)
            old = (root / "old")
            new = (root / "new")
            last = (root / "last")
            for folder in (old, new, last):
                folder.mkdir()
            prior = root / "prior.jpg"
            image = Image.linear_gradient("L").rotate(90)
            image.save(prior)
            second = root / "second.jpg"
            image.rotate(180).save(second)
            resized = root / "resized.jpg"
            image.resize((144, 144)).save(resized)
            previous = Photo(prior, "ARCHIVE PHOTO", "Photo: Prior archive")
            candidate = Photo(second, "ARCHIVE PHOTO", "Photo: Different archive")
            duplicate = Photo(resized, "ARCHIVE PHOTO", "Photo: Resized copy")
            (old / "media-credits.json").write_text(json.dumps([previous.credit]), encoding="utf-8")
            with patch.object(fresh_media, "photos_for", return_value=[previous, candidate]):
                with fresh_media.select_photos(new, "Subject", None, 2, True) as photos:
                    self.assertEqual(photos, [candidate])
            (old / "visuals.json").write_text(json.dumps([fresh_media.fingerprint(prior)]), encoding="utf-8")
            with patch.object(fresh_media, "photos_for", return_value=[duplicate, candidate]):
                with self.assertRaises(fresh_media.FreshPhotoUnavailable):
                    with fresh_media.select_photos(last, "Subject", None, 2, True):
                        self.fail("Previously used images must not be selected.")

