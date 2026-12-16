# Downlink

Download video, audio and files from YouTube, TikTok, Vimeo and more than 1000 other sites. Downlink is a desktop app: it runs on your own computer and saves files to `Downloads/Downlink`.

Downlink was previously called Fetchr.

## Features

- Video in best, 4K, 1440p, 1080p and 720p. 4K and 1440p are saved as MKV; the rest as MP4.
- Audio as MP3 (320k), FLAC, WAV, Opus, AAC or ALAC.
- Playlists and albums go to their own folder, numbered by track.
- Several links at once, separated by commas.
- Link preview, live progress, activity log, download history with CSV and JSON export.
- Files view with search, show in folder and delete.
- YouTube cookies upload for age-restricted and private videos.
- yt-dlp update button, desktop notifications, tray icon and automatic app updates.

## Install

Download the installer for your system from the releases page: `Downlink-Setup-<version>.exe` for Windows or `Downlink-<version>.AppImage` for Linux. Nothing else is needed: Python, ffmpeg and the JavaScript runtime that YouTube needs are all inside the app, and downloads work offline of any other service.

## Run from source

Requires Node.js 18 or newer and Python 3.10 or newer.

```
npm install
pip install -r backend/requirements-dev.txt
npm start
```

## Test

```
npm test
```

## Build the installer

See [docs/BUILDING.md](docs/BUILDING.md).

## YouTube cookies

Some videos need a signed-in session.

1. Install the "Get cookies.txt LOCALLY" browser extension.
2. Sign in to YouTube and export `cookies.txt`.
3. Open Settings in Downlink and drop the file on the cookies box.

The file is stored in your user profile (`%APPDATA%\Downlink` on Windows) with owner-only permissions. Uploading a new file replaces the old one.

## Where things are stored

| What | Location |
|------|----------|
| Downloads | `Downloads/Downlink` |
| cookies.txt | `%APPDATA%\Downlink` on Windows, `~/Library/Application Support/Downlink` on macOS, `~/.config/Downlink` on Linux |
| History | the app's local storage |

## Privacy and security

- The download engine listens on `127.0.0.1` only and rejects any request that lacks a per-launch token, so other programs and web pages cannot control it.
- Downlink sends no data anywhere except to the sites you download from, the GitHub release feed for app updates, and Google Fonts for the interface fonts.
- Details: [docs/adr/0001-local-only-engine.md](docs/adr/0001-local-only-engine.md).

## Troubleshooting

| Message | Fix |
|---------|-----|
| YouTube requires authentication | Upload cookies in Settings. |
| ffmpeg was not found | Reinstall Downlink, or install ffmpeg and restart. |
| Rate-limiting this IP | Wait a few minutes and retry. |
| The download engine did not start in time | Restart Downlink. If it persists, check that no security software blocks `downlink-backend.exe`. |

## Documentation

- [DOCUMENTATION.md](DOCUMENTATION.md): architecture, API and configuration.
- [CHANGELOG.md](CHANGELOG.md): release history.

## License

MIT. See [LICENSE](LICENSE).
