"""Fetchr server: streaming downloads for single files, job-based downloads for playlists."""

import asyncio
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Dict, Iterator, List, Literal, Optional

import requests as req_lib
import yt_dlp
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

try:
    from backend.downloader import (
        DOWNLOAD_DIR, PROXY, _cookies_path, _has_cookies, _make_ea,
        _youtube_clients, download, get_storage_info, preview_url,
    )
except ImportError:
    from downloader import (
        DOWNLOAD_DIR, PROXY, _cookies_path, _has_cookies, _make_ea,
        _youtube_clients, download, get_storage_info, preview_url,
    )

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("fetchr")

Mode        = Literal["video", "audio"]
Quality     = Literal["best", "4k", "1440p", "1080p", "720p"]
AudioFmt    = Literal["mp3", "flac", "wav", "opus", "aac", "alac"]
StreamAudio = Literal["mp3", "flac", "wav", "opus", "aac", "m4a", "alac"]

RATE_LIMIT    = 50
RATE_WINDOW   = 3600
JOB_TTL       = 3600
CHUNK_SIZE    = 65536
MAX_WORKERS   = 10
BASE_DIR      = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_ROOT = os.path.abspath(DOWNLOAD_DIR)

executor    = ThreadPoolExecutor(max_workers=MAX_WORKERS)
jobs:       Dict[str, dict] = {}
scheduled:  Dict[str, dict] = {}
rate_store: Dict[str, list] = {}

MIME = {
    "mp3": "audio/mpeg",   "flac": "audio/flac",   "wav": "audio/wav",
    "opus": "audio/ogg",   "aac": "audio/aac",      "m4a": "audio/mp4",
    "alac": "audio/mp4",   "mp4": "video/mp4",      "mkv": "video/x-matroska",
    "webm": "video/webm",
}

AUDIO_CODEC = {
    "mp3":  ["-f", "mp3",  "-ab", "320k", "-vn"],
    "flac": ["-f", "flac", "-vn"],
    "wav":  ["-f", "wav",  "-vn"],
    "opus": ["-f", "opus", "-vn"],
    "aac":  ["-f", "adts", "-vn"],
    "m4a":  ["-f", "ipod", "-vn"],
    "alac": ["-f", "ipod", "-acodec", "alac", "-vn"],
}

QUALITY_HEIGHT = {"best": None, "4k": 2160, "1440p": 1440, "1080p": 1080, "720p": 720}

PAGE_STYLE = (
    "background:#0c0c0e;color:#f0f0f5;font-family:sans-serif;"
    "display:flex;align-items:center;justify-content:center;height:100vh;margin:0"
)


class DownloadRequest(BaseModel):
    url:       str
    mode:      Mode     = "video"
    quality:   Quality  = "best"
    audio_fmt: AudioFmt = "mp3"


class ScheduleRequest(DownloadRequest):
    run_at: float


def check_rate_limit(ip: str) -> bool:
    now = time.time()
    ts  = [t for t in rate_store.get(ip, []) if now - t < RATE_WINDOW]
    if len(ts) >= RATE_LIMIT:
        return False
    ts.append(now)
    rate_store[ip] = ts
    return True


def clean_old_jobs() -> None:
    cutoff = time.time() - JOB_TTL
    for jid in [k for k, v in list(jobs.items()) if v.get("created_at", 0) < cutoff]:
        del jobs[jid]


