#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import json
import time
import math
import mimetypes
from pathlib import Path

from tqdm import tqdm

# optional dateutil; fallback to stdlib ISO parser if missing
try:
    from dateutil import parser as dateparser
except Exception:
    dateparser = None
from datetime import datetime, timezone

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow


# --------- Config (edit in README) ---------
UPLOAD_DIR = Path("videos")
THUMB_DIR = UPLOAD_DIR
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".m4v", ".webm", ".avi"}

DEFAULT_CATEGORY_ID = "24"
DEFAULT_TAGS = ["TAG1", "TAG2", "TAG3", "TAG4"]
DEFAULT_DESCRIPTION_TEMPLATE = "Episode: {title}\n\nUploaded automatically.\n"
MADE_FOR_KIDS = False

DEFAULT_PRIVACY = "private"  # "private" | "public" | "unlisted"
PUBLISH_AT_ISO = None  # e.g. "2025-11-04T18:00:00+05:30"

PLAYLIST_ID = ""  # set if known
PLAYLIST_TITLE = ""  # or name to find/create
CREATE_PLAYLIST_IF_MISSING = True

CHUNK_BYTES = 8 * 1024 * 1024
MAX_RETRIES = 8
STATE_FILE = Path("uploaded.jsonl")

CLIENT_SECRET_FILE = Path("client_secret.json")
TOKEN_FILE = Path("yt_token.json")

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
]
# -------------------------------------------


def natural_key(s: str):
    import re

    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def discover_videos(folder: Path):
    files = [
        p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS
    ]
    files.sort(key=lambda p: natural_key(p.name))
    return files


def load_state():
    seen = {}
    if STATE_FILE.exists():
        with STATE_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                try:
                    obj = json.loads(line)
                    seen[obj["path"]] = obj.get("videoId")
                except Exception:
                    pass
    return seen


def append_state(path: Path, video_id: str):
    with STATE_FILE.open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                {"path": str(path), "videoId": video_id, "ts": time.time()},
                ensure_ascii=False,
            )
            + "\n"
        )


def get_credentials():
    if not CLIENT_SECRET_FILE.exists():
        sys.exit("client_secret.json not found.")

    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception:
                creds = None
        if not creds:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CLIENT_SECRET_FILE), SCOPES
            )
            creds = flow.run_local_server(port=0)
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds


def build_service(creds):
    return build("youtube", "v3", credentials=creds, static_discovery=False)


def is_retriable_http_error(e: HttpError) -> bool:
    if e.resp is None:
        return False
    status = int(e.resp.status)
    return status in (500, 502, 503, 504) or status == 403


def backoff_sleep(attempt: int):
    delay = (2**attempt) + (0.5 * (1 + math.sin(time.time())))
    time.sleep(max(1.0, min(delay, 60.0)))


def schedule_iso_or_none(iso_str: str | None):
    if not iso_str:
        return None
    if dateparser:
        dt = dateparser.parse(iso_str)
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return dt.isoformat()
    try:
        dt = datetime.fromisoformat(iso_str)
    except Exception:
        raise SystemExit(
            f"Bad PUBLISH_AT_ISO format: {iso_str}. "
            "Either include a timezone offset (e.g. 2025-11-04T18:00:00+05:30) or install python-dateutil."
        )
    if dt.tzinfo is None:
        raise SystemExit(
            "PUBLISH_AT_ISO must include a timezone offset when python-dateutil is not installed."
        )
    return dt.isoformat()


def find_or_create_playlist(youtube, title: str):
    page_token = None
    while True:
        resp = (
            youtube.playlists()
            .list(part="id,snippet", mine=True, maxResults=50, pageToken=page_token)
            .execute()
        )
        for item in resp.get("items", []):
            if item["snippet"]["title"] == title:
                return item["id"]
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    if not CREATE_PLAYLIST_IF_MISSING:
        return None
    new = (
        youtube.playlists()
        .insert(
            part="snippet,status",
            body={"snippet": {"title": title}, "status": {"privacyStatus": "public"}},
        )
        .execute()
    )
    return new["id"]


def add_video_to_playlist(youtube, playlist_id: str, video_id: str):
    youtube.playlistItems().insert(
        part="snippet",
        body={
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
        },
    ).execute()


