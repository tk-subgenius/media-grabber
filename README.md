# Media Grabber

NiceGUI web app for downloading video/audio from links such as YouTube videos, playlists, and channels using `yt-dlp`.

## Features

- Two-page UI structure:
  - Home page for adding/managing sources and monitoring jobs
  - Settings page for global options and target-folder profile management
- Pre-configure a reusable list of target-folder profiles in Settings
  - each profile has a folder path and output type (`Audio + Video` or `Audio only`)
  - choose one profile as the default for newly added sources
  - when adding/editing a source on Home, select one profile from that list
- Add one or more sources (single videos, playlists, channels)
- Configure each source with:
  - selected target-folder profile
  - subtitle download toggle
  - subtitle language override
  - auto-sync interval and enable/disable state
- Audio-only sources support format selection (`mp3`, `m4a`, `wav`, `flac`, `opus`)
- Downloads subtitles as `.srt` and normalizes subtitle files to the same base name as the media file (for Plex-friendly naming)
- Global default subtitle language
- Background scheduler for automatic channel/playlist polling and downloading new uploads
- Persistent configuration in `data/config.json`
- Theme controls:
  - auto/light/dark mode (auto follows system preference)
  - configurable primary/accent colors
  - configurable font family and card radius
  - optional custom CSS

## Requirements

- Python 3.11+
- `ffmpeg` installed and available in `PATH` (required by `yt-dlp` for audio extraction and subtitle conversion)

### Install ffmpeg on macOS

```bash
brew install ffmpeg
```

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python run_app_with_certs.py
```

Then open the local URL shown in the terminal.

### Custom CA Certificates

- Put custom CA files in `certs/` (supported: `.pem`, `.crt`, `.cer`).
- The launcher script builds a combined bundle at `data/certs/trusted-ca-bundle.pem`.
- It exports `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, and `CURL_CA_BUNDLE` so `yt-dlp` and other Python HTTP clients trust both default roots and your custom CAs.

## Docker

Build image:

```bash
docker build -t media-grabber .
```

Run container:

```bash
docker run --rm -p 8080:8080 -v "$(pwd)/data:/app/data" media-grabber
```

Notes:

- The container entrypoint uses `run_app_with_certs.py`, so custom certs in `/app/certs` are merged into the trusted CA bundle automatically.
- `data/` is mounted to persist app configuration and generated CA bundle across restarts.

## Notes

- Duplicate downloads are skipped using a per-source `yt-dlp` archive file in each target folder.
- For channel auto-downloads, enable `Auto-sync` on the source and keep global scheduler enabled.
- If subtitles are unavailable for the requested language, `yt-dlp` may skip subtitle output for that video.
# media-grabber
