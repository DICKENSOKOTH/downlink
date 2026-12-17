# Downlink Documentation

## Architecture

```
Electron shell (electron/main.js)
  |- picks a free port, makes a random token, starts the engine
  |- opens http://127.0.0.1:<port> in a window with the token cookie
  `- tray, auto-updates, show-in-folder

Engine (backend/main.py)   FastAPI, listens on 127.0.0.1 only
  |- TokenGate: rejects requests without the token cookie
  |- jobs: in-memory job table, worker thread pool
  `- downloader.py: yt-dlp, ffmpeg, direct HTTP downloads

UI (frontend/)             static HTML, CSS and JavaScript served by the engine
```

Layers: the UI only displays and sends requests; the engine validates every input and owns all state; `downloader.py` is the only module that talks to yt-dlp, ffmpeg and remote sites.

## Download flow

1. The UI posts `/download` with the links and the chosen options.
2. The engine validates them, creates one job per link and returns the job ids.
3. A worker thread runs `downloader.download`, which picks a route:
   - direct file: streamed with `requests` into the downloads folder
   - YouTube: tries yt-dlp's default clients first, then each override in `YOUTUBE_CLIENTS`, moving on when a try returns no formats
   - YouTube links: a video link (including one with an automatic Mix) downloads that video only; a link with a real playlist (`list=PL...`) or a playlist page downloads every track
   - TikTok: tries each API host in `TIKTOK_API_HOSTS`
   - other sites: yt-dlp with its default extractors
4. yt-dlp writes to the downloads folder and runs ffmpeg for conversion, merging and remuxing.
5. The UI follows the job over `/ws/{job_id}`, and falls back to polling `/job/{job_id}`.

Job states: `queued` -> `downloading` -> `done` or `error`; `queued` and `downloading` can also move to `cancelled`. A job never leaves `done`, `error` or `cancelled`, and a late update cannot overwrite one of these.

## Output

- Video: `bestvideo+bestaudio` capped at the chosen height; 4K and 1440p merge to MKV, the rest to MP4.
- Audio: `FFmpegExtractAudio` with the chosen codec; MP3 at 320k; AAC and ALAC end in `.m4a`.
- Folders: `YouTube/` for single YouTube items, `TikTok/` for TikTok, `<playlist> - <artist>/` for playlists with files named `<index> - <title>`.
- File names are cut to 100 characters of title, and characters Windows cannot store are replaced with `-`.

## Configuration

All variables are optional except the token. See `.env.example`.

| Variable | Purpose | Default |
|----------|---------|---------|
| `DOWNLINK_TOKEN` | Per-launch secret; at least 32 characters | none, required |
| `DOWNLINK_PORT` | Engine port, used when started as an executable | none, required for the executable |
| `DOWNLINK_DOWNLOAD_DIR` | Downloads folder | `~/Downloads/Downlink` |
| `DOWNLINK_DATA_DIR` | Folder for cookies.txt | per-user application data |
| `DOWNLINK_JS_RUNTIME` | Node-compatible executable for yt-dlp | search `PATH` for `node` |
| `DOWNLINK_VERSION` | Version reported by `/health` | `dev` |
| `DOWNLINK_FRAGMENTS` | Fragments downloaded at once for segmented streams (1 to 16); an invalid value stops the engine at startup | `4` |
| `DOWNLINK_PROXY` | Proxy for yt-dlp and direct downloads | none |

## API