def safe_name(s: str, n: int = 100) -> str:
    return (re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', str(s)).strip()[:n] or "download")


def esc_html(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def is_job_id(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def message_page(message: str, status_code: int, title: Optional[str] = None) -> HTMLResponse:
    heading = f"<p style='font-size:16px;margin-bottom:8px;color:#ff4f4f'>{esc_html(title)}</p>" if title else ""
    body = f"<body style='{PAGE_STYLE}'><div>{heading}<p style='opacity:.7;font-size:13px'>{esc_html(message)}</p></div></body>"
    return HTMLResponse(body, status_code=status_code)


def resolve_download_path(rel: str) -> Optional[str]:
    full = os.path.abspath(os.path.join(DOWNLOAD_ROOT, os.path.normpath(rel)))
    try:
        inside = os.path.commonpath([DOWNLOAD_ROOT, full]) == DOWNLOAD_ROOT
    except ValueError:
        return None
    return full if inside else None


def remove_with_empty_parent(path: str) -> None:
    try:
        os.remove(path)
        parent = os.path.dirname(path)
        if parent != DOWNLOAD_ROOT and not os.listdir(parent):
            os.rmdir(parent)
    except OSError as exc:
        log.warning("[WARN] cleanup failed: path=%s error=%s", path, exc)


def iter_file_then_delete(path: str) -> Iterator[bytes]:
    try:
        with open(path, "rb") as f:
            while chunk := f.read(CHUNK_SIZE):
                yield chunk
    finally:
        remove_with_empty_parent(path)


def header_args(headers: dict) -> List[str]:
    return [arg for k, v in headers.items() for arg in ("-headers", f"{k}: {v}\r\n")]


def ffmpeg_stream(cmd: List[str], label: str) -> Iterator[bytes]:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        while chunk := proc.stdout.read(CHUNK_SIZE):
            yield chunk
        err = proc.stderr.read()
        if proc.wait() and err:
            log.error("[ERROR] ffmpeg %s failed: %s", label, err.decode(errors="replace"))
    finally:
        proc.kill()
        proc.wait()


def _find_ffmpeg() -> Optional[str]:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        log.warning("[WARN] ffmpeg not found: error=%s", exc)
        return None


def _frontend_dir() -> str:
    local  = os.path.join(BASE_DIR, "frontend")
    parent = os.path.join(BASE_DIR, "..", "frontend")
    return os.path.abspath(local if os.path.exists(local) else parent)


FRONTEND_DIR = _frontend_dir()
log.info("[INFO] paths resolved: frontend=%s downloads=%s", FRONTEND_DIR, DOWNLOAD_DIR)


def _stream_format(mode: str, quality: str) -> str:
    if mode == "audio":
        return "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"
    h = QUALITY_HEIGHT.get(quality)
    if h:
        return (f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]"
                f"/bestvideo[height<={h}]+bestaudio/best[height<={h}]")
    return "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"


def _extract_stream_info(url: str, mode: str, quality: str, audio_fmt: str) -> dict:
    """Extract direct CDN URLs and the real title with the yt-dlp API, or return {"error": str}."""
    fmt     = _stream_format(mode, quality)
    clients = _youtube_clients() if "youtu" in url.lower() else [None]

    last_err = "Could not extract stream info"

    for client in clients:
        try:
            ea   = _make_ea(client) if client else {}
            opts: dict = {
                "quiet":             True,
                "noplaylist":        True,
                "format":            fmt,
                "js_runtimes":       {"node": {}},
                "remote_components": {"ejs:github"},
            }
            if ea:
                opts["extractor_args"] = ea
            if _has_cookies():
                opts["cookiefile"] = _cookies_path()
            if PROXY:
                opts["proxy"] = PROXY

            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)

            if not info:
                last_err = "yt-dlp returned no info"
                continue

            if info.get("_type") == "playlist" or info.get("entries"):
                entries = list(info.get("entries") or [])
                if entries and entries[0]:
                    info = entries[0]
                else:
                    last_err = "No entries in playlist"
                    continue

            title       = info.get("title") or "download"
            all_formats = info.get("formats") or []

            if mode == "audio":
                audio_only = sorted(
                    [f for f in all_formats
                     if f.get("acodec") not in (None, "none", "")
                     and f.get("vcodec") in (None, "none", "")
                     and f.get("url")],
                    key=lambda f: (f.get("abr") or f.get("tbr") or 0),
                    reverse=True,
                )

                # combined stream: ffmpeg strips the video
                if not audio_only and info.get("url"):
                    audio_only = [{
                        "url":          info["url"],
                        "ext":          info.get("ext") or "m4a",
                        "http_headers": info.get("http_headers") or {},
                    }]

                if not audio_only:
                    last_err = "No audio streams found"
                    continue

                best       = audio_only[0]
                native_ext = best.get("ext") or "m4a"

                needs_conv = audio_fmt in {"mp3", "flac", "wav", "alac"}
                if needs_conv:
                    target_ext = audio_fmt if audio_fmt != "alac" else "m4a"
                else:
                    target_ext = native_ext

                return {
                    "title":        title,
                    "source_url":   best["url"],
                    "headers":      best.get("http_headers") or {},
                    "native_ext":   native_ext,
                    "target_ext":   target_ext,
                    "needs_ffmpeg": needs_conv,
                    "needs_merge":  False,
                }

            req_fmts = info.get("requested_formats") or []

            if len(req_fmts) >= 2:
                v_fmt = next(
                    (f for f in req_fmts if f.get("vcodec") not in (None, "none", "")), None
                )
                a_fmt = next(
                    (f for f in req_fmts
                     if f.get("acodec") not in (None, "none", "")
                     and f.get("vcodec") in (None, "none", "")), None
                )
                if v_fmt and a_fmt and v_fmt.get("url") and a_fmt.get("url"):
                    container = "mkv" if quality in ("4k", "1440p") else "mp4"
                    return {
                        "title":         title,
                        "source_url":    v_fmt["url"],
                        "audio_url":     a_fmt["url"],
                        "headers":       v_fmt.get("http_headers") or {},
                        "audio_headers": a_fmt.get("http_headers") or {},
                        "native_ext":    container,
                        "target_ext":    container,
                        "needs_ffmpeg":  True,
                        "needs_merge":   True,
                    }

            source_url = None
            ext        = "mp4"
            headers    = {}

            if req_fmts:
                source_url = req_fmts[0].get("url")
                ext        = req_fmts[0].get("ext") or "mp4"
                headers    = req_fmts[0].get("http_headers") or {}

            if not source_url:
                source_url = info.get("url") or ""
                ext        = info.get("ext") or "mp4"
                headers    = info.get("http_headers") or {}

            if not source_url:
                last_err = "No video URL found"
                continue

            return {
                "title":        title,
                "source_url":   source_url,
                "headers":      headers,
                "native_ext":   ext,
                "target_ext":   ext,
                "needs_ffmpeg": False,
                "needs_merge":  False,
            }

        except Exception as exc:
            last_err = str(exc)
            if client is None:
                break

    return {"error": last_err}


def _do_ytdlp_update() -> dict:
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install", "yt-dlp[default]", "--upgrade", "--quiet"],
            capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.error("[ERROR] yt-dlp update failed: error=%s", exc)
        return {"status": "error", "message": str(exc)}
    if r.returncode != 0:
        log.error("[ERROR] yt-dlp update failed: returncode=%s", r.returncode)
        return {"status": "error", "message": r.stderr.strip()}
    log.info("[INFO] yt-dlp updated")
    return {"status": "ok", "message": "Updated"}


def _enqueue_job(url: str, mode: str, quality: str, audio_fmt: str, message: str = "Queued") -> str:
    job_id = str(uuid.uuid4())
    jobs[job_id] = {
        "status": "queued", "title": url, "percent": 0,
        "message": message, "created_at": time.time(),
        "url": url, "mode": mode, "speed": 0, "track_info": "", "files": [],
    }
    asyncio.get_running_loop().run_in_executor(
        executor, _run_download, job_id, url, mode, quality, audio_fmt
    )
    return job_id


async def scheduler_loop() -> None:
    while True:
        await asyncio.sleep(30)
        now = time.time()
        for sched_id, sched in list(scheduled.items()):
            if sched["run_at"] <= now:
                del scheduled[sched_id]
                job_id = _enqueue_job(
                    sched["url"], sched["mode"], sched["quality"], sched["audio_fmt"],
                    message="Queued (scheduled)",
                )
                log.info("[INFO] scheduled job started: sched_id=%s job_id=%s", sched_id, job_id)


async def auto_update_loop() -> None:
    while True:
        await asyncio.sleep(86400)
        await asyncio.get_running_loop().run_in_executor(executor, _do_ytdlp_update)


@asynccontextmanager
async def lifespan(_: FastAPI):
    tasks = [asyncio.create_task(scheduler_loop()), asyncio.create_task(auto_update_loop())]
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(title="Fetchr", version="1.0.0", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/stream-download")
async def stream_download(
    request:   Request,
    url:       str,
    mode:      Mode        = "audio",
    quality:   Quality     = "best",
    audio_fmt: StreamAudio = "mp3",
):
    """Stream a single audio or video file to the browser through ffmpeg or a proxy, with no disk writes."""
    ip = request.client.host
    if not check_rate_limit(ip):
        raise HTTPException(status_code=429, detail="Rate limit reached.")

    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Invalid URL.")

    info = await asyncio.get_running_loop().run_in_executor(
        executor,
        lambda: _extract_stream_info(url, mode, quality, audio_fmt),
    )

    if info.get("error"):
        return message_page(info["error"], 400, title="Download error")

    title        = info.get("title", "download")
    source_url   = info["source_url"]
    target_ext   = info["target_ext"]
    needs_ffmpeg = info.get("needs_ffmpeg", False)
    needs_merge  = info.get("needs_merge", False)
    cdn_headers  = info.get("headers") or {}

    filename     = f"{safe_name(title)}.{target_ext}"
    encoded_name = urllib.parse.quote(filename)
    mime         = MIME.get(target_ext, "application/octet-stream")

    resp_headers = {
        "Content-Disposition":    f"attachment; filename*=UTF-8''{encoded_name}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control":          "no-store",
    }

    ffmpeg = _find_ffmpeg()

    if needs_merge and ffmpeg:
        acodec = "aac" if target_ext == "mp4" else "copy"
        cmd = (
            [ffmpeg, "-loglevel", "error"]
            + header_args(cdn_headers) + ["-i", source_url]
            + header_args(info.get("audio_headers") or {}) + ["-i", info.get("audio_url", "")]
            + ["-c:v", "copy", "-c:a", acodec]
            + ["-f", target_ext, "pipe:1", "-y"]
        )
        return StreamingResponse(ffmpeg_stream(cmd, "merge"), media_type=mime, headers=resp_headers)

    if needs_ffmpeg and ffmpeg:
        cmd = (
            [ffmpeg, "-loglevel", "error"]
            + header_args(cdn_headers)
            + ["-i", source_url]
            + AUDIO_CODEC.get(audio_fmt, AUDIO_CODEC["mp3"])
            + ["pipe:1", "-y"]
        )
        return StreamingResponse(ffmpeg_stream(cmd, "audio"), media_type=mime, headers=resp_headers)

    if needs_ffmpeg and not ffmpeg:
        native_ext   = info.get("native_ext", target_ext)
        encoded_name = urllib.parse.quote(f"{safe_name(title)}.{native_ext}")
        mime         = MIME.get(native_ext, "application/octet-stream")
        resp_headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{encoded_name}"
        log.warning("[WARN] ffmpeg unavailable, serving native format: ext=%s", native_ext)

    proxies  = {"http": PROXY, "https": PROXY} if PROXY else None
    req_hdrs = {
        "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept":          "*/*",
        "Accept-Encoding": "identity",
        "Range":           "bytes=0-",
        **cdn_headers,
    }

    def proxy_stream() -> Iterator[bytes]:
        try:
            r = req_lib.get(source_url, stream=True, headers=req_hdrs, timeout=180, proxies=proxies)
            r.raise_for_status()
            for chunk in r.iter_content(chunk_size=CHUNK_SIZE):
                if chunk:
                    yield chunk
        except req_lib.RequestException as exc:
            log.error("[ERROR] proxy stream failed: error=%s", exc)

    return StreamingResponse(proxy_stream(), media_type=mime, headers=resp_headers)


@app.get("/waiting/{job_id}")
def waiting_page(job_id: str):
    if not is_job_id(job_id):
        return message_page("Invalid job id.", 400)
    html = f"""<!DOCTYPE html><html><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Preparing download...</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0c0c0e;
     color:#f0f0f5;display:flex;align-items:center;justify-content:center;
     min-height:100vh;text-align:center;padding:24px}}
.card{{max-width:320px;width:100%}}
.sp{{width:40px;height:40px;border:3px solid #2a2a35;border-top-color:#e8ff47;
     border-radius:50%;margin:0 auto 20px;animation:spin 1s linear infinite}}
@keyframes spin{{to{{transform:rotate(360deg)}}}}
h2{{font-size:17px;font-weight:700;margin-bottom:8px}}
p{{font-size:13px;opacity:.55;line-height:1.5}}
.bw{{margin-top:20px;height:3px;background:#2a2a35;border-radius:2px;overflow:hidden}}
.bar{{height:100%;background:#e8ff47;border-radius:2px;width:0%;transition:width .4s}}
.pct{{font-family:monospace;font-size:12px;color:#e8ff47;margin-top:8px}}
.trk{{font-family:monospace;font-size:11px;color:#b47fff;margin-top:4px;min-height:16px}}
.done{{color:#3dffa0}}.err{{color:#ff4f4f}}
</style></head>
<body><div class="card">
<div class="sp" id="sp"></div>
<h2 id="msg">Preparing your download...</h2>
<p id="sub">Processing on server. File will save to your device automatically.</p>
<div class="bw" id="bw" style="display:none"><div class="bar" id="bar"></div></div>
<p class="pct" id="pct"></p><p class="trk" id="trk"></p>
</div><script>
const JOB="{job_id}";let att=0;
const sp=document.getElementById('sp'),msg=document.getElementById('msg'),
      sub=document.getElementById('sub'),bw=document.getElementById('bw'),
      bar=document.getElementById('bar'),pct=document.getElementById('pct'),
      trk=document.getElementById('trk');
async function check(){{
  att++;
  if(att>360){{sp.style.display='none';msg.textContent='Timed out.';sub.textContent='Please try again.';return;}}
  try{{
    const r=await fetch('/job/'+JOB);
    if(!r.ok){{setTimeout(check,1000);return;}}
    const j=await r.json();
    if(j.status==='done'){{
      sp.style.display='none';msg.className='done';
      msg.textContent='Saving to your device...';
      sub.textContent='Check your downloads. You can close this tab.';
      bw.style.display='none';pct.textContent='';trk.textContent='';
      window.location.href='/serve-job/'+JOB;
    }}else if(j.status==='error'){{
      sp.style.display='none';msg.className='err';
      msg.textContent='Download failed';sub.textContent=j.message||'Please try again.';
    }}else{{
      if(j.percent>0){{bw.style.display='block';bar.style.width=Math.min(j.percent,100)+'%';pct.textContent=Math.round(j.percent)+'%';}}
      if(j.track_info)trk.textContent=j.track_info;
      if(j.message)sub.textContent=j.message;
      setTimeout(check,1000);
    }}
  }}catch(e){{setTimeout(check,2000);}}
}}
check();
</script></body></html>"""
    return HTMLResponse(html)


@app.get("/serve-job/{job_id}")
def serve_job(job_id: str):
    """Stream completed job files to the browser and delete them from the server."""
    job = jobs.get(job_id)
    if not job or job.get("status") != "done":
        return message_page("File not available. It may have already been downloaded.", 404)

    resolved  = (resolve_download_path(rel) for rel in job.get("files") or [])
    abs_paths = [p for p in resolved if p and os.path.exists(p)]

    if not abs_paths:
        return message_page("File not found. It may have already been downloaded.", 404)

    if len(abs_paths) == 1:
        path = abs_paths[0]
        return file_response(path)

    zname = safe_name(job.get("title") or "fetchr-download") + ".zip"

    def zip_stream() -> Iterator[bytes]:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in abs_paths:
                zf.write(p, os.path.basename(p))
        buf.seek(0)
        try:
            while chunk := buf.read(CHUNK_SIZE):
                yield chunk
        finally:
            for p in abs_paths:
                remove_with_empty_parent(p)

    return StreamingResponse(zip_stream(), media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(zname)}"
    })


