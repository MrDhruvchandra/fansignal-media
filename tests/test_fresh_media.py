import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import httpx
from PIL import Image

from studio import fresh_media
from studio.editorial_media import Photo


class FreshMediaTests(unittest.TestCase):
    def test_search_continues_past_used_photos_and_checks_the_next_page(self):
        def page(filename, license_url="https://creativecommons.org/licenses/by/4.0/"):
            return {
                "title": "File:" + filename,
                "imageinfo": [{
                    "mime": "image/jpeg", "width": 1100, "height": 900,
                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:" + filename,
                    "thumburl": "https://upload.wikimedia.org/" + filename,
                    "extmetadata": {"Artist": {"value": "Archive photographer"}, "LicenseUrl": {"value": license_url}},
                }],
            }

        used = page("BLACKPINK_2018.jpg")
        valid = page("BLACKPINK_2019.jpg")
        rejected = page("BLACKPINK_2020.jpg", "https://creativecommons.org/licenses/by-nc/4.0/")
        poster = page("BLACKPINK_poster.jpg")
        data = BytesIO()
        Image.new("RGB", (800, 600), "pink").save(data, format="JPEG")
        searches, downloads = [], []

        def handle(request):
            if request.url.host == "commons.wikimedia.org":
                self.assertIn("haswbstatement:P180=Q25056945", request.url.params["gsrsearch"])
                offset = request.url.params.get("gsroffset")
                searches.append(offset)
                payload = ({"query": {"pages": [used, rejected]},
                            "continue": {"gsroffset": 36, "continue": "gsroffset||"}}
                           if offset is None else {"query": {"pages": [used, poster, valid]}})
                return httpx.Response(200, json=payload)
            downloads.append(request.url.path)
            return httpx.Response(200, content=data.getvalue())

        with tempfile.TemporaryDirectory() as fixture:
            folder = Path(fixture) / "media" / "new"
            folder.mkdir(parents=True)
            client = httpx.Client(transport=httpx.MockTransport(handle))
            with patch.object(fresh_media.httpx, "Client", return_value=client):
                selected = fresh_media.attempt_selection(
                    folder, "BLACKPINK", [], {fresh_media.commons_photo(used, " blackpink ")[3]}, set(), 1)
        self.assertEqual(searches, [None, "36"])
        self.assertEqual(downloads, ["/BLACKPINK_2019.jpg"])
        self.assertIn("BLACKPINK_2019.jpg", selected[0][0].credit)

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

