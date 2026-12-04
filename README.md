# FanSignal Media

A Paperclip-run fan media company that researches short-form video, creates original Shorts, Reels and Instagram image posts, and publishes eligible work automatically. The dashboard shows agent assignments, research results, every generated post, platform delivery status, and an inbox for approval requests.

The company starts with Michael Jackson fan history, K-pop, and celebrity coverage, with verified reference material for Michael Jackson, BTS, BLACKPINK and Taylor Swift. Its target markets are the United States, United Kingdom, Australia, France and Canada. Daily editions rotate the target market. The France edition uses French copy and narration.

## Run locally

Use Python 3.11+ and Node 24.11+. The studio and Paperclip listen on loopback. With Paperclip installed, there are three processes when you use local AI: Paperclip, the studio and Ollama.

1. In the project folder, install the Python dependencies and create a local configuration file.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   if (-not (Test-Path .env)) { Copy-Item .env.example .env }
   ```

2. Start the official [Paperclip runtime](https://github.com/paperclipai/paperclip) in a separate PowerShell window.

   ```powershell
   $env:PAPERCLIP_HTTP_ADAPTER_PRIVATE_ENDPOINT_ALLOWLIST = "http://127.0.0.1:8765"
   $fanSignalPaperclipData = Join-Path $env:LOCALAPPDATA "AgenticContentStudio/paperclip-data"
   npx paperclipai@2026.1117.0 onboard --yes --bind loopback --no-install-service --data-dir $fanSignalPaperclipData
   ```

   On later starts, set the same two PowerShell variables and run `npx paperclipai@2026.1117.0 run --data-dir $fanSignalPaperclipData`. The Paperclip board is at [localhost:3100](http://127.0.0.1:3100).

3. With Paperclip running, provision the company and start the dashboard. Provisioning is repeatable and refreshes the adapter configurations of the named company agents.

   ```powershell
   .\.venv\Scripts\python.exe -m studio.paperclip
   .\.venv\Scripts\python.exe -m studio.main
   ```

4. Open the [company dashboard](http://127.0.0.1:8765/). Select **Draft an edition for review** to start a source-led campaign. Enter a prompt in **Give the agents a brief** to request a specific Reel, Short, or image post. Use **Post library** to inspect a draft or publication and **Approvals** for drafts requiring a decision.

Use `.venv/bin/python` in place of the Windows Python path on macOS or Linux and choose a persistent directory for Paperclip data. The studio Docker container uses local FFmpeg and eSpeak. When Paperclip and the studio run in separate containers, supply both the Paperclip URL and a reachable private callback origin. Forward the studio’s callback with its loopback Host header.

On Windows, runtime state is stored in `%LOCALAPPDATA%/AgenticContentStudio` by default. Set `STUDIO_DATA` to change the location. Run one studio server for each data directory. Keep both services running and the machine awake for scheduled work. Overdue deliveries resume when both services are available again.

In **Studio → Scheduled programming**, enable **Use verified long-form when no Short is eligible** to let a scheduled Shorts slot fall back to a verified archive episode on YouTube. The fallback uses the same campaign and editorial checks, then publishes through the existing YouTube queue. It requires unused credited photos and full local ensemble narration. When the archive catalog has no unused episode, FanSignal records a skip and checks again in the next scheduled slot.

### Chat and tasks in local Paperclip

When Paperclip and FanSignal run on the same machine, enable the local Process adapter after provisioning the company and starting the studio.

```powershell
.\.venv\Scripts\python.exe -m studio.paperclip_interaction configure
```

In Paperclip **Chat**, ask a FanSignal editorial agent for the current campaign status. To request a draft from Chat or **New task**, use a brief such as `Create a Short about Elton John’s first US number one.` Assign new tasks to a FanSignal editorial agent. FanSignal takes the draft to its approval queue.

## How a campaign runs

```mermaid
flowchart TD
    Schedule["Two-hour research schedule"] --> API["Studio · FastAPI and durable queue"]
    Prompt["Dashboard prompt"] --> API
    API --> Paperclip["Paperclip · issue and agent assignments"]
    Paperclip --> Research["Audience Researcher"]
    Research --> Strategy["Programming Strategist"]
    Strategy --> Writer["Script Agent"]
    Writer --> Production["Executive Producer"]
    Production --> Editor["Standards Editor"]
    Editor -->|Pass| Distribution["Distribution Agent"]
    Editor -->|Needs approval| Inbox["Dashboard approval inbox"]
    Inbox -->|Approve| Distribution
    Distribution --> Channels["YouTube and Instagram"]
    Channels --> Analytics["Audience Analyst"]
    Analytics --> Strategy