def file_response(path: str) -> StreamingResponse:
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    enc = urllib.parse.quote(os.path.basename(path))
    return StreamingResponse(
        iter_file_then_delete(path),
        media_type=MIME.get(ext, "application/octet-stream"),
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{enc}",
            "Content-Length":      str(os.path.getsize(path)),
        },
    )


@app.get("/serve/{filepath:path}")
def serve_file(filepath: str):
    """Serve a file for the Save link in the Files tab, then delete it."""
    full = resolve_download_path(filepath)
    if full is None:
        raise HTTPException(status_code=400, detail="Invalid path.")
    if not os.path.exists(full):
        raise HTTPException(status_code=404, detail="File not found.")
    return file_response(full)


@app.get("/storage")
def storage_info():
    return get_storage_info()


@app.get("/files")
def list_files():
    try:
        files = sorted(os.listdir(DOWNLOAD_DIR))
    except OSError as exc:
        log.warning("[WARN] file listing failed: folder=%s error=%s", DOWNLOAD_DIR, exc)
        files = []
    return {"files": files, "folder": DOWNLOAD_DIR}


@app.delete("/files/{filename:path}")
def delete_file(filename: str):
    path = resolve_download_path(filename)
    if path is None:
        raise HTTPException(status_code=400, detail="Invalid path.")
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="File not found")
    try:
        os.remove(path)
    except OSError as exc:
        log.error("[ERROR] file delete failed: path=%s error=%s", path, exc)
        raise HTTPException(status_code=500, detail="Could not delete the file. Try again.")
    return {"status": "deleted", "file": filename}


