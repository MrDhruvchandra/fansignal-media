import html
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from xml.etree import ElementTree

import httpx
from pydantic import BaseModel, Field, HttpUrl, ValidationError

from .config import DATA, setting
from .models import SceneText


MARKETS = {
    "US": ("United States", "America/New_York", "en"),
    "GB": ("United Kingdom", "Europe/London", "en"),
    "AU": ("Australia", "Australia/Sydney", "en"),
    "FR": ("France", "Europe/Paris", "fr"),
    "CA": ("Canada", "America/Toronto", "en"),
}
BEATS = {
    "michael-jackson": {"label": "Michael Jackson", "q": "Michael Jackson fan facts",
                        "subjects": {"Michael Jackson": "UC5OrDvL9DscpcAstz7JnQGA"}},
    "k-pop": {"label": "K-pop", "q": "K-pop facts BTS BLACKPINK",
              "subjects": {"BLACKPINK": "UCOmHUn--16B90oW2L6FRR3A", "BTS": "UCLkAepWjdylmXSltofFvsYQ"}},
    "celebrity": {"label": "Celebrity culture", "q": "Taylor Swift pop culture facts",
                  "subjects": {"Taylor Swift": "UCqECaJ8Gagnn7YCbPEzWH6g"}},
    "marvel": {"label": "Marvel movies", "q": "Marvel Studios upcoming movie official",
               "subjects": {"Marvel Entertainment": "UCvC4D8onUfXzvjTOM-dBfEA"}},
}
ROCK = "https://rockhall.com/inductees/michael-jackson/"
BLACKPINK = "https://www.guinnessworldrecords.com/news/icons/blackpink-k-pop-sensations"
SWIFT = "https://live.grammy.com/artists/taylor-swift/15450/"
HISTORY = [
    ("mj-off-the-wall", "michael-jackson", "Michael Jackson", ROCK,
     "Michael Jackson released Off the Wall in 1979.",
     "Michael Jackson a sorti Off the Wall en 1979."),
    ("mj-thriller", "michael-jackson", "Michael Jackson", ROCK,
     "Michael Jackson released Thriller in 1982.",
     "Michael Jackson a sorti Thriller en 1982."),
    ("mj-rock-hall", "michael-jackson", "Michael Jackson", ROCK,
     "The Rock & Roll Hall of Fame inducted Michael Jackson as a solo performer in 2001.",
     "Le Rock & Roll Hall of Fame a intronisé Michael Jackson en solo en 2001."),
    ("mj-jackson-five", "michael-jackson", "Michael Jackson", "https://rockhall.com/wp-content/uploads/2024/03/The_Jackson_5_1997.pdf",
     "The Jackson 5 were inducted into the Rock & Roll Hall of Fame in 1997.",
     "Les Jackson 5 sont entrés au Rock & Roll Hall of Fame en 1997."),
    ("blackpink-debut", "k-pop", "BLACKPINK", BLACKPINK,
     "BLACKPINK debuted in 2016 under YG Entertainment.",
     "BLACKPINK a débuté en 2016 chez YG Entertainment."),
    ("blackpink-album", "k-pop", "BLACKPINK", BLACKPINK,
     "In 2022, BLACKPINK became the first K-pop girl group to top the UK and US album charts.",
     "En 2022, BLACKPINK est devenu le premier groupe féminin de K-pop en tête des classements UK et US."),
    ("blackpink-mbe", "k-pop", "BLACKPINK", BLACKPINK,
     "In 2023, BLACKPINK were awarded honorary MBEs at Buckingham Palace.",
     "En 2023, BLACKPINK a reçu des titres de MBE honoraires à Buckingham Palace."),
    ("bts-fake-love", "k-pop", "BTS",
     "https://www.guinnessworldrecords.com/world-records/534305-first-k-pop-group-to-reach-the-top-10-on-the-us-singles-chart",
     "BTS reached No. 10 on the US Hot 100 with Fake Love in 2018, a first for a K-pop group.",
     "En 2018, BTS a atteint la 10e place du Hot 100 avec Fake Love, une première pour un groupe de K-pop."),
    ("swift-debut", "celebrity", "Taylor Swift", SWIFT,
     "Taylor Swift released her self-titled debut album in 2006 at age 16.",
     "Taylor Swift a sorti son premier album, à son nom, en 2006 à 16 ans."),
    ("swift-midnights", "celebrity", "Taylor Swift", "https://www.grammy.com/albums/midnights/",
     "Midnights won Album of the Year at the 2024 Grammy Awards, Taylor Swift's fourth win in the category.",
     "Midnights a remporté le Grammy de l’album de l’année en 2024, le quatrième de Taylor Swift."),
]
NEWS_DAYS = 10
NAMESPACES = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


