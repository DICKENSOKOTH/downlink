# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.0.0] - 2026-12-16

The hosted web app is replaced by a desktop app: an Electron shell that runs a local download engine.

### Added

- Electron desktop shell with a tray icon, hide-on-close, installer (NSIS) and automatic updates from GitHub releases.
- Per-launch token: Electron generates a random token, stores it as an httpOnly, SameSite=Strict cookie in its own session and passes it to the engine. The engine rejects every HTTP and WebSocket request without it, and refuses to start with a token shorter than 32 characters.
- Free random port chosen at each launch; the engine binds to `127.0.0.1` only.
- JavaScript runtime for YouTube from Electron itself (`ELECTRON_RUN_AS_NODE`), so users do not install Node.js, and the solver scripts from the bundled `yt-dlp-ejs` package.
- Bundled ffmpeg through `imageio-ffmpeg`, with the executable located at startup and passed to yt-dlp. The bundled copy is always preferred; `PATH` is used only if it is missing.
- Show in folder action in the Files view, with the path checked to stay inside the downloads folder.
- Open folder action on the download-complete toast.
- Per-job activity log counters, so parallel downloads no longer skip or repeat lines.
- Activity log levels `[INFO]`, `[WARN]`, `[ERROR]`, `[OK]` and `[FAIL]`, colored by level in the interface.
- Linux AppImage build, and a release workflow that builds the Windows installer and the Linux AppImage on GitHub with Node.js 26 and actions pinned to commit hashes.
- `npm run clean`; every build script now cleans first so an old engine cannot be packaged.
- `backend/requirements.txt` and `backend/requirements-dev.txt`.
- `.env.example` and `docs/BUILDING.md`.
- `docs/adr/0001-local-only-engine.md`, the threat model and decision for the local engine.
- Cancel button for queued and running downloads (`POST /job/{id}/cancel`); a cancelled download deletes its unfinished files. Retry for failed and cancelled downloads, and Open for finished ones.
- Link preview as soon as a link is pasted, and a paste shortcut: Ctrl+V anywhere on the Downloads page fills the link field.
- `X-Request-ID` on every engine response, shown in error messages.
- Optional support link: set `supportUrl` (an https address) in `electron/app-config.json` to show a Buy me a coffee button. It opens the page in the system browser; Downlink never handles payments. See `docs/adr/0002-support-link.md`.
- Weekly workflow that pins the newest stable yt-dlp, raises the patch version, tests, tags and starts a release, so installed apps receive yt-dlp updates through the auto-updater. yt-dlp is now pinned in `backend/requirements.txt`. See `docs/adr/0003-automatic-ytdlp-releases.md`.
- Smoke test in the release workflow: the built engine must start, answer `/health` only with the token, report its yt-dlp version and use its own ffmpeg.
- `tests/` with 217 pytest tests covering the token gate, validation, job states, cancellation, request ids, path containment, cookie upload, the yt-dlp update guard, the weekly version bump, the smoke test checks and the download helpers.
- `CHANGELOG.md`.

### Changed

- Breaking: the proxy variable is now `DOWNLINK_PROXY`, and the history key in local storage is `downlink_history`.
- Breaking: every request needs the token cookie. Programs other than the Downlink window can no longer call the engine.
- Breaking: downloads go straight to `Downloads/Downlink` (override with `DOWNLINK_DOWNLOAD_DIR`) and are no longer streamed to the browser.
- Breaking: `cookies.txt` moved to the per-user data folder (`%APPDATA%\Downlink` on Windows) and is saved without a `.bak` copy. Upload it again in Settings.
- Breaking: `mode`, `quality` and `audio_fmt` are validated against fixed value sets on `/download`. Unsupported values return 422 instead of silently falling back to a default.
- Force UTF-8 on the engine's standard streams and start it with `PYTHONUTF8=1`, so non-ASCII video titles no longer crash a download on Windows.
- Remove the Google Fonts links; the interface loads nothing from third-party servers.
- Stop fetching yt-dlp solver scripts from GitHub on first use (`remote_components`).
- Replace non-ASCII characters with ASCII in code, interface text, logs and documentation.
- Reject a cookie upload that is empty, not UTF-8, missing the Netscape header or without cookie lines, and write accepted files atomically with owner-only permissions.
- Treat an empty `cookies.txt` as absent.
- Replace `print` with `logging`; every message carries a level tag.
- Replace bare and empty `except` and `catch` blocks with specific exceptions that log or handle the error.
- Replace `@app.on_event("startup")` with a lifespan handler that cancels background tasks on shutdown.
- Replace `asyncio.get_event_loop()` with `asyncio.get_running_loop()`.
- Remove banner and section comments from Python, JavaScript, CSS and HTML; reduce remaining comments to one line.
- Replace the app, tray and installer icons and the sidebar logo with the Lucide `satellite-dish` glyph on a dark tile; the source is `electron/icons/icon.svg`.
- Redesign the interface with a design system: spacing and type scales, light, dark and system themes, one accent color, one icon sprite of official Lucide icons, keyboard focus states, a confirm dialog instead of the browser prompt, and a single download list that replaces the Download, Queue and Recent views. Pages are Downloads, Library and Settings. Green and red appear only for success and failure.
- Update controls appear only when the engine can update itself; packaged builds hide them. `/health` reports `ytdlp` and `can_update`, and Settings shows an About card.
- Rewrite README and DOCUMENTATION for the desktop app.
- Ship the engine as a folder instead of a single self-extracting file, and turn off UPX compression. Startup is about twice as fast (0.68 s against 1.49 s on Linux, more on Windows where antivirus scanned the files unpacked on every launch), and UPX-packed programs are flagged by antivirus more often.
- Download up to four fragments at once for segmented streams (HLS and DASH). A test HLS stream dropped from 26.4 s to 3.8 s; single-file YouTube formats are unchanged. Set `DOWNLINK_FRAGMENTS` (1 to 16) to change it; an invalid value stops the engine at startup.
- Check the engine every 100 ms at startup instead of every 500 ms.

