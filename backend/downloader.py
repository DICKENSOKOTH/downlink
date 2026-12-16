"""Fetchr download engine: every download function returns a result dict with relative file paths."""

import logging
import mimetypes
import os
import re
import shutil
from pathlib import Path
from typing import Callable, Optional

import requests
import yt_dlp

log = logging.getLogger("fetchr.downloader")

DOWNLOAD_DIR = str(Path.home() / "Downloads" / "Fetchr")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

PROXY: Optional[str] = os.environ.get("FETCHR_PROXY", None)

TIKTOK_FOLDER          = "TikTok"
YOUTUBE_SINGLES_FOLDER = "YouTube"

DIRECT_EXTS = {
    "pdf","zip","rar","7z","tar","gz","bz2","exe","dmg","apk","msi","deb",
    "mp3","mp4","mkv","avi","mov","webm","flv","wmv","m4a","aac","ogg",
    "wav","flac","opus","jpg","jpeg","png","gif","webp","bmp",
    "docx","xlsx","pptx","doc","xls","ppt","csv","epub","mobi",
}

VIDEO_DOMAINS = [
    "youtube.com","youtu.be","vimeo.com","twitch.tv",
    "tiktok.com","vm.tiktok.com","vt.tiktok.com",
    "dailymotion.com","twitter.com","x.com",
    "instagram.com","facebook.com","reddit.com",
    "streamable.com","rumble.com","odysee.com","bitchute.com",
]
VIDEO_PATH_HINTS = [".m3u8",".m3u","/stream","/watch","/video","/play"]

YOUTUBE_CLIENTS_NO_COOKIES   = ["tv_embedded","web_creator","android","ios"]
YOUTUBE_CLIENTS_WITH_COOKIES = ["tv_embedded","web","web_creator","mweb"]

TIKTOK_API_HOSTS = [
    "api22-normal-c-useast2a.tiktokv.com",
    "api19-normal-c-useast1a.tiktokv.com",
    "api16-normal-c-useast1a.tiktokv.com",
    "api16-normal-useast5.tiktokv.com",
]

VIDEO_FORMAT_MAP = {
    "best":  "bestvideo+bestaudio/best",
    "4k":    "bestvideo[height<=2160][vcodec^=vp9]+bestaudio/bestvideo[height<=2160][vcodec^=av01]+bestaudio/bestvideo[height<=2160]+bestaudio",
    "1440p": "bestvideo[height<=1440][vcodec^=vp9]+bestaudio/bestvideo[height<=1440][vcodec^=av01]+bestaudio/bestvideo[height<=1440]+bestaudio",
    "1080p": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio",
    "720p":  "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio",
}

AUDIO_FORMAT_MAP = {
    "mp3":  ("mp3",  "320", "mp3"),
    "flac": ("flac", "0",   "flac"),
    "wav":  ("wav",  "0",   "wav"),
    "opus": ("opus", "0",   "opus"),
    "aac":  ("aac",  "0",   "m4a"),
    "alac": ("alac", "0",   "m4a"),
}


def _cookies_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "cookies.txt")


def _has_cookies() -> bool:
    path = _cookies_path()
    return os.path.isfile(path) and os.path.getsize(path) > 0


def _youtube_clients() -> list[str]:
    return YOUTUBE_CLIENTS_WITH_COOKIES if _has_cookies() else YOUTUBE_CLIENTS_NO_COOKIES


def detect_type(url: str) -> str:
    clean = url.split("?")[0].lower()
    ext   = clean.split(".")[-1]
    if ext in DIRECT_EXTS:
        return "file"
    for d in VIDEO_DOMAINS:
        if d in url.lower():
            return "video"
    for h in VIDEO_PATH_HINTS:
        if h in clean:
            return "video"
    return "probe"


def probe_url(url: str) -> str:
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        r = requests.head(url, headers=headers, timeout=10, allow_redirects=True)
    except requests.RequestException as exc:
        log.warning("[WARN] url probe failed, falling back to yt-dlp: error=%s", exc)
        return "ydlp"
    if "filename" in r.headers.get("Content-Disposition", ""):
        return "file"
    ct = r.headers.get("Content-Type", "")
    if "text/html" in ct:
        return "ydlp"
    if any(t in ct for t in ["application/","video/","audio/","image/"]):
        return "file"
    return "ydlp"


def clean_folder_name(name: str) -> str:
    name = re.sub(r'^(album|playlist|ep|single)\s*[-:]\s*', '', name, flags=re.IGNORECASE)
    return name.strip()


def safe_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', '-', name).strip()