@app.get("/download-queue")
def download_queue(job_ids: str = Query("", alias="jobs")):
    """Single-tab manager that polls every job, auto-saves on desktop, and shows Tap to Save on mobile."""
    ids = [j.strip() for j in job_ids.split(",") if j.strip()]
    if not ids:
        return message_page("No downloads specified.", 400)
    if not all(is_job_id(j) for j in ids):
        return message_page("Invalid job id.", 400)

    jobs_json = json.dumps(ids)

    html = f"""<!DOCTYPE html><html><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fetchr Downloads</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;
     background:#0c0c0e;color:#f0f0f5;padding:24px;min-height:100vh}}
h1{{font-size:18px;font-weight:800;letter-spacing:-.02em;margin-bottom:20px;color:#f0f0f5}}
.item{{background:#111116;border:1px solid #2a2a35;border-radius:10px;
       padding:14px 16px;margin-bottom:10px;transition:border-color .2s}}
.item.is-done{{border-color:#3dffa0}}.item.is-error{{border-color:#ff4f4f}}
.item.is-active{{border-color:#4fa8ff}}
.title{{font-size:13px;font-weight:600;margin-bottom:5px;
        white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.status{{font-family:monospace;font-size:11px;color:#9090a8;min-height:14px}}
.track{{font-family:monospace;font-size:11px;color:#b47fff;margin-top:2px;min-height:13px}}
.bw{{margin-top:8px;height:3px;background:#2a2a35;border-radius:2px;overflow:hidden}}
.bar{{height:100%;border-radius:2px;width:0%;transition:width .3s;background:#4fa8ff}}
.bar.done{{background:#3dffa0}}.bar.err{{background:#ff4f4f}}
.save-btn{{display:inline-block;margin-top:10px;padding:9px 20px;
           background:#e8ff47;color:#0c0c0e;border-radius:7px;
           font-size:13px;font-weight:700;text-decoration:none;cursor:pointer}}
.done-lbl{{font-family:monospace;font-size:12px;color:#3dffa0;margin-top:7px}}
.err-lbl {{font-family:monospace;font-size:12px;color:#ff4f4f; margin-top:7px}}
.footer{{margin-top:24px;font-family:monospace;font-size:11px;color:#55556a;text-align:center}}
</style></head>
<body>
<h1>Downloads</h1>
<div id="list"></div>
<p class="footer" id="footer"></p>
<script>
const JOBS = {jobs_json};
const isMobile = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent);
const state = {{}};
JOBS.forEach(id => {{ state[id] = {{status:'queued',title:id,percent:0,message:'Queued',track_info:''}}; }});
const triggered = {{}};

function esc(s){{ return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }}

function render(){{
  const list = document.getElementById('list');
  let done=0, err=0;
  list.innerHTML = JOBS.map(id => {{
    const j = state[id];
    const pct = Math.min(Math.round(j.percent||0),100);
    let cls = j.status==='done'?'is-done':j.status==='error'?'is-error':j.status==='downloading'?'is-active':'';
    let barCls = j.status==='done'?'done':j.status==='error'?'err':'';
    let bottom = '';
    if(j.status==='done'){{
      done++;
      if(isMobile){{
        bottom = `<a class="save-btn" href="/serve-job/${{id}}">Tap to Save</a>`;
      }} else {{
        bottom = `<p class="done-lbl">Saved to Downloads</p>`;
      }}
    }} else if(j.status==='error'){{
      err++;
      bottom = `<p class="err-lbl">Failed: ${{esc(j.message||'Unknown error')}}</p>`;
    }} else {{
      bottom = `<div class="bw"><div class="bar ${{barCls}}" style="width:${{pct}}%"></div></div>
                <p class="status">${{esc(j.message||'Processing...')}}</p>
                <p class="track">${{esc(j.track_info||'')}}</p>`;
    }}
    return `<div class="item ${{cls}}">
      <div class="title">${{esc(j.title||id)}}</div>
      ${{bottom}}
    </div>`;
  }}).join('');
  const total=JOBS.length;
  const f=document.getElementById('footer');
  if(done+err===total){{
    f.textContent = done===total?'All downloads complete. You can close this tab.'
                                :`${{done}} downloaded, ${{err}} failed.`;
  }} else {{
    f.textContent = `${{done+err}} of ${{total}} complete`;
  }}
}}

function autoDownload(jobId){{
  if(isMobile || triggered[jobId]) return;
  triggered[jobId] = true;
  const a = document.createElement('a');
  a.href = '/serve-job/' + jobId;
  a.download = '';
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  setTimeout(() => a.remove(), 2000);
}}

async function pollJob(jobId){{
  while(true){{
    await new Promise(r=>setTimeout(r,1000));
    try{{
      const r = await fetch('/job/'+jobId);
      if(!r.ok){{
        state[jobId] = {{...state[jobId], status:'error', message:'Job not found'}};
        render(); break;
      }}
      const j = await r.json();
      state[jobId] = j;
      render();
      if(j.status==='done'){{ autoDownload(jobId); break; }}
      if(j.status==='error'){{ break; }}
    }} catch(e){{ await new Promise(r=>setTimeout(r,2000)); }}
  }}
}}

render();
JOBS.forEach(pollJob);
</script></body></html>"""
    return HTMLResponse(html)