class Reference(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9-]{1,60}$")
    beat: str
    subject: str = Field(min_length=1, max_length=36)
    url: HttpUrl
    en: str = Field(min_length=1, max_length=210)
    fr: str = Field(min_length=1, max_length=210)
    channel: str | None = Field(default=None, pattern=r"^UC[\w-]{22}$")
    published_on: date | None = None
    release_on: date | None = None
    image_subject: str | None = Field(default=None, max_length=80)
    story: dict[Literal["en", "fr"], Annotated[list[SceneText], Field(min_length=2, max_length=6)]] = Field(
        default_factory=dict)
    story_sources: list[HttpUrl] = Field(default_factory=list, max_length=4)


def custom_references():
    path = DATA / "editorial-sources.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
        return [Reference.model_validate(row) for row in rows[:100] if row.get("beat") in BEATS]
    except (OSError, ValueError, ValidationError, TypeError, AttributeError):
        return []


def evidence_library():
    starter = [{"id": key, "beat": beat, "subject": subject, "url": url, "en": english, "fr": french,
                "kind": "History"} for key, beat, subject, url, english, french in HISTORY]
    custom = [{"id": "editorial-" + row.id, "beat": row.beat, "subject": row.subject, "url": str(row.url),
               "en": row.en, "fr": row.fr, "kind": "Official update" if row.published_on else "History",
               "date": row.published_on.isoformat() if row.published_on else None,
               "release_on": row.release_on.isoformat() if row.release_on else None,
               "image_subject": row.image_subject, "story": row.story,
               "story_sources": [str(url) for url in row.story_sources]} for row in custom_references()]
    features = [
        {"id": "mj-bad-five-number-ones", "beat": "michael-jackson", "subject": "Michael Jackson",
         "kind": "History", "url": "https://rockhall.com/inductees/michael-jackson/5/",
         "en": "Michael Jackson’s Bad was the first album to produce five number-one singles on the Billboard Hot 100.",
         "fr": "Avec Bad, Michael Jackson a signé le premier album à placer cinq singles en tête du Billboard Hot 100.",
         "feature": {"en": "The song that sealed Michael Jackson’s five No. 1 streak",
                     "fr": "Le titre qui a offert à Michael Jackson son cinquième numéro un"},
         "story_sources": ["https://store-fr.michaeljackson.com/products/michael-jackson-bad-lp-picture"],
         "story": {
             "en": [
                 "Which song gave Michael Jackson his fifth number one from the same album?",
                 "It started in 1987. “I Just Can't Stop Loving You” hit number one, then so did “Bad”.",
                 "“The Way You Make Me Feel” and “Man in the Mirror” took the streak to four.",
                 "Then came “Dirty Diana”. Bad became the first album with five number ones on the Billboard Hot 100.",
                 "And the wild part? “Smooth Criminal”, from that very same album, only got to number seven.",
             ],
             "fr": [
                 "Quel titre a offert à Michael Jackson son cinquième numéro un avec le même album ?",
                 "En 1987, «I Just Can’t Stop Loving You» prend la tête du classement. Puis c’est au tour de «Bad».",
                 "«The Way You Make Me Feel» et «Man in the Mirror» portent la série à quatre.",
                 "Avec «Dirty Diana», Bad devient le premier album à placer cinq titres en tête du Hot 100.",
                 "Et «Smooth Criminal», sur le même album ? Il s’est arrêté à la septième place.",
             ],
         }},
        {"id": "elton-first-solo-uk-number-one", "beat": "celebrity", "subject": "Elton John",
         "kind": "History", "url": "https://www.eltonjohn.com/stories/diamond-moments-sacrifice",
         "en": "Elton John released more than 50 UK singles before Sacrifice earned him his first solo UK number one.",
         "fr": "Elton John a sorti plus de 50 singles au Royaume-Uni avant son premier numéro un en solo avec Sacrifice.",
         "feature": {"en": "Elton John’s first solo UK No. 1 took two tries",
                     "fr": "Elton John a dû s’y reprendre à deux fois pour son premier numéro un solo"},
         "story": {
             "en": [
                 "Elton John’s first solo UK number one nearly stalled at number fifty-five.",
                 "He’d already put out more than fifty singles in Britain. His only UK number one was a duet.",
                 "Then a BBC radio host started playing Sacrifice, months after its first release.",
                 "Elton put it out again, this time alongside Healing Hands.",
                 "On June twenty-third, nineteen ninety, Sacrifice finally took him to number one on his own.",
             ],
             "fr": [
                 "Le premier numéro un solo d’Elton John au Royaume-Uni avait d’abord plafonné à la 55e place.",
                 "Il avait déjà sorti plus de cinquante singles. Son seul numéro un britannique était un duo.",
                 "Puis un animateur de la BBC a remis Sacrifice à l’antenne, des mois après sa sortie.",
                 "Elton l’a ressorti avec Healing Hands sur le même disque.",
                 "Le 23 juin 1990, Sacrifice lui a enfin offert la première place en solo.",
             ],
         }},
        {"id": "marvel-doomsday-ticketing", "beat": "marvel", "subject": "Avengers: Doomsday",
         "image_subject": "Robert Downey Jr", "kind": "Official update", "date": "2026-11-23", "release_on": "2026-12-18",
         "url": "https://thewaltdisneycompany.com/news/movie-ticketing-disney-plus-avengers-doomsday/",
         "en": "Disney says U.S. Disney Plus subscribers can buy Avengers: Doomsday tickets through the app. The U.S. cinema release is December 18, 2026.",
         "fr": "Aux États-Unis, Disney Plus permet d’acheter des billets pour Avengers: Doomsday, prévu au cinéma le 18 décembre 2026.",
         "feature": {"en": "Disney Plus now sells Avengers: Doomsday cinema tickets",
                     "fr": "Disney Plus propose des billets pour Avengers: Doomsday"}},
    ]
    return list({row["id"]: row for row in (*features, *starter, *custom)}.values())