def build_playlist_folder(info: dict) -> str:
    title  = info.get("playlist_title") or info.get("playlist") or info.get("title") or "Unknown"
    artist = (
        info.get("uploader") or info.get("channel") or
        info.get("artist")   or info.get("creator") or ""
    )
    if not artist and info.get("entries"):
        first = next((e for e in info["entries"] if e), None)
        if first:
            artist = (
                first.get("artist") or first.get("uploader") or
                first.get("channel") or first.get("creator") or ""
            )
    artist = re.sub(r'\s*-\s*Topic$', '', artist, flags=re.IGNORECASE).strip()
    title  = clean_folder_name(title)
    folder = f"{title} - {artist}" if artist and artist.lower() not in title.lower() else title
    return safe_folder(folder)


def _outtmpl(folder: Optional[str], single: bool) -> str:
    prefix = f"{DOWNLOAD_DIR}/{folder}/" if folder else f"{DOWNLOAD_DIR}/"
    index  = "%(playlist_index)s - " if folder and not single else ""
    return f"{prefix}{index}%(title).100s.%(ext)s"


def _base_opts(progress_hook: Optional[Callable]) -> dict:
    opts = {
        "noplaylist":                 False,
        "ignoreerrors":               True,
        "skip_unavailable_fragments": True,
        "quiet":                      True,
        "socket_timeout":             30,
        "retries":                    10,
        "fragment_retries":           10,
        "retry_sleep_functions": {
            "http":     lambda n: 2 ** n,
            "fragment": lambda n: 2 ** n,
        },
        "file_access_retries": 5,
        "js_runtimes":         {"node": {}},
        "remote_components":   {"ejs:github"},
    }
    if _has_cookies():
        opts["cookiefile"] = _cookies_path()
    if PROXY:
        opts["proxy"] = PROXY
    if progress_hook:
        opts["progress_hooks"] = [progress_hook]
    return opts


def build_video_opts(
    quality: str,
    progress_hook: Optional[Callable],
    extra_extractor_args: Optional[dict] = None,
    folder: Optional[str] = None,
    single: bool = False,
) -> dict:
    fmt       = VIDEO_FORMAT_MAP.get(quality, VIDEO_FORMAT_MAP["best"])
    container = "mkv" if quality in ("4k","1440p") else "mp4"
    opts = _base_opts(progress_hook)
    opts.update({
        "outtmpl":             _outtmpl(folder, single),
        "format":              fmt,
        "merge_output_format": container,
        "remux_video":         container,
    })
    if extra_extractor_args:
        opts["extractor_args"] = extra_extractor_args
    return opts


def build_audio_opts(
    fmt: str,
    progress_hook: Optional[Callable],
    extra_extractor_args: Optional[dict] = None,
    folder: Optional[str] = None,
    single: bool = False,
) -> dict:
    codec, quality, _ = AUDIO_FORMAT_MAP.get(fmt, AUDIO_FORMAT_MAP["mp3"])
    opts = _base_opts(progress_hook)
    opts.update({
        "outtmpl": _outtmpl(folder, single),
        "format":  "bestaudio/best",
        "postprocessors": [
            {
                "key":              "FFmpegExtractAudio",
                "preferredcodec":   codec,
                "preferredquality": quality,
            },
            {"key": "FFmpegMetadata"},
        ],
    })
    if extra_extractor_args:
        opts["extractor_args"] = extra_extractor_args
    return opts


def build_tiktok_video_opts(
    quality: str,
    progress_hook: Optional[Callable],
    extra_extractor_args: Optional[dict] = None,
    folder: Optional[str] = None,
) -> dict:
    opts = _base_opts(progress_hook)
    opts.update({
        "outtmpl":             _outtmpl(folder, True),
        "format":              "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "remux_video":         "mp4",
    })
    if extra_extractor_args:
        opts["extractor_args"] = extra_extractor_args
    return opts


def _make_ea(client: str) -> dict:
    return {"youtube": {"player_client": [client], "js_runtimes": ["nodejs"]}}


def _record_output(d: dict, collected: list) -> None:
    if d.get("status") == "finished" and d.get("filename"):
        rel = os.path.relpath(d["filename"], DOWNLOAD_DIR)
        if rel not in collected:
            collected.append(rel)


def _make_collector(collected: list) -> Callable[[dict], None]:
    def _pp_hook(d: dict) -> None:
        _record_output(d, collected)
    return _pp_hook


def _playlist_result(info: Optional[dict], mode: str, collected: list) -> dict:
    if info is None:
        return {"status": "error", "message": "yt-dlp returned no data. Content may be private, deleted, or region-locked."}

    files = collected[:]

    if not info.get("entries"):
        return {
            "status": "done",
            "type":   mode,
            "title":  info.get("title", "video"),
            "files":  files,
        }

    entries   = list(info["entries"])
    total     = len(entries)
    succeeded = sum(1 for e in entries if e is not None)
    failed    = total - succeeded
    title     = info.get("title") or info.get("playlist_title") or "Playlist"

    if succeeded == 0:
        return {"status": "error", "message": f"All {total} items failed to download."}

    msg = f"Downloaded {succeeded}/{total}" + (f" - {failed} skipped" if failed else "")
    return {
        "status":  "done",
        "type":    mode,
        "title":   title,
        "message": msg,
        "files":   files,
    }


