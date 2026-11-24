# YouTube credentials for FanSignal

FanSignal uses a Google OAuth client ID, client secret, and refresh token to upload to your YouTube channel and read its details. Create all three under the same Google Cloud OAuth client.

## 1. Enable the API and set up consent

1. In [Google Cloud Console](https://console.cloud.google.com/), create or select a project.
2. In the [API Library](https://console.cloud.google.com/apis/library/youtube.googleapis.com), enable **YouTube Data API v3** for that project.
3. Open [Google Auth Platform](https://console.cloud.google.com/auth/overview) and configure the app name and contact details under **Branding**.
4. Select your audience under **Audience**. For a personal Google account using an **External** app in **Testing**, add the Google account that manages the intended YouTube channel as a test user.
5. In **Data Access**, add the two YouTube scopes below. [YouTube OAuth documentation](https://developers.google.com/youtube/data/guides/authentication)

```text
https://www.googleapis.com/auth/youtube.upload
https://www.googleapis.com/auth/youtube.readonly
```

## 2. Create the OAuth client

1. In [Google Auth Platform → Clients](https://console.cloud.google.com/auth/clients), choose **Create client** and select **Web application**.
2. Under **Authorized redirect URIs**, add the following exact URI without a trailing slash.

   ```text
   https://developers.google.com/oauthplayground
   ```

3. Create the client and keep its **Client ID** and **Client secret** available for the next step. [Google OAuth Playground setup](https://developers.google.com/admob/api/v1/how-tos/playground)

## 3. Get a refresh token

1. Open [Google OAuth 2.0 Playground](https://developers.google.com/oauthplayground/).
2. Open the gear menu and choose **Server-side** for the OAuth flow and **Offline** for access type. Choose **Consent Screen** for the authorization prompt.
3. Turn on **Use your own OAuth credentials**. Enter the client ID and client secret in their named fields, then close the gear menu.
4. In **Step 1**, expand **YouTube Data API v3** and select the `youtube.upload` and `youtube.readonly` scopes shown above. The scope field takes permission URLs. The client ID belongs in the gear menu.
5. Click **Authorize APIs**. Choose the Google account and YouTube channel you intend to connect. Review the permissions and approve access for your own Cloud project.
6. In **Step 2**, click **Exchange authorization code for tokens**. Copy the **Refresh token** into your local `.env`. FanSignal requests fresh access tokens as needed.

## 4. Configure FanSignal

Create `.env` from `.env.example` if you haven't already. Edit the existing keys so there is one entry per setting.

```dotenv
YOUTUBE_CLIENT_ID=your_google_oauth_client_id
YOUTUBE_CLIENT_SECRET=your_google_oauth_client_secret
YOUTUBE_REFRESH_TOKEN=your_google_oauth_refresh_token
YOUTUBE_MADE_FOR_KIDS=0
YOUTUBE_PRIVACY=private
ENABLE_PUBLISHING=0
```

- Set `YOUTUBE_MADE_FOR_KIDS` to `1` for content designated as made for kids or `0` otherwise.
- Use `private` for an initial upload test. Set `YOUTUBE_PRIVACY=public` when you're ready for public uploads.
- Keep the actual credentials in the ignored `.env`. Commit `.env.example` with placeholders. Keep downloaded OAuth client JSON files out of Git.
- The optional `YOUTUBE_RESEARCH_KEY` is a separate API key for regional research. OAuth credentials are enough to connect publishing.

## 5. Verify the channel, then enable publishing

From the repository root, run this with the Python environment that has the project dependencies installed. It prints channel names and IDs without printing credentials or uploading a video.

```powershell
@'
import httpx
from studio.publishing import google_headers

with httpx.Client(timeout=15) as client:
    response = client.get(
        "https://www.googleapis.com/youtube/v3/channels",
        headers=google_headers(client),
        params={"part": "id,snippet", "mine": "true"},
    )
    response.raise_for_status()
    for channel in response.json()["items"]:
        print(channel["snippet"]["title"], channel["id"])
'@ | python -
```

Confirm the result matches your intended channel. Set `ENABLE_PUBLISHING=1` and restart FanSignal when you're ready for queued uploads. Check the first delivery's visibility on YouTube. [Channel lookup API](https://developers.google.com/youtube/data/reference/rest/v3/channels/list)

## Troubleshooting

| Error | What to check |
| --- | --- |
| `invalid_scope` | Select the two YouTube scopes in Step 1. Put the OAuth client ID in the gear menu. |
| `redirect_uri_mismatch` | Check that the credential is a **Web application** client and its redirect URI matches the exact value in Step 2 of this guide. |
| `access_denied` | With an External app in Testing, add the channel manager's Google account as a test user. |
| `invalid_grant` or `unauthorized_client` | Generate a fresh refresh token with **Use your own OAuth credentials** enabled. Verify that the client ID, client secret, and refresh token come from that same client. External apps in Testing receive a seven-day refresh token for these scopes. [Google OAuth token expiration](https://developers.google.com/identity/protocols/oauth2#expiration) |
| Channel name or ID is unexpected | Repeat authorization with the Google account and Brand Account channel that should receive the uploads. Verify the channel again before enabling publishing. |
| `uploadLimitExceeded` | YouTube's channel limit applies across desktop, mobile, and API uploads. FanSignal defers queued YouTube uploads so it can retry after 24 hours. [YouTube upload errors](https://support.google.com/youtube/answer/10383400) |
