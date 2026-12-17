# Downlink

Download video, audio and files from YouTube, TikTok, Vimeo and over a thousand other sites. Install it, paste a link, press Download. Everything runs on your own computer.

- **Nothing else to install.** ffmpeg and the YouTube JavaScript runtime are inside the app.
- **Private by design.** No account, no cloud, no tracking. Files go straight to `Downloads/Downlink`.
- **Windows and Linux.**

## Install

Get the latest installer from the [Releases page](https://github.com/DICKENSOKOTH/downlink/releases/latest).

| System | File | Notes |
|--------|------|-------|
| Windows 10 and 11 | `Downlink-Setup-<version>.exe` | Run it and follow the steps. Windows may show "Windows protected your PC" because the installer is not code-signed yet: choose More info, then Run anyway. |
| Linux (x64) | `Downlink-<version>.AppImage` | `chmod +x Downlink-*.AppImage`, then run it. On Fedora and other systems without FUSE 2, install `fuse-libs` or run it with `--appimage-extract-and-run`. |

Downlink updates itself: when a new version is out, a bar appears at the top with an Install button.

## Use it

1. Paste a link. Separate several links with commas to download them together.
2. Choose Video or Audio, then a quality or a format.
3. Press Download. Each download appears in the list below with its own progress, a Cancel button, and Retry if it fails.
4. Open the Library page to see your files, open one, show it in its folder, or delete it.

## What it can do

| | |
|---|---|
| **Video** | Best, 4K, 1440p, 1080p and 720p. 4K and 1440p are saved as MKV, the rest as MP4. |
| **Audio** | MP3 (320k), FLAC, WAV, Opus, AAC and ALAC, converted with the bundled ffmpeg. |
| **Playlists and albums** | Paste a playlist link to save every track in its own folder, numbered in order. A single video link downloads just that video, even when YouTube attaches an automatic Mix to it. |
| **Direct files** | PDFs, archives, images and other plain file links. |
| **Preview** | A preview of the title, uploader, length and thumbnail appears as soon as you paste a link. |
| **History** | Your recent downloads stay in the list, exportable as CSV or JSON. |
| **Notifications and tray** | Optional desktop notification when a download ends (switch in Settings). Closing the window keeps Downlink in the tray. |
| **Themes** | System, light or dark, set in Settings. |
| **Site support** | yt-dlp and ffmpeg ship inside the app. A new yt-dlp is pinned and released automatically every week it changes, and installed apps update themselves. |

Downloads run in parallel, up to five at a time.

## YouTube asks me to sign in

Some videos, such as age-restricted or private ones, need a signed-in session.

1. In your browser, install a cookies exporter such as "Get cookies.txt LOCALLY".
2. Sign in to YouTube and export `cookies.txt`.
3. Open Settings in Downlink and drop the file on the cookies box.

The file is stored in your user profile with owner-only permissions and is never sent anywhere except to the site you download from. Uploading a new file replaces the old one. Cookies are a login: do not share the file.

## Where things are stored

| What | Where |
|------|-------|
| Downloads | `Downloads/Downlink` |
| cookies.txt | `%APPDATA%\Downlink` on Windows, `~/.config/Downlink` on Linux |
| History | Inside the app, on your computer only |

## Privacy and security

- The download engine listens on `127.0.0.1` only, on a random port, and rejects every request that lacks a secret token created at each launch. Other programs and web pages cannot control it.
- Downlink contacts only the sites you download from and GitHub for app updates. The interface uses your system fonts and loads nothing from third-party servers.
- The reasoning is in [docs/adr/0001-local-only-engine.md](docs/adr/0001-local-only-engine.md).

## Troubleshooting

| You see | Do this |
|---------|---------|
| YouTube requires authentication | Upload your cookies in Settings. |
| Rate-limiting this IP | Wait a few minutes and try again. |
| This video is private | Sign in with cookies from an account that can view it. |
| The download engine did not start in time | Restart Downlink. If it keeps happening, check that security software is not blocking `downlink-backend`. |
| A site stopped working | Install the latest Downlink release; it carries the newest yt-dlp. |

## Build it yourself

You need Node.js 22 or newer and Python 3.10 or newer.

```
npm install
pip install -r backend/requirements-dev.txt
npm start           # run from source
npm test            # run the tests
pip install pyinstaller
npm run build:linux # or build:win on Windows
```

Installers are built on the platform they are for. Pushing a `v*` tag builds both on GitHub. The details are in [docs/BUILDING.md](docs/BUILDING.md).

## How it is built

```
Electron window  ->  local engine (FastAPI)  ->  yt-dlp + ffmpeg
 frontend/            backend/main.py            backend/downloader.py
```

The window only shows the interface. The engine validates every request, owns all state and does the downloading. [DOCUMENTATION.md](DOCUMENTATION.md) covers the API, configuration and limits.

## Responsible use

Download only content you own, that is in the public domain, or that you have permission to save. Respect the terms of the sites you use and the copyright laws where you live.

## License

MIT. See [LICENSE](LICENSE). The app icon uses a glyph from [Lucide](https://lucide.dev) (ISC license). Release history is in [CHANGELOG.md](CHANGELOG.md).