@app.get("/preview")
async def preview(url: str):
    try:
        return await asyncio.get_running_loop().run_in_executor(executor, preview_url, url)
    except Exception as exc:
        log.warning("[WARN] preview failed: error=%s", exc)
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/download")
async def start_download(req: DownloadRequest, request: Request):
    """Start one job per comma-separated URL."""
    ip = request.client.host
    if not check_rate_limit(ip):
        raise HTTPException(status_code=429, detail="Rate limit reached. Try again later.")

    urls = [u.strip() for u in req.url.split(",") if u.strip()]
    if not urls:
        raise HTTPException(status_code=400, detail="No valid URLs provided.")
    for url in urls:
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail=f"Invalid URL: {url}")

    job_ids = [_enqueue_job(url, req.mode, req.quality, req.audio_fmt) for url in urls]

    clean_old_jobs()
    return {"job_ids": job_ids, "count": len(job_ids)}


@app.post("/schedule")
async def schedule_download(req: ScheduleRequest, request: Request):
    ip = request.client.host
    if not check_rate_limit(ip):
        raise HTTPException(status_code=429, detail="Rate limit reached.")
    if not req.url.strip().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Invalid URL.")
    if req.run_at <= time.time():
        raise HTTPException(status_code=400, detail="Scheduled time must be in the future.")
    sched_id = str(uuid.uuid4())
    scheduled[sched_id] = {
        "url": req.url.strip(), "mode": req.mode,
        "quality": req.quality, "audio_fmt": req.audio_fmt, "run_at": req.run_at,
    }
    return {"sched_id": sched_id, "run_at": req.run_at}