### Removed

- Hosted deployment: `render.yaml`, `/stream-download`, `/waiting`, `/serve`, `/serve-job`, `/download-queue`, zip streaming, the per-IP rate limit and the CORS middleware. The engine is no longer reachable from other machines, so they are not needed.
- Presets and scheduled downloads (`/schedule`, `/scheduled`), which the desktop interface did not carry over.
- `GET /files`; the interface lists files with `GET /storage`.
- Network access card and the LAN address display.
- `DOCUMENTATION.pdf`, which described the hosted app.
- `backend/cookies.txt` from version control.
- The Electron `will-download` handler and the `check-update` and `get-downloads-dir` IPC calls.
- Unused dependencies `beautifulsoup4` and `python-multipart`.

### Fixed

- YouTube downloads failed with "Only images are available" and "Requested format is not available". The engine forced the `web` client, which returns no formats, and never tried another when yt-dlp returned nothing. It now tries yt-dlp's default clients first and falls back to `mweb`, `android_vr` and `tv`.
- A YouTube video link with an automatic Mix attached (`list=RD...`) queued hundreds of unrelated tracks; it now downloads the one video. Real playlist links are unchanged.
- The playlist preview showed one track instead of the real count.
- A failed download logged `[OK] Download complete: 0 file(s)` before the failure.
- An error text containing a word like "both" was reported as a bot check.
- The updater no longer shows a warning when no release is published yet.
- The packaged app looked for `downlink-backend.exe` on every system; it now uses the right engine file per platform.
- Conversions and merges failed on machines without ffmpeg because it was not bundled; the packaged engine now includes it.
- Uploaded cookies were never used by the packaged app: they were written to the app data folder but read from beside the executable.
- The engine did not start with the packaged host setting `http://localhost:8080`; it now binds to `127.0.0.1` on the chosen port.
- The Files-tab Save link deleted the file after streaming it while Electron saved to the same path, which could remove the user's download.
- The update button launched a second copy of the packaged engine through `pip`; packaged builds now refuse it.
- A server-supplied `Content-Disposition` file name could write outside the downloads folder; only the last path segment is used.
- Opening the downloads folder once per file instead of once per finished job.
- Log ffmpeg errors on merge and audio conversion. The exit code was read before the process was waited on, so the error branch never ran.
- Treat a sibling folder such as `Downlink2` as outside the download folder. The old `startswith` path check accepted it.
- A download that wrote no file was reported as complete. YouTube now tries the next client in that case, and any other link is reported as failed with a message to open the activity log. A file that already exists still counts as saved.

### Security

- Bind to loopback with a per-launch token and no CORS; see `docs/adr/0001-local-only-engine.md`. The engine previously listened on all interfaces without authentication.
- Remove `webSecurity: false` from the Electron window; restrict navigation to the app origin and open only `https:` links in the system browser.
- Replace inline `onclick` handlers in the Files list with `data-*` attributes and delegated listeners. A crafted file name could break out of the handler string (stored XSS).
- Guard spreadsheet formula injection in the history CSV export.
- Resolve client-supplied file paths with `commonpath` on `DELETE /files`.
- Stop returning raw exception text to the interface.
- Untrack `backend/cookies.txt` and fix the `.gitignore` entry (`cokies.txt` to `cookies.txt`). The file held live browser session cookies and remains in git history from 2026-03-31 to 2026-08-13. Rotate those sessions and purge the file from history.

## [1.3.1] - 2026-11-03

### Added

- MIT License.

### Removed