```

Each campaign is a Paperclip issue. The studio assigns it to the next role after the previous role finishes. Paperclip wakes each role through an authenticated HTTP adapter. The studio records stage events and owns FFmpeg execution, editorial decisions, media storage and delivery state. Replayed callbacks are ignored. Known delivery errors can be retried. An ambiguous upload is held for investigation to prevent duplicates. [Paperclip HTTP adapter](https://github.com/paperclipai/paperclip-docs/blob/main/docs/reference/adapters/http.md)

The scheduler starts one research campaign per two-hour UTC slot while the studio is running. Automatic editions prefer unused official news from the last ten calendar days. When fresh news is unavailable, the Product Manager chooses an unused archival fact based on prior channel views or tests a verified upcoming Marvel movie update. History is labeled in the video and gets its own freshness rule. When a scheduled Short has no unused credited photo, the same campaign can try up to two other verified stories with different photo subjects. The campaign is skipped if it runs out of eligible stories or still cannot find a usable photo. Scheduled automatic videos return to review if their story expires before upload. You can request historical editions from the dashboard. To add verified dated stories to the research library, include an ISO date in `published_on` in `editorial-sources.json`. For upcoming films, use the `marvel` beat and include the confirmed `release_on` date and the credited `image_subject`. The official Marvel feed is matched to those films. A scheduled story that passes the editorial checks can publish automatically once a destination is available. Requests submitted from the dashboard always need approval. New scheduled uploads are spaced at least two hours apart per platform. The dashboard can pause new work at any time.

### Research and editorial rules

- With `YOUTUBE_RESEARCH_KEY` set, the researcher samples recent short-duration search results for each target market, ranked by public views for each topic query. The dashboard shows global view totals for videos found by a regional search. [YouTube Search API](https://developers.google.com/youtube/v3/docs/search/list)
- For optional Instagram competitor signals, configure `INSTAGRAM_DISCOVERY_TOKEN`, `INSTAGRAM_DISCOVERY_USER_ID`, `INSTAGRAM_DISCOVERY_API_VERSION` and a comma-separated list of professional usernames in `INSTAGRAM_DISCOVERY_ACCOUNTS`. This integration uses Facebook Login Business Discovery and shows global public Reel counts when returned for those accounts. [Meta Instagram media fields](https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/v21.0/)
- Current stories come from monitored official artist uploads. The archive contains sourced historical facts. Public search results guide topic selection. Scripts use official or editorial reference material for factual claims. Each post is labeled unofficial.
- Scheduled editions use verified sources. Scheduled Shorts and Reels pair the selected story with a credited photo from the media library. An edition is skipped if no unused eligible story is available or its editorial checks fail. Dashboard briefs go to **Approvals** after rendering. You can add verified subjects for autonomous treatment using `editorial-sources.json` in the data directory.
- The source file accepts an array of objects with `id`, `beat` (`michael-jackson`, `k-pop` or `celebrity`), `subject`, `url`, `en` and `fr` factual copy. Optionally add the artist’s official `channel` ID to monitor official updates. Add only material you have verified. Saved facts rotate without repeating a previously used daily story.
- The production agent uses matching licensed photos as backgrounds for Short and Reel text overlays. It mixes licensed background music under generic narration from Windows Speech or eSpeak, or plays music on its own when no matching voice is installed. The caption preview and publish requests include the photo and music credits.
- The audience analyst refreshes measured views and likes. The programming agent alternates discovery with follow-ups on topics that have performed well on your YouTube channel.

### Cinematic video defaults

Shorts and Reels use image-first framing, gentle camera motion, and captions that change in short beats. The Executive Producer’s [visual production profile](studio/visual-production.md) records the treatment and how to label ImageGen illustrations. The updated renderer applies this treatment to automated campaigns when installed.

### Reel media library

Run `python -m studio.editorial_media` to install the starter Michael Jackson photographs from the Ronald Reagan Library and the licensed instrumental *Funk Game Loop* by Kevin MacLeod. Run it with the same data directory as the dashboard.

For other subjects, save licensed photos in `editorial-assets/` in the data directory and add entries to `photo-library.json`. Each entry needs `subject`, `file`, an on-screen `label` with the event or year, `credit`, `source_url` and `license_url`. The renderer selects up to four unused, credited photos for Shorts and Reels with a known subject. For supported subjects it can find additional archive photos on Wikimedia Commons with CC BY or CC0 licenses. It labels archives on screen, preserves the creator and license credits, and recognizes previous uses even if the image was resized.

The default English audio uses the local Kokoro-82M voices George, Heart, Puck, and Bella. A new installation can enable the ensemble by placing `kokoro-v1.0.onnx` and `voices-v1.0.bin` in `models/kokoro/` under the studio data directory and installing `kokoro-onnx==0.6.0` into its `packages/` subdirectory with `pip install --target`. Place the approved instrumental at `music/fansignal-soft-piano.wav`. The renderer chooses a passage for each draft and lowers the score while a narrator speaks. French drafts use Kokoro-82M’s Siwis voice and require successful narration unless the draft specifies audio to add during upload. The local data directory holds the audio assets across app restarts.

For catalog music used when the original score is unavailable, save licensed audio in `music/` in the data directory and add entries to `music-library.json` with `file`, `credit` and `license_url`. Use `regions` to limit a track to markets such as `["US", "GB"]`. When a licensed track is trending, add `trend_url` and `trending_until` in YYYY-MM-DD format to prioritize it while the trend is current.

For music added during upload, enter a song in **Sound to add at upload** when editing a vertical draft. The studio renders a video-only MP4 and lists the suggested song in the draft. Download the video and add the song in the YouTube app's Shorts editor. These drafts use the mobile upload flow because the API accepts the finished file. [YouTube Shorts sound tools](https://support.google.com/youtube/answer/16215842)

### AI providers

Ollama is the default. Start it and set `COMPANY_MODEL` to an installed model. `qwen3:8b` is the default on a new setup. Use a smaller model on a lower-memory PC. Source-led editions can use verified facts and fixed treatments when AI is offline. New topics need a model.

For optional cloud copywriting, choose `COMPANY_AI_PROVIDER=openai` and set `ENABLE_CLOUD=1`, `OPENAI_API_KEY`, `OPENAI_MODEL` and `CLOUD_DRAFTS_PER_MONTH`. Monthly limits count attempted requests.

## Pop History and retention

On every third scheduled edition, FanSignal tries a Pop History episode when the format is a Short and an unused, sourced script has a credited photo. You can also queue an episode for approval from the dashboard. Analytics compares release day and the first seven Pacific reporting days for Pop History and other Shorts. YouTube reports may take several days to arrive.

Enable the **YouTube Analytics API** for the same Google Cloud project as your YouTube OAuth client. If the current token lacks permission, authorize the read-only Analytics scope and set the resulting refresh token as `YOUTUBE_ANALYTICS_REFRESH_TOKEN` in the local environment. The publishing token stays in place. [YouTube Analytics authorization](https://developers.google.com/youtube/reporting/guides/authorization)

## Paperclip Product team

Run this from the feature checkout with the same `STUDIO_DATA` and Paperclip connection as your studio. Use a separate clone of the private GitHub repo for the Product workspace.

```powershell
python -m studio.product provision --workspace C:\path\to\product-checkout
```

The Product project has a lead, an engineer, a retention review ticket, and a long-form pilot backlog item. The studio updates the retention review issue as reports arrive. Run `python -m studio.product sync-evidence` against the studio data to refresh the issue on demand. The team can use the ticket to compare formats and recommend a pilot topic.

The agents start paused. Before assigning an engineer a ticket, test its Codex login and isolated worktree in Paperclip. Set `PRODUCT_GITHUB_TOKEN` to a repo-scoped credential with Contents and Pull requests write access in the agent’s isolated GitHub environment. Restrict direct pushes to `main` in GitHub. Configure network access for the agent and verify it on a test issue before resuming development. Its issue worktree uses a `codex/product-*` branch. From that branch, `python -m studio.product submit --title "Feature name"` pushes the branch and opens a draft pull request against `main`. The reviewer controls merge and deployment. [Paperclip GitHub workflow](https://github.com/paperclipai/paperclip-docs/blob/main/docs/how-to/connect-agent-to-github.md)

## Connect publishing accounts

Publishing begins after you enable distribution and provide credentials for at least one destination. The pause button stops new work from being claimed. Existing in-flight work can finish.

### YouTube

Follow the [YouTube credentials guide](docs/youtube-credentials.md) to create your Google OAuth client, generate a refresh token, and verify which channel FanSignal will upload to.

When YouTube reports that the channel has reached its daily upload limit, pending YouTube deliveries stay queued and resume after a 24-hour pause. Research and draft preparation continue.

### Instagram

Use a Creator or Business account and an Instagram Login access token with the basic and content-publishing permissions. Set `INSTAGRAM_USER_ID`, `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_API_VERSION`. Provide an HTTPS reverse proxy for **only** `/published-media/`, preserve the path and query string, and set its origin in `INSTAGRAM_PUBLIC_MEDIA_BASE`. Set a random `INSTAGRAM_MEDIA_SECRET` of at least 32 characters. Meta fetches the JPEG or MP4 from the signed route. An insights permission is required for view metrics when Meta enforces it. [Meta content publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)

Enable `ENABLE_PUBLISHING=1` and restart the studio when setup is complete. Verify the first delivery on each platform.

## Verification

```powershell
python -m unittest discover -s tests -v
node --check web/studio.js
```

The tests cover authenticated agent callbacks, two-hour slot deduplication, French output, the approval handoff, YouTube upload-limit pauses, publishing queue idempotency and actual FFmpeg media rendering. Test deliveries use mocked social APIs. Open `/docs` on the studio server for the API reference.