def set_thumbnail_if_present(youtube, video_id: str, stem: str):
    for ext in (".jpg", ".jpeg", ".png"):
        candidate = THUMB_DIR / f"{stem}{ext}"
        if candidate.exists():
            media = MediaFileUpload(
                str(candidate), mimetype=mimetypes.guess_type(candidate.name)[0]
            )
            youtube.thumbnails().set(videoId=video_id, media_body=media).execute()
            return True
    return False


def upload_one(youtube, video_path: Path, privacy: str, publish_at_iso: str | None):
    title = video_path.stem
    description = DEFAULT_DESCRIPTION_TEMPLATE.format(title=title)

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": DEFAULT_CATEGORY_ID,
            "tags": DEFAULT_TAGS,
            "defaultLanguage": "en",
            "defaultAudioLanguage": "hi",
        },
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": MADE_FOR_KIDS},
    }
    if publish_at_iso and privacy == "private":
        body["status"]["publishAt"] = publish_at_iso

    mime = mimetypes.guess_type(video_path.name)[0] or "video/*"
    media = MediaFileUpload(
        str(video_path), mimetype=mime, chunksize=CHUNK_BYTES, resumable=True
    )

    request = youtube.videos().insert(
        part="snippet,status", body=body, media_body=media
    )

    file_size = video_path.stat().st_size
    pbar = tqdm(
        total=file_size,
        unit="B",
        unit_scale=True,
        desc=video_path.name,
        ascii=True,
        ncols=80,
    )

    response = None
    attempt = 0
    last_progress = 0

    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                progress_bytes = int(
                    getattr(status, "resumable_progress", 0) or status.progress()
                )
                pbar.update(progress_bytes - last_progress)
                last_progress = progress_bytes
        except HttpError as e:
            if is_retriable_http_error(e) and attempt < MAX_RETRIES:
                attempt += 1
                print(
                    f"\nTransient HTTP {e.resp.status}. Retrying {attempt}/{MAX_RETRIES}…"
                )
                backoff_sleep(attempt)
                continue
            pbar.close()
            raise
        except Exception as e:
            if attempt < MAX_RETRIES:
                attempt += 1
                print(f"\nTransient error: {e}. Retrying {attempt}/{MAX_RETRIES}…")
                backoff_sleep(attempt)
                continue
            pbar.close()
            raise

    if last_progress < file_size:
        pbar.update(file_size - last_progress)
    pbar.close()

    return response.get("id")


def main():
    print("YouTube bulk uploader")
    if not UPLOAD_DIR.exists():
        sys.exit(f"Folder not found: {UPLOAD_DIR}")

    creds = get_credentials()
    yt = build_service(creds)

    playlist_id = PLAYLIST_ID
    if not playlist_id and PLAYLIST_TITLE:
        try:
            playlist_id = find_or_create_playlist(yt, PLAYLIST_TITLE)
            if playlist_id:
                print(f"Using playlist: {playlist_id}")
        except HttpError as e:
            print(f"Playlist error: {e}")

    files = discover_videos(UPLOAD_DIR)
    if not files:
        sys.exit("No video files found.")

    already = load_state()
    print(
        f"Found {len(files)} files. Skipping {sum(1 for f in files if str(f) in already)} already logged."
    )

    publish_at = schedule_iso_or_none(PUBLISH_AT_ISO)

    uploaded_count = 0
    for idx, path in enumerate(files, 1):
        if str(path) in already:
            print(f"Skip: {path.name}")
            continue
        try:
            print(f"[{idx}/{len(files)}] Uploading: {path.name}")
            vid = upload_one(yt, path, DEFAULT_PRIVACY, publish_at)
            print(f"Uploaded: https://youtu.be/{vid}")
            append_state(path, vid)
            uploaded_count += 1

            if set_thumbnail_if_present(yt, vid, path.stem):
                print("  Thumbnail set.")
            if playlist_id:
                try:
                    add_video_to_playlist(yt, playlist_id, vid)
                    print("  Added to playlist.")
                except HttpError as e:
                    print(f"  Playlist add error: {e}")

        except HttpError as e:
            print(f"Upload failed for {path.name}: {e}")
        except KeyboardInterrupt:
            print("\nInterrupted.")
            break
        except Exception as e:
            print(f"Unexpected error for {path.name}: {e}")

    print(f"Done. Uploaded {uploaded_count} new video(s).")


if __name__ == "__main__":
    main()
