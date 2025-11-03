# YouTube Bulk Uploader (Python)

Resumable, retrying, playlist-aware bulk uploads to YouTube from a local folder. Works cross-platform with OAuth2 (saved/refreshable tokens).

## Features
- Resumable uploads with progress bar and exponential backoff
- Titles from filenames, templated descriptions, tags & category
- Optional scheduling (set a publish date/time)
- Optional thumbnails (auto-picked by matching filename stem)
- Optional add-to-playlist (find or create)
- Skips previously uploaded files via `uploaded.jsonl` log

---

## Quick Start

```bash
# 1) Create & activate a virtualenv
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

# 2) Install deps
pip install -r requirements.txt

# 3) Prepare folders & secrets
mkdir videos
# Put your MP4s into ./videos
# Save your OAuth client as client_secret.json in repo root

# 4) Run
python youtube_bulk_upload.py
```

On first run your browser opens for Google sign-in and consent. A `yt_token.json` will be created for future runs.

---

## Google Cloud Setup (one-time)

1. Go to **Google Cloud Console → APIs & Services**.
2. **Create a project** (or reuse one).
3. **OAuth consent screen**:

   * User type: **External**
   * Fill App name, support email, developer contact.
   * Add your Google account under **Test users**.
   * Save.
4. **Enable APIs**: Enable **YouTube Data API v3** for the project.
5. **Credentials → Create credentials → OAuth client ID → Desktop app**.
6. Download the JSON and save it as `client_secret.json` in the repo root.

> **Testing mode note:** In Testing, refresh tokens expire in ~7 days. For long-lived use, move the app to **In production** (may require verification for YouTube scopes).

---

## Configuration

Open `youtube_bulk_upload.py` and adjust these values near the top:

* `UPLOAD_DIR`: folder to upload from (default: `videos`)
* `THUMB_DIR`: where matching thumbnails live (default: same as `UPLOAD_DIR`)
* `VIDEO_EXTS`: allowed extensions
* `DEFAULT_CATEGORY_ID`: YouTube category (e.g., `24` for Entertainment)
* `DEFAULT_TAGS`: list of tags
* `DEFAULT_DESCRIPTION_TEMPLATE`: description template (supports `{title}`)
* `MADE_FOR_KIDS`: COPPA flag (`True`/`False`)
* `DEFAULT_PRIVACY`: `"private"`, `"public"`, or `"unlisted"`
* `PUBLISH_AT_ISO`: ISO date when scheduling (requires `DEFAULT_PRIVACY="private"`)

  * Example: `2025-11-04T18:00:00+05:30`
* `PLAYLIST_ID`: known playlist id (optional)
* `PLAYLIST_TITLE`: name to find/create (optional)
* `CREATE_PLAYLIST_IF_MISSING`: `True`/`False`
* `CHUNK_BYTES`, `MAX_RETRIES`: upload tuning
* `STATE_FILE`: upload log file path
* `CLIENT_SECRET_FILE`, `TOKEN_FILE`: OAuth files

**Scheduling tip:** YouTube only accepts `status.publishAt` when `privacyStatus="private"`. Leave `DEFAULT_PRIVACY="private"` if you set `PUBLISH_AT_ISO`.

**Thumbnails:** Place `My Video.jpg` (or `.png`) alongside `My Video.mp4`; it will be picked automatically.

**Playlists:** Set `PLAYLIST_ID` directly, or provide `PLAYLIST_TITLE` and leave `CREATE_PLAYLIST_IF_MISSING=True`.

**Resume/skip:** The script writes `uploaded.jsonl` with `{ path, videoId }`. If you move files or want to re-upload, delete the relevant line or the file.

---

## Quotas

* Each `videos.insert` costs **~1600** quota units. Default daily quota is often **10,000**. Plan your batches accordingly in the Google Cloud Console.

---

## Troubleshooting

* **“Access blocked: app hasn’t completed verification”**
  Add your Google account under **OAuth consent screen → Test users**. Make sure you’re signing in with that account. Delete `yt_token.json` to re-consent.

* **`youtu  eSignupRequired`**
  The authorized Google account must have an existing YouTube channel (visit YouTube once and complete channel setup).

* **Token errors / stuck consent**
  Delete `yt_token.json` and run again.

* **Schedule parse error**
  Provide a full ISO timestamp with timezone (e.g., `+05:30`) or install `python-dateutil`.

---

## Safety & Legal

Only upload content you own or have rights to distribute. YouTube may block videos for copyright or policy violations.

---

## Contributing

PRs welcome! Please avoid committing secrets or media files.