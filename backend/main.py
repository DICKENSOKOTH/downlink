"""Downlink backend: a local FastAPI service that runs the download engine for the desktop app."""

import asyncio
import logging
import os
import secrets
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from http.cookies import CookieError, SimpleCookie
from typing import Dict, Literal, Optional, Tuple

import uvicorn
from yt_dlp.version import __version__ as yt_dlp_version
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel


def _force_utf8_stdio() -> None:
    # Windows pipes default to cp1252, which cannot encode titles in most languages
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


_force_utf8_stdio()
logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("downlink")

from downloader import (  # noqa: E402
    DATA_DIR, DOWNLOAD_DIR, FFMPEG, JobCancelled, cookies_path, download, get_storage_info, has_cookies,
    preview_url, remove_partial_files,
)

HOST         = "127.0.0.1"
TOKEN_COOKIE = "downlink_token"
APP_VERSION  = os.environ.get("DOWNLINK_VERSION", "dev")

MAX_WORKERS      = 5
JOB_TTL_SECONDS  = 7200
CLEANUP_INTERVAL = 3600
UPDATE_INTERVAL  = 86400
UPDATE_TIMEOUT   = 120
MAX_COOKIE_BYTES = 5_000_000
LOG_LINES_MAX    = 200
WS_POLL_SECONDS  = 0.4
MIN_TOKEN_LENGTH = 32

BASE_DIR       = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_ROOT  = os.path.abspath(DOWNLOAD_DIR)
LEVEL_TAGS     = ("[ERROR]", "[WARN]", "[INFO]", "[DEBUG]", "[OK]", "[FAIL]", "[SKIP]")
COOKIE_HEADERS = ("# Netscape HTTP Cookie File", "# HTTP Cookie File")

Mode     = Literal["video", "audio"]
Quality  = Literal["best", "4k", "1440p", "1080p", "720p"]
AudioFmt = Literal["mp3", "flac", "wav", "opus", "aac", "alac"]

TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    "queued":      ("downloading", "cancelled"),
    "downloading": ("done", "error", "cancelled"),
}
TERMINAL_STATES = ("done", "error", "cancelled")

executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)
jobs: Dict[str, dict] = {}
job_lock = threading.Lock()


def _transition(job: dict, status: str, expected: Optional[str] = None, **fields) -> bool:
    """Move a job to a new state if the move is allowed; return whether it happened."""
    with job_lock:
        if expected and job["status"] != expected:
            return False
        if status not in TRANSITIONS.get(job["status"], ()):
            return False
        job.update(status=status, **fields)
        return True


class DownloadRequest(BaseModel):
    url:       str
    mode:      Mode     = "video"
    quality:   Quality  = "best"
    audio_fmt: AudioFmt = "mp3"


def _required_token() -> str:
    token = os.environ.get("DOWNLINK_TOKEN", "")
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(f"DOWNLINK_TOKEN must be a random value of at least {MIN_TOKEN_LENGTH} characters.")
    return token


class TokenGate:
    """ASGI middleware that rejects every request without the per-launch token cookie."""

    def __init__(self, app, token: str):
        self._app   = app
        self._token = token

    def _allowed(self, scope) -> bool:
        raw = dict(scope["headers"]).get(b"cookie", b"").decode("latin-1")
        jar = SimpleCookie()
        try:
            jar.load(raw)
        except CookieError:
            return False
        morsel = jar.get(TOKEN_COOKIE)
        return morsel is not None and secrets.compare_digest(morsel.value, self._token)

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and not self._allowed(scope):
            if scope["type"] == "http":
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
                await send({"type": "http.response.body", "body": b"Forbidden"})
            else:
                await receive()
                await send({"type": "websocket.close", "code": 1008})
            return
        await self._app(scope, receive, send)


class RequestId:
    """ASGI middleware that stamps every HTTP response with an id and logs server errors under it."""

    def __init__(self, app):
        self._app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex[:12]

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"x-request-id", request_id.encode())]
                if message["status"] >= 500:
                    log.error("[ERROR] request failed: request_id=%s status=%d path=%s",
                              request_id, message["status"], scope["path"])
            await send(message)

        await self._app(scope, receive, send_with_id)


def _tagged(msg: str) -> str:
    return msg if msg.startswith(LEVEL_TAGS) else f"[INFO] {msg}"


def find_frontend_dir() -> str:
    """Locate the frontend folder in a source checkout and in the packaged app."""
    candidates = [os.path.abspath(os.path.join(BASE_DIR, "..", "frontend"))]
    if getattr(sys, "frozen", False):
        # packaged layout is resources/backend/downlink-backend.exe beside resources/frontend
        candidates.append(os.path.abspath(os.path.join(os.path.dirname(sys.executable), "..", "frontend")))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.abspath(os.path.join(meipass, "frontend")))
    for path in candidates:
        if os.path.isfile(os.path.join(path, "index.html")):
            return path
    raise RuntimeError("Frontend folder not found. Searched: " + ", ".join(candidates))


FRONTEND_DIR = find_frontend_dir()


def resolve_download_path(rel: str) -> Optional[str]:
    full = os.path.abspath(os.path.join(DOWNLOAD_ROOT, os.path.normpath(rel)))
    try:
        inside = os.path.commonpath([DOWNLOAD_ROOT, full]) == DOWNLOAD_ROOT
    except ValueError:
        return None
    return full if inside and full != DOWNLOAD_ROOT else None


def remove_empty_parent(path: str) -> None:
    parent = os.path.dirname(path)
    try:
        if parent != DOWNLOAD_ROOT and not os.listdir(parent):
            os.rmdir(parent)
    except OSError as exc:
        log.warning("[WARN] empty folder cleanup failed: path=%s error=%s", parent, exc)


def cookie_stats(text: str) -> Tuple[int, bool]:
    lines = [ln for ln in text.splitlines()
             if ln.strip() and (not ln.lstrip().startswith("#") or ln.startswith("#HttpOnly_"))]
    return len(lines), any("youtube.com" in ln for ln in lines)


def write_private(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _do_update() -> dict:
    if getattr(sys, "frozen", False):
        return {"status": "error",
                "message": "yt-dlp is bundled with this version. Install the latest Downlink release to update it."}
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install", "yt-dlp[default]", "--upgrade", "--quiet"],
            capture_output=True, text=True, timeout=UPDATE_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.error("[ERROR] yt-dlp update failed: error=%s", exc)
        return {"status": "error", "message": "Could not run the update. Check your connection and retry."}
    if r.returncode != 0:
        log.error("[ERROR] yt-dlp update failed: returncode=%s stderr=%r", r.returncode, r.stderr.strip())
        return {"status": "error", "message": "The update failed. Check your connection and retry."}
    log.info("[OK] yt-dlp updated")
    return {"status": "ok", "message": "yt-dlp updated successfully"}


async def auto_update_loop() -> None:
    while True:
        await asyncio.sleep(UPDATE_INTERVAL)
        await asyncio.get_running_loop().run_in_executor(executor, _do_update)


async def cleanup_loop() -> None:
    while True:
        await asyncio.sleep(CLEANUP_INTERVAL)
        cutoff = time.time() - JOB_TTL_SECONDS
        stale  = [k for k, v in list(jobs.items()) if v.get("created_at", 0) < cutoff]
        for k in stale:
            del jobs[k]
        if stale:
            log.info("[INFO] old jobs removed: count=%d", len(stale))


@asynccontextmanager
async def lifespan(_: FastAPI):
    log.info("[INFO] engine ready: version=%s frontend=%s downloads=%s data=%s ffmpeg=%s",
             APP_VERSION, FRONTEND_DIR, DOWNLOAD_DIR, DATA_DIR, FFMPEG)
    tasks = [asyncio.create_task(cleanup_loop())]
    if not getattr(sys, "frozen", False):
        tasks.append(asyncio.create_task(auto_update_loop()))
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(title="Downlink", version=APP_VERSION, lifespan=lifespan)
app.add_middleware(TokenGate, token=_required_token())
app.add_middleware(RequestId)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "version": APP_VERSION,
        "ytdlp": yt_dlp_version,
        "can_update": not getattr(sys, "frozen", False),
    }


@app.get("/storage")
def storage_info():
    return get_storage_info()


@app.delete("/files/{filename:path}")
def delete_file(filename: str):
    path = resolve_download_path(filename)
    if path is None:
        raise HTTPException(status_code=400, detail="Invalid path.")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="File not found.")
    try:
        os.remove(path)
    except OSError as exc:
        log.error("[ERROR] file delete failed: path=%s error=%s", path, exc)
        raise HTTPException(status_code=500, detail="Could not delete the file. Close any program using it and retry.")
    remove_empty_parent(path)
    log.info("[INFO] file deleted: path=%s", path)
    return {"status": "deleted"}


@app.get("/preview")
async def preview(url: str):
    try:
        return await asyncio.get_running_loop().run_in_executor(executor, preview_url, url)
    except Exception as exc:
        log.warning("[WARN] preview failed: url=%r error=%s", url, exc)
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/download")
async def start_download(req: DownloadRequest):
    urls = [u.strip() for u in req.url.split(",") if u.strip()]
    if not urls:
        raise HTTPException(status_code=400, detail="No valid URLs provided.")
    for url in urls:
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail=f"Invalid URL: {url}")

    job_ids = [_enqueue_job(url, req.mode, req.quality, req.audio_fmt) for url in urls]
    return {"job_ids": job_ids, "count": len(job_ids)}


def _enqueue_job(url: str, mode: str, quality: str, audio_fmt: str) -> str:
    job_id = str(uuid.uuid4())
    jobs[job_id] = {
        "status":     "queued",
        "title":      url,
        "percent":    0,
        "message":    "Queued",
        "created_at": time.time(),
        "url":        url,
        "mode":       mode,
        "speed":      0,
        "track_info": "",
        "log":        [],
        "files":      [],
    }
    asyncio.get_running_loop().run_in_executor(
        executor, _run_download, job_id, url, mode, quality, audio_fmt
    )
    return job_id


@app.post("/update-ytdlp")
async def update_ytdlp():
    return await asyncio.get_running_loop().run_in_executor(executor, _do_update)


def _run_download(job_id: str, url: str, mode: str, quality: str, audio_fmt: str) -> None:
    job = jobs[job_id]
    if not _transition(job, "downloading", message="Starting..."):
        return
    started = time.time()

    def log_hook(msg: str) -> None:
        job["log"] = (job["log"] + [f"{time.strftime('%H:%M:%S')}  {_tagged(msg)}"])[-LOG_LINES_MAX:]
        log.debug("[DEBUG] job output: job_id=%s message=%r", job_id[:8], msg)

    def progress_hook(d: dict) -> None:
        if job.get("cancel_requested"):
            raise JobCancelled()
        downloaded = d.get("downloaded_bytes", 0) or 0
        total      = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        speed      = d.get("speed", 0) or 0
        job["percent"]    = round(d.get("percent", 0) or 0, 1)
        job["speed"]      = speed
        job["track_info"] = d.get("track_info", "")
        if total and downloaded:
            speed_part = f" - {speed / 1_000_000:.1f} MB/s" if speed > 0 else ""
            job["message"] = f"{downloaded / 1_000_000:.1f} / {total / 1_000_000:.1f} MB{speed_part}"
        elif downloaded:
            job["message"] = f"{downloaded / 1_000_000:.1f} MB"

    reset = {"percent": 0, "speed": 0, "track_info": "", "files": []}
    try:
        log_hook(f"Starting: {url}")
        result = download(url, mode=mode, quality=quality, audio_fmt=audio_fmt,
                          progress_hook=progress_hook, log_hook=log_hook)
    except JobCancelled:
        removed = remove_partial_files(started)
        log_hook("[INFO] Cancelled by the user")
        log.info("[INFO] download cancelled: job_id=%s partial_files_removed=%d", job_id[:8], removed)
        _transition(job, "cancelled", message="Cancelled", **reset)
        return
    except Exception as exc:
        log.error("[ERROR] download crashed: job_id=%s error=%s", job_id[:8], exc)
        log_hook(f"[FAIL] {exc}")
        _transition(job, "error", message="Download failed unexpectedly. See the activity log and retry.", **reset)
        return

    if result.get("status") == "done":
        title = result.get("title", url)
        log_hook(f"[OK] Complete: {title}")
        log.info("[INFO] download finished: job_id=%s files=%d", job_id[:8], len(result.get("files", [])))
        _transition(job, "done", **{
            "title":   title,
            "percent": 100,
            "message": result.get("message", "Complete"),
            "type":    result.get("type", mode),
            "speed":   0,
            "track_info": "",
            "files":   result.get("files", []),
        })
        return

    msg = result.get("message", "Download failed")
    log_hook(f"[FAIL] {msg}")
    log.error("[ERROR] download failed: job_id=%s error=%s", job_id[:8], msg)
    _transition(job, "error", message=msg, **reset)


@app.get("/job/{job_id}")
def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.post("/job/{job_id}/cancel")
def cancel_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job["status"] in TERMINAL_STATES:
        raise HTTPException(status_code=409, detail="This download has already finished.")
    job["cancel_requested"] = True
    if _transition(job, "cancelled", expected="queued", message="Cancelled"):
        return {"status": "cancelled"}
    job["message"] = "Cancelling..."
    return {"status": "cancelling"}


@app.websocket("/ws/{job_id}")
async def job_ws(websocket: WebSocket, job_id: str):
    await websocket.accept()
    try:
        while True:
            job = jobs.get(job_id)
            if not job:
                await websocket.send_json({"status": "error", "message": "Job not found"})
                break
            await websocket.send_json(job)
            if job["status"] in TERMINAL_STATES:
                break
            await asyncio.sleep(WS_POLL_SECONDS)
    except (WebSocketDisconnect, RuntimeError):
        log.info("[INFO] websocket client left: job_id=%s", job_id[:8])
    finally:
        try:
            await websocket.close()
        except RuntimeError:
            log.info("[INFO] websocket already closed: job_id=%s", job_id[:8])


@app.post("/upload-cookies")
async def upload_cookies(request: Request):
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_COOKIE_BYTES:
        raise HTTPException(status_code=413, detail="Cookies file is too large.")
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="No file content received.")
    if len(body) > MAX_COOKIE_BYTES:
        raise HTTPException(status_code=413, detail="Cookies file is too large.")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="The cookies file must be UTF-8 text.")

    if not text.lstrip().startswith(COOKIE_HEADERS):
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid cookies file. The file must be in Netscape format and start with "
                "'# Netscape HTTP Cookie File'. "
                "Export using the 'Get cookies.txt LOCALLY' browser extension."
            ),
        )
    count, has_youtube = cookie_stats(text)
    if count == 0:
        raise HTTPException(status_code=400, detail="The cookies file appears to be empty (no cookie entries found).")

    try:
        write_private(cookies_path(), text)
    except OSError as exc:
        log.error("[ERROR] cookies save failed: path=%s error=%s", cookies_path(), exc)
        raise HTTPException(status_code=500, detail="Could not save the cookies file. Check disk space and retry.")
    log.info("[INFO] cookies replaced: entries=%d youtube=%s", count, has_youtube)

    note = " YouTube cookies detected." if has_youtube else " Warning: no YouTube cookies found in this file."
    return {"status": "ok", "cookies": count, "has_youtube": has_youtube, "message": f"Saved {count} cookies.{note}"}


@app.get("/cookies-status")
def cookies_status():
    absent = {"present": False, "cookies": 0, "has_youtube": False}
    if not has_cookies():
        return absent
    try:
        with open(cookies_path(), encoding="utf-8") as f:
            count, has_youtube = cookie_stats(f.read())
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("[WARN] cookies file unreadable: path=%s error=%s", cookies_path(), exc)
        return absent
    return {"present": True, "cookies": count, "has_youtube": has_youtube}


@app.get("/")
def root():
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))


app.mount("/", StaticFiles(directory=FRONTEND_DIR), name="static")


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=int(os.environ["DOWNLINK_PORT"]), log_level="info")
