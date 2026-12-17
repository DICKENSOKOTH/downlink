# Building Downlink

## Requirements

- Node.js 22 or newer (the release workflow builds with Node.js 26)
- Python 3.10 or newer
- ffmpeg is bundled through `imageio-ffmpeg`, and the JavaScript runtime for YouTube is Electron itself; no system install of either is needed

## Run from source

```
npm install
pip install -r backend/requirements-dev.txt
npm start
```

`npm start` starts the Electron app, which starts the engine on a free port with a random token.

## Test

```
npm test
```

## Build the installer

Build each platform on that platform. The engine is a PyInstaller executable and is not cross-compiled.

```
pip install pyinstaller
npm run build:win     # on Windows: dist/Downlink-Setup-<version>.exe
npm run build:linux   # on Linux: dist/Downlink-<version>.AppImage
```

The engine is built as a folder (`backend/dist/downlink-backend/`) and not as a single self-extracting file, because a single file unpacks about 240 MB on every launch, which doubles startup time and is scanned by antivirus each time. UPX compression is off for the same reason.

Each script runs `npm run clean` first, then builds the engine, then the installer, so no output of an earlier build can end up in the package. `npm run clean` removes `dist/`, `backend/dist/` and `backend/build/`.

On Linux, make the AppImage executable and run it. If it fails with a FUSE error, install FUSE 2 (`sudo dnf install fuse-libs`) or run it with `--appimage-extract-and-run`.

After a build, start the app and open the activity log: the line `engine ready` shows the ffmpeg path. If it shows `None`, the bundled ffmpeg is missing and conversions will fail.

## Build on GitHub (no Windows machine needed)

Pushing a tag such as `v2.0.0` runs `.github/workflows/release.yml` on a Windows and a Linux runner. Each runs the tests, builds the engine, starts it as a smoke test (`scripts/smoke_engine.py`: token required, ffmpeg bundled, yt-dlp version reported), builds the installer and attaches the installer and the update manifest to a draft release. When every platform succeeded, a final job publishes the release. Starting it by hand from the Actions tab builds the same files without publishing and keeps them as run artifacts.

## Automatic yt-dlp releases

yt-dlp is pinned in `backend/requirements.txt`. `.github/workflows/update-ytdlp.yml` runs every Monday (and on demand). If the package index has a newer stable yt-dlp, `scripts/bump_ytdlp.py` pins it, raises the patch version and adds a changelog entry. The workflow then runs the tests, commits to `main` as the GitHub Actions bot, tags `vX.Y.Z` and starts `release.yml` on that tag. Installed apps pick the release up through the auto-updater.

- The bot pushes to `main`, so do not enable branch protection that blocks it.
- The smoke test cannot test downloads: GitHub runners use datacenter addresses that YouTube blocks.
- To stop automatic releases, disable the workflow in the Actions tab.
- Decision and threat model: `docs/adr/0003-automatic-ytdlp-releases.md`.

## Auto-updates

`package.json` sets `build.publish` to a GitHub repository. The repository's releases must be public, because installed apps read them without signing in. Push a release tag; electron-builder writes the update manifest.

## App icons

`electron/icons/icon.svg` is the source: the Lucide `satellite-dish` glyph (ISC license) on a dark tile. Regenerate the rest with ImageMagick after editing it:

```
cd electron/icons
magick -background none -density 384 icon.svg -resize 1024x1024 PNG32:icon.png
magick -background none -density 384 icon.svg -resize 64x64 PNG32:tray.png
for n in 16 24 32 48 64 128 256; do magick -background none -density 384 icon.svg -resize ${n}x${n} PNG32:/tmp/ico-$n.png; done
magick /tmp/ico-16.png /tmp/ico-24.png /tmp/ico-32.png /tmp/ico-48.png /tmp/ico-64.png /tmp/ico-128.png /tmp/ico-256.png icon.ico
```

There is no `icon.icns` for macOS yet; ImageMagick cannot write one.

## Support link

To show a Buy me a coffee button, set `supportUrl` in `electron/app-config.json` to an https address before building. Leave it empty to hide the button. The value is read by the main process only.