def download_youtube(url: str, mode: str, quality_or_fmt: str,
                     progress_hook: Optional[Callable] = None) -> dict:
    last_error = "Unknown error"

    for client in _youtube_clients():
        try:
            ea = _make_ea(client)

            probe_opts = {
                **_base_opts(None),
                "quiet":          True,
                "noplaylist":     False,
                "playlistend":    1,
                "extractor_args": ea,
            }

            folder    = YOUTUBE_SINGLES_FOLDER
            is_single = True
            try:
                with yt_dlp.YoutubeDL(probe_opts) as ydl:
                    meta = ydl.extract_info(url, download=False)
                if meta and (bool(meta.get("entries")) or meta.get("_type") == "playlist"):
                    is_single = False
                    folder    = build_playlist_folder(meta)
            except yt_dlp.utils.YoutubeDLError as exc:
                log.warning("[WARN] metadata probe failed, treating as single: client=%s error=%s", client, exc)

            track_total   = [None]
            track_current = [0]

            if not is_single:
                try:
                    flat_opts = {**probe_opts, "extract_flat": True, "playlistend": 9999}
                    with yt_dlp.YoutubeDL(flat_opts) as ydl:
                        flat = ydl.extract_info(url, download=False)
                    if flat and flat.get("entries"):
                        track_total[0] = len(list(flat["entries"]))
                except yt_dlp.utils.YoutubeDLError as exc:
                    log.warning("[WARN] track count unavailable: client=%s error=%s", client, exc)

            original_hook = progress_hook

            def counting_hook(d: dict):
                if original_hook:
                    if track_total[0] and track_current[0]:
                        d["track_info"] = f"Track {track_current[0]} of {track_total[0]}"
                    else:
                        d.setdefault("track_info", "")
                    original_hook(d)

            collected = []

            def pp_hook(d: dict):
                # counts only the start of a file, not every postprocessor step
                if d.get("status") == "started" and "filename" in d:
                    track_current[0] += 1
                    if original_hook and track_total[0]:
                        original_hook({
                            "status":     "downloading",
                            "percent":    0,
                            "track_info": f"Track {track_current[0]} of {track_total[0]}",
                        })
                _record_output(d, collected)

            opts = (
                build_audio_opts(quality_or_fmt, counting_hook, ea, folder, single=is_single)
                if mode == "audio" else
                build_video_opts(quality_or_fmt, counting_hook, ea, folder, single=is_single)
            )
            opts["postprocessor_hooks"] = [pp_hook]

            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                return _playlist_result(info, mode, collected)

        except Exception as e:
            last_error = str(e)
            if "Unsupported URL" in last_error:
                break

    raise Exception(last_error)


def download_tiktok(url: str, mode: str, quality_or_fmt: str,
                    progress_hook: Optional[Callable] = None) -> dict:
    last_error = "Unknown error"
    for api_host in TIKTOK_API_HOSTS:
        try:
            ea = {
                "tiktok":  {"api_hostname": [api_host]},
                "youtube": {"js_runtimes": ["nodejs"]},
            }
            folder    = TIKTOK_FOLDER
            collected = []

            opts = (
                build_audio_opts(quality_or_fmt, progress_hook, ea, folder, single=True)
                if mode == "audio" else
                build_tiktok_video_opts(quality_or_fmt, progress_hook, ea, folder)
            )
            opts["postprocessor_hooks"] = [_make_collector(collected)]

            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                return _playlist_result(info, mode, collected)

        except Exception as e:
            last_error = str(e)
            if any(x in last_error for x in [
                "Unsupported URL","account is private",
                "This video is unavailable","does not exist",
            ]):
                break
    raise Exception(last_error)


def download_generic_video(url: str, mode: str, quality_or_fmt: str,
                           progress_hook: Optional[Callable] = None) -> dict:
    ea        = {"youtube": {"js_runtimes": ["nodejs"]}}
    collected = []
    opts      = (
        build_audio_opts(quality_or_fmt, progress_hook, ea, None, single=True)
        if mode == "audio" else
        build_video_opts(quality_or_fmt, progress_hook, ea, None, single=True)
    )
    opts["postprocessor_hooks"] = [_make_collector(collected)]

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        return _playlist_result(info, mode, collected)