Every endpoint needs the token cookie `downlink_token`; without it the engine returns 403. There is no role model and no rate limit, because only the local app can reach the engine. Error bodies are `{"detail": "<message>"}`. Every HTTP response carries an `X-Request-ID` header; server errors (5xx) are logged with the same id, and the interface shows it in error messages.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | `{"status": "ok", "version": "<app version>", "ytdlp": "<yt-dlp version>", "can_update": <bool>}`; `can_update` is false in packaged builds |
| GET | `/storage` | Files in the downloads folder with sizes, disk usage and the folder path |
| DELETE | `/files/{path}` | Delete one file; removes its folder when empty |
| GET | `/preview?url=` | Title, thumbnail, duration, uploader and track count for a link |
| POST | `/download` | Start jobs |
| GET | `/job/{id}` | Job state |
| POST | `/job/{id}/cancel` | Cancel a queued or running job |
| WS | `/ws/{id}` | Job state every 0.4 s until it ends |
| POST | `/update-ytdlp` | Upgrade yt-dlp with pip; refused in packaged builds |
| POST | `/upload-cookies` | Replace cookies.txt |
| GET | `/cookies-status` | Whether cookies exist, how many, and whether YouTube is among them |

### POST /download

Request:

```json
{"url": "https://example.test/a, https://example.test/b", "mode": "video", "quality": "1080p", "audio_fmt": "mp3"}
```

- `url`: one or more http(s) links separated by commas.
- `mode`: `video` or `audio`. Default `video`.
- `quality`: `best`, `4k`, `1440p`, `1080p` or `720p`. Default `best`.
- `audio_fmt`: `mp3`, `flac`, `wav`, `opus`, `aac` or `alac`. Default `mp3`.

Response: `{"job_ids": ["<uuid>"], "count": 1}`

Errors: 400 for a missing or non-http(s) link (nothing starts if any link is bad); 403 without the token; 422 for an unsupported option.

### GET /job/{id}

Response fields: `status`, `title`, `percent`, `message`, `speed`, `track_info`, `log` (activity lines, at most 200), `files` (paths relative to the downloads folder), `type`. Errors: 404 for an unknown or expired job (jobs expire after 2 hours).

### POST /job/{id}/cancel

A queued job becomes `cancelled` at once and returns `{"status": "cancelled"}`. A running job returns `{"status": "cancelling"}`; it stops at its next progress update, unfinished `.part`, `.ytdl` and `.fNNN` files written by that job are deleted, and it then becomes `cancelled`. Errors: 404 for an unknown job; 409 when the job already ended.

### POST /upload-cookies

Request: the raw text of a Netscape-format `cookies.txt` as the body. Response: `{"status": "ok", "cookies": <count>, "has_youtube": <bool>, "message": "..."}`.

Errors: 400 if the body is empty, not UTF-8, lacks the `# Netscape HTTP Cookie File` header or has no cookie lines; 413 above 5 MB. A rejected upload leaves the existing file unchanged.

### DELETE /files/{path}

Errors: 400 when the path leaves the downloads folder; 404 when the file does not exist or is a folder; 500 when the file is locked.

## Activity log

Each line is `HH:MM:SS  [LEVEL] message` with a level of `[INFO]`, `[WARN]`, `[ERROR]`, `[OK]` or `[FAIL]`. The UI colors lines by level. Engine logs on the console use the same tags and carry job ids, never cookie contents.

## Security model

See [docs/adr/0001-local-only-engine.md](docs/adr/0001-local-only-engine.md). In short: loopback only, random port, per-launch token, no CORS, path containment for every file operation, file names from servers reduced to a safe last segment, cookies stored 0600.

## Packaging

`docs/BUILDING.md` covers the PyInstaller engine and the electron-builder installer. The installer's uninstall step offers to delete `Downloads/Downlink` and removes the app data folder.

## Known limitations

- yt-dlp is bundled in packaged builds and cannot be updated from the app. A weekly workflow releases a new version when yt-dlp changes, and the auto-updater delivers it.
- yt-dlp needs a JavaScript runtime for YouTube. Electron starts the engine with `ELECTRON_RUN_AS_NODE=1` and passes its own executable in `DOWNLINK_JS_RUNTIME`, so no Node.js install is needed. The solver scripts come from the bundled `yt-dlp-ejs` package, not from the network.
- History is kept in the app's local storage and is not shared between devices.
