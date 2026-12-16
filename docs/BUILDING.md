# Building Downlink

## Requirements

- Node.js 18 or newer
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

```
pip install pyinstaller
npm run pack-backend
npm run build
```

- `npm run pack-backend` creates `backend/dist/downlink-backend.exe` from `backend/downlink-backend.spec`.
- `npm run build` creates `dist/Downlink-Setup-<version>.exe`. Use `build:mac` or `build:linux` on those systems.
- Build the Windows installer on Windows; the engine executable is not cross-compiled.

After a build, start the app and open the activity log: the line `engine ready` shows the ffmpeg path. If it shows `None`, the bundled ffmpeg is missing and conversions will fail.

## Build on GitHub (no Windows machine needed)

Pushing a tag such as `v2.0.0` runs `.github/workflows/release.yml` on a Windows runner. It runs the tests, builds the engine and the installer, and attaches `Downlink-Setup-<version>.exe` and the update manifest to the GitHub release. You can also start it by hand from the Actions tab.

## Auto-updates

`package.json` sets `build.publish` to a GitHub repository. Create that repository, then push a release tag; electron-builder writes the update manifest.