def _get_filename(r: requests.Response, url: str) -> str:
    cd = r.headers.get("Content-Disposition", "")
    if "filename=" in cd:
        fname = cd.split("filename=")[-1].strip().strip('"\'').split(";")[0].strip()
        if fname:
            return fname
    fname = url.split("?")[0].rstrip("/").split("/")[-1]
    if not fname or "." not in fname:
        ct  = r.headers.get("Content-Type","").split(";")[0].strip()
        ext = mimetypes.guess_extension(ct) or ""
        ext = ext.replace(".jpe",".jpg")
        fname = (fname or "download") + ext
    return fname or "download"


def download_file(url: str, progress_hook: Optional[Callable] = None) -> dict:
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "*/*", "Accept-Encoding": "identity"}
    proxies = {"http": PROXY, "https": PROXY} if PROXY else None
    r = requests.get(url, stream=True, headers=headers, timeout=60, proxies=proxies)
    r.raise_for_status()
    if "text/html" in r.headers.get("Content-Type", ""):
        raise Exception("Server returned an HTML page instead of a file.")
    filename   = _get_filename(r, url)
    path       = os.path.join(DOWNLOAD_DIR, filename)
    total      = int(r.headers.get("Content-Length", 0))
    downloaded = 0
    with open(path, "wb") as f:
        for chunk in r.iter_content(chunk_size=65536):
            if chunk:
                f.write(chunk)
                downloaded += len(chunk)
                if progress_hook and total:
                    progress_hook({
                        "status":           "downloading",
                        "downloaded_bytes": downloaded,
                        "total_bytes":      total,
                        "percent":          round(downloaded / total * 100, 1),
                        "track_info":       "",
                    })
    return {"status": "done", "type": "file", "title": filename, "files": [filename]}


def preview_url(url: str) -> dict:
    opts = {
        "quiet":         True,
        "noplaylist":    False,
        "playlistend":   1,
        "js_runtimes":   {"node": {}},
        "remote_components": {"ejs:github"},
        "extractor_args": {
            "youtube": {"player_client": ["web"], "js_runtimes": ["nodejs"]},
        },
    }
    if _has_cookies():
        opts["cookiefile"] = _cookies_path()
    if PROXY:
        opts["proxy"] = PROXY
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if info is None:
        raise Exception("Could not fetch preview.")
    entries = list(info.get("entries") or [])
    return {
        "title":       info.get("title") or info.get("playlist_title") or "Unknown",
        "thumbnail":   info.get("thumbnail"),
        "duration":    info.get("duration"),
        "uploader":    info.get("uploader") or info.get("channel") or "",
        "is_playlist": bool(entries),
        "count":       len(entries) if entries else 1,
        "url":         url,
    }


def get_storage_info() -> dict:
    files = []
    total_bytes = 0
    try:
        for root, _dirs, filenames in os.walk(DOWNLOAD_DIR):
            for name in sorted(filenames):
                path = os.path.join(root, name)
                if os.path.isfile(path):
                    size = os.path.getsize(path)
                    total_bytes += size
                    rel = os.path.relpath(path, DOWNLOAD_DIR)
                    files.append({"name": rel, "size": size})
    except OSError as exc:
        log.warning("[WARN] storage scan incomplete: folder=%s error=%s", DOWNLOAD_DIR, exc)
    files.sort(key=lambda f: f["name"].lower())
    disk = shutil.disk_usage(DOWNLOAD_DIR)
    return {
        "files":       files,
        "total_bytes": total_bytes,
        "disk_free":   disk.free,
        "disk_total":  disk.total,
        "folder":      DOWNLOAD_DIR,
    }


def download(
    url: str,
    mode: str = "video",
    quality: str = "best",
    audio_fmt: str = "mp3",
    progress_hook: Optional[Callable] = None,
) -> dict:
    kind           = detect_type(url)
    if kind == "probe":
        kind       = probe_url(url)
    url_lower      = url.lower()
    quality_or_fmt = audio_fmt if mode == "audio" else quality

    if kind == "file":
        try:
            return download_file(url, progress_hook)
        except Exception as e:
            return {"status": "error", "message": str(e)}

    if kind in ("video", "ydlp"):
        try:
            if "youtu" in url_lower:
                return download_youtube(url, mode, quality_or_fmt, progress_hook)
            elif "tiktok.com" in url_lower:
                return download_tiktok(url, mode, quality_or_fmt, progress_hook)
            else:
                return download_generic_video(url, mode, quality_or_fmt, progress_hook)
        except Exception as e:
            try:
                return download_file(url, progress_hook)
            except Exception as fallback_exc:
                log.warning("[WARN] direct download fallback failed: error=%s", fallback_exc)
                return {"status": "error", "message": str(e)}

    return {"status": "error", "message": "Unrecognised URL."}