def fresh_story(item, today):
    if item.get("kind") != "Official update" or not item.get("date"):
        return False
    try:
        published = date.fromisoformat(item["date"])
    except (TypeError, ValueError):
        return False
    upcoming = item.get("release_on")
    return (today - timedelta(days=NEWS_DAYS - 1) <= published <= today
            and (not upcoming or today.isoformat() < upcoming))


def official_updates(client):
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=NEWS_DAYS)
    updates = []
    warnings = []
    movies = {item["subject"]: item for item in evidence_library()
              if item["beat"] == "marvel" and item.get("release_on") and item["release_on"] > now.date().isoformat()}
    coverage = {beat: dict(data["subjects"]) for beat, data in BEATS.items()}
    for row in custom_references():
        if row.channel:
            coverage[row.beat][row.subject] = row.channel
    for beat, subjects in coverage.items():
        for subject, channel in subjects.items():
            try:
                response = client.get("https://www.youtube.com/feeds/videos.xml", params={"channel_id": channel})
                response.raise_for_status()
                if len(response.content) > 768_000:
                    raise ValueError("Unexpected feed size")
                entries = ElementTree.fromstring(response.content).findall("a:entry", NAMESPACES)
                for entry in entries[:12 if beat == "marvel" else 4]:
                    video = entry.findtext("yt:videoId", namespaces=NAMESPACES) or ""
                    published = entry.findtext("a:published", namespaces=NAMESPACES) or ""
                    title = (entry.findtext("a:title", namespaces=NAMESPACES) or "").strip()
                    if not re.fullmatch(r"[\w-]{11}", video, re.ASCII) or not title or len(title) > 95:
                        continue
                    movie = {}
                    if beat == "marvel":
                        words = re.sub(r"\W+", " ", title.casefold())
                        movie = next((item for film, item in movies.items()
                                      if re.sub(r"\W+", " ", film.casefold()) in words), None)
                        if movie is None:
                            continue
                    if not cutoff <= datetime.fromisoformat(published) <= now:
                        continue
                    date = published[:10]
                    updates.append({"id": f"official-{video}", "beat": beat,
                                    "subject": movie.get("subject", subject), "image_subject": movie.get("image_subject"),
                                    "release_on": movie.get("release_on"),
                                    "url": f"https://www.youtube.com/watch?v={video}", "kind": "Official update",
                                    "en": f"{subject}'s official channel published “{title}” on {date}.",
                                    "fr": f"La chaîne officielle de {subject} a publié « {title} » le {date}.",
                                    "date": date, "headline": title})
            except (httpx.HTTPError, ElementTree.ParseError, ValueError, TypeError):
                warnings.append(f"Official upload feed unavailable for {subject}.")
    return updates, warnings