- Section-header comments from `frontend/js/app.js`.
- Stray scratch file `txt` from the repository root.

## [1.3.0] - 2026-08-13

### Added

- `GET /download-queue`: one tab that tracks every job from a request. It saves files automatically on desktop and shows a Tap to Save button on mobile.
- The frontend opens a single tab for any number of pasted URLs.
- `imageio-ffmpeg` as a fallback ffmpeg binary when none is on `PATH`.

### Changed

- Resolve `cookies.txt` from the backend folder for stream extraction.
- Put the `tv_embedded` YouTube client first in both client lists, with and without cookies.
- Replace the pinned requirements with unpinned `fastapi`, `uvicorn[standard]`, `yt-dlp[default]`, `requests`, `beautifulsoup4`, `python-multipart` and `imageio-ffmpeg`.
- Update audio handling and URL type detection in the backend.
- Refresh `cookies.txt`.

## [1.2.0] - 2026-07-19

### Added

- Deployment to Render with `render.yaml`, installing ffmpeg at build time.
- `GET /stream-download`: streams a single audio or video file with no disk writes. It extracts the CDN URL with the yt-dlp API and uses ffmpeg to convert or merge, or proxies the stream directly.
- `GET /waiting/{job_id}`: self-polling page for playlist and album jobs.
- `GET /serve-job/{job_id}`: streams finished job files to the browser, zips multiple files, and deletes them from the server.
- `GET /serve/{filepath}`: manual Save link for the Files tab.
- Cookie support for YouTube on datacenter IPs.

### Changed

- Raise the per-IP rate limit from 10 to 50 requests per hour.
- Rework the dependency set several times to resolve yt-dlp and curl_cffi conflicts, including gunicorn and a nightly yt-dlp build. The gunicorn start command was replaced by uvicorn.
- Point the frontend at a separate Render backend by rewriting relative API calls. This was removed again before the release.
- Update the frontend for the new API.

### Fixed

- Import path for the downloader module in `main.py`, across several commits.
- Duplicate event listener registration in `frontend/js/app.js`.

## [1.1.0] - 2026-04-06

### Added

- `DOCUMENTATION.md` and `DOCUMENTATION.pdf` describing the codebase.
- Download presets saved in the browser, with save, load and delete.
- Desktop notifications when a download finishes or fails.
- URL preview panel backed by `GET /preview`.
- Scheduled downloads: `POST /schedule`, `GET /scheduled`, `DELETE /scheduled/{sched_id}`, and a background scheduler.
- `POST /update-ytdlp` and a daily automatic yt-dlp update.
- `GET /storage` with disk usage, and a Files view with search, Save and Delete.
- `DELETE /files/{filename}`, including files in subfolders, with a path containment check.
- History export as CSV or JSON.
- "Track X of Y" progress for playlists and albums.
- Playlist folders named from title and artist, and separate YouTube and TikTok folders.
- `music.youtube.com` as a supported video domain.
- Separate YouTube client lists for use with and without cookies.

### Changed

- Restructure `downloader.py` and `main.py`.
- Rework the frontend layout and `app.js`.

### Fixed

- Output path handling for audio downloads.
- Postprocessor hook status tracking for YouTube downloads.
- Indentation and formatting in the downloader and `index.html`.

## [1.0.0] - 2026-03-31

### Added

- FastAPI backend: `POST /download`, `GET /job/{job_id}`, WebSocket `/ws/{job_id}`, `GET /health` and `GET /files`.
- Per-IP rate limit of 10 downloads per hour, returning HTTP 429.
- Download engine that detects direct files, known video domains and streaming URLs, and probes unknown URLs with an HTTP request.
- yt-dlp downloads for YouTube, TikTok (rotating API hosts) and other video sites, and direct file downloads.
- Video quality options: best, 4K, 1440p, 1080p and 720p.
- Audio formats: MP3, FLAC, WAV, Opus, AAC and ALAC.
- Playlist and album downloads, and multiple comma-separated URLs in one request.
- Retry settings with backoff for files and fragments.
- YouTube client fallback list.
- Optional `cookies.txt` support.
- Single-page frontend with Download, Queue and Files views.
- README with setup and usage.

### Fixed

- Output template formatting for audio and video downloads.
- YouTube client name typo.
- WebSocket error handling.

[Unreleased]: https://github.com/DICKENSOKOTH/downlink/compare/v2.0.0...HEAD
[2.0.0]: https://github.com/DICKENSOKOTH/downlink/compare/v1.3.1...v2.0.0
[1.3.1]: https://github.com/DICKENSOKOTH/downlink/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/DICKENSOKOTH/downlink/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/DICKENSOKOTH/downlink/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/DICKENSOKOTH/downlink/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/DICKENSOKOTH/downlink/releases/tag/v1.0.0
