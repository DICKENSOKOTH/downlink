# ADR 0001: Local-only engine with a per-launch token

Status: accepted

## Decision

- The engine listens on `127.0.0.1` only, on a free port chosen at each launch.
- Electron generates a random 256-bit token at each launch, stores it as an httpOnly, SameSite=Strict cookie in its own session, and passes it to the engine in `DOWNLINK_TOKEN`.
- The engine rejects every HTTP and WebSocket request that lacks the cookie, using a constant-time comparison. It refuses to start without a token of at least 32 characters.
- No CORS middleware is installed. The UI is served by the engine, so requests are same-origin.
- The `/serve` and `/serve-job` endpoints, zip streaming and the Electron `will-download` handler are removed. Files are written straight to the downloads folder, and the UI reveals them in the file manager.
- `cookies.txt` lives in the per-user data folder, is written with mode 0600, and is replaced atomically. On Windows the mode has no effect; the folder under `%APPDATA%` is private to the user through its default access list. The old backup copy is no longer kept.

## Reason

Threats considered (STRIDE):

- Spoofing and tampering: any web page the user opens can send requests to `localhost` ports. Without a token, a page could delete files, upload cookies or start downloads. The cookie exists only in the Electron session, so other browsers cannot present it.
- Information disclosure: binding to all interfaces exposed the engine to the whole network. Cookies uploaded by the user are credentials, so they get restrictive permissions and one copy.
- Elevation of privilege: `/update-ytdlp` runs `pip`. It stays behind the token and is refused in packaged builds.
- Data loss: `/serve` deleted the file after streaming it, while Electron saved the download to the same path. Clicking Save could remove the user's file.
- Denial of service: a fixed port can be taken by another program, so the app failed to start. A free port avoids that.

## Alternatives rejected

- Keep binding to `0.0.0.0` for phone access: needs pairing and TLS to be safe, which is more than this app needs. Revisit as a separate feature.
- Host header checks alone: stop DNS rebinding but not requests from other local pages.
- CORS allowlist with a fixed port: does not stop simple requests and breaks when the port changes.
- Unix socket or named pipe: blocks Chromium from loading the UI without a custom protocol handler.