def youtube_signals(client, target, key):
    base = "https://www.googleapis.com/youtube/v3"
    published_after = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat().replace("+00:00", "Z")
    # Recent short-duration videos provide a discovery sample in each region.
    matches = {}
    for region, (_, _, language) in MARKETS.items():
        for beat in target:
            response = client.get(f"{base}/search", params={
                "key": key, "part": "snippet", "type": "video", "regionCode": region,
                "relevanceLanguage": language, "q": BEATS[beat]["q"], "order": "viewCount",
                "publishedAfter": published_after, "videoDuration": "short", "maxResults": 4,
            })
            response.raise_for_status()
            for item in response.json()["items"]:
                video = item["id"].get("videoId", "")
                if re.fullmatch(r"[\w-]{11}", video, re.ASCII):
                    matches.setdefault(video, set()).add((region, beat))
    signals = []
    ids = list(matches)
    for start in range(0, len(ids), 50):
        response = client.get(f"{base}/videos", params={
            "key": key, "part": "snippet,statistics", "id": ",".join(ids[start:start+50]),
        })
        response.raise_for_status()
        for item in response.json()["items"]:
            identifier = item["id"]
            for region, beat in sorted(matches.get(identifier, [])):
                signals.append({
                    "region": region, "beat": beat, "platform": "YouTube",
                    "title": html.unescape(item["snippet"]["title"])[:140],
                    "channel": item["snippet"].get("channelTitle", "")[:100],
                    "url": f"https://www.youtube.com/watch?v={identifier}",
                    "views": int(item["statistics"]["viewCount"]) if "viewCount" in item["statistics"] else None,
                })
    return sorted(signals, key=lambda item: item["views"] if item["views"] is not None else -1, reverse=True)


def instagram_signals(client):
    token, account, version = (setting(f"INSTAGRAM_DISCOVERY_{key}") for key in ("TOKEN", "USER_ID", "API_VERSION"))
    accounts = setting("INSTAGRAM_DISCOVERY_ACCOUNTS").split(",")
    if not token or not re.fullmatch(r"\d+", account) or not re.fullmatch(r"v\d+\.\d+", version):
        return [], []
    signals, warnings = [], []
    for handle in [value.strip() for value in accounts if value.strip()][:12]:
        if not re.fullmatch(r"[\w.]{1,30}", handle, re.ASCII):
            continue
        try:
            response = client.get(f"https://graph.facebook.com/{version}/{account}", headers={
                "Authorization": f"Bearer {token}",
            }, params={"fields": f"business_discovery.username({handle}){{media.limit(12){{permalink,media_type,caption,view_count}}}}"})
            response.raise_for_status()
            rows = response.json()["business_discovery"]["media"]["data"]
            for row in rows:
                url, views = row.get("permalink", ""), row.get("view_count")
                if views is None or not re.fullmatch(r"https://(?:www\.)?instagram\.com/reel/[\w-]+/?", url):
                    continue
                signals.append({"region": None, "beat": None, "platform": "Instagram",
                                "title": (row.get("caption") or "Instagram Reel")[:120],
                                "channel": handle, "url": url, "views": int(views)})
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            warnings.append(f"Instagram view counts unavailable for @{handle}.")
    return sorted(signals, key=lambda item: item["views"], reverse=True), warnings


def gather(beat, include_feeds=True):
    evidence = evidence_library()
    signals, warnings = [], []
    with httpx.Client(timeout=5, headers={"User-Agent": "AgenticContentStudio/1.0"}) as client:
        if include_feeds:
            new, feed_warnings = official_updates(client)
            evidence = [*new, *evidence]
            warnings.extend(feed_warnings)
        key = setting("YOUTUBE_RESEARCH_KEY")
        if key:
            try:
                signals = youtube_signals(client, [beat] if beat else BEATS, key)
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                warnings.append("YouTube regional search was unavailable during this run.")
        else:
            warnings.append("Add a YouTube Data API key to enable the five regional searches.")
        instagram, notices = instagram_signals(client)
        signals.extend(instagram)
        warnings.extend(notices)
    return evidence, signals, warnings