@app.get("/scheduled")
def list_scheduled():
    return {"scheduled": scheduled}


@app.delete("/scheduled/{sched_id}")
def cancel_scheduled(sched_id: str):
    if sched_id not in scheduled:
        raise HTTPException(status_code=404, detail="Scheduled job not found")
    del scheduled[sched_id]
    return {"status": "cancelled"}


@app.post("/update-ytdlp")
async def update_ytdlp():
    return await asyncio.get_running_loop().run_in_executor(executor, _do_ytdlp_update)


def _run_download(job_id: str, url: str, mode: str, quality: str, audio_fmt: str) -> None:
    jobs[job_id]["status"]  = "downloading"
    jobs[job_id]["message"] = "Starting..."

    def progress_hook(d: dict) -> None:
        pct        = d.get("percent", 0) or 0
        downloaded = d.get("downloaded_bytes", 0) or 0
        total      = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        jobs[job_id]["percent"]    = round(pct, 1)
        jobs[job_id]["speed"]      = d.get("speed", 0) or 0
        jobs[job_id]["track_info"] = d.get("track_info", "")
        if total and downloaded:
            jobs[job_id]["message"] = f"{downloaded/1_000_000:.1f} / {total/1_000_000:.1f} MB"
        elif downloaded:
            jobs[job_id]["message"] = f"{downloaded/1_000_000:.1f} MB"

    failed = {"percent": 0, "speed": 0, "track_info": "", "files": []}
    try:
        result = download(
            url, mode=mode, quality=quality,
            audio_fmt=audio_fmt, progress_hook=progress_hook,
        )
    except Exception as exc:
        log.error("[ERROR] download failed: job_id=%s error=%s", job_id, exc)
        jobs[job_id].update({"status": "error", "message": str(exc), **failed})
        return

    if result.get("status") == "done":
        jobs[job_id].update({
            "status": "done", "title": result.get("title", url),
            "percent": 100, "message": result.get("message", "Complete"),
            "type": result.get("type", mode),
            "speed": 0, "track_info": "",
            "files": result.get("files", []),
        })
    else:
        log.error("[ERROR] download failed: job_id=%s error=%s", job_id, result.get("message"))
        jobs[job_id].update({
            "status": "error", "message": result.get("message", "Download failed"), **failed,
        })


@app.get("/job/{job_id}")
def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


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
            if job["status"] in ("done", "error"):
                break
            await asyncio.sleep(0.5)
    except (WebSocketDisconnect, RuntimeError):
        log.info("[INFO] websocket client left: job_id=%s", job_id)
    finally:
        try:
            await websocket.close()
        except RuntimeError:
            log.info("[INFO] websocket already closed: job_id=%s", job_id)


@app.get("/")
def root():
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))


app.mount("/", StaticFiles(directory=FRONTEND_DIR), name="static")
