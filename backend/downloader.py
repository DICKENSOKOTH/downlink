"""Downlink download engine: wraps yt-dlp, ffmpeg and direct HTTP downloads."""

import logging
import mimetypes
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

import requests
import yt_dlp

log = logging.getLogger("downlink.downloader")

DOWNLOAD_DIR = os.environ.get("DOWNLINK_DOWNLOAD_DIR") or str(Path.home() / "Downloads" / "Downlink")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

PROXY: Optional[str] = os.environ.get("DOWNLINK_PROXY") or None
JS_RUNTIME: Optional[str] = os.environ.get("DOWNLINK_JS_RUNTIME") or None

TIKTOK_FOLDER          = "TikTok"
YOUTUBE_SINGLES_FOLDER = "YouTube"

DIRECT_EXTS = {
    "pdf","zip","rar","7z","tar","gz","bz2","exe","dmg","apk","msi","deb",
    "mp3","mp4","mkv","avi","mov","webm","flv","wmv","m4a","aac","ogg",
    "wav","flac","opus","jpg","jpeg","png","gif","webp","bmp",
    "docx","xlsx","pptx","doc","xls","ppt","csv","epub","mobi",
}

VIDEO_DOMAINS = [
    "youtube.com","youtu.be","music.youtube.com",
    "vimeo.com","twitch.tv","tiktok.com","vm.tiktok.com","vt.tiktok.com",
    "dailymotion.com","twitter.com","x.com","instagram.com","facebook.com",
    "reddit.com","streamable.com","rumble.com","odysee.com","bitchute.com",
]
VIDEO_PATH_HINTS = [".m3u8",".m3u","/stream","/watch","/video","/play"]

# web clients first because a home IP does not need the PO-token clients
YOUTUBE_CLIENTS: list[Optional[str]] = [None, "mweb", "android_vr", "tv"]

TIKTOK_API_HOSTS = [
    "api22-normal-c-useast2a.tiktokv.com",
    "api19-normal-c-useast1a.tiktokv.com",
    "api16-normal-c-useast1a.tiktokv.com",
    "api16-normal-useast5.tiktokv.com",
]

VIDEO_FORMAT_MAP = {
    "best":  "bestvideo+bestaudio/best",
    "4k":    "bestvideo[height<=2160]+bestaudio/best",
    "1440p": "bestvideo[height<=1440]+bestaudio/best",
    "1080p": "bestvideo[height<=1080]+bestaudio/best",
    "720p":  "bestvideo[height<=720]+bestaudio/best",
}

AUDIO_FORMAT_MAP = {
    "mp3":  ("mp3",  "320", "mp3"),
    "flac": ("flac", "0",   "flac"),
    "wav":  ("wav",  "0",   "wav"),
    "opus": ("opus", "0",   "opus"),
    "aac":  ("aac",  "0",   "m4a"),
    "alac": ("alac", "0",   "m4a"),
}

CHUNK_SIZE      = 65536
FRAGMENTS_MIN     = 1
FRAGMENTS_MAX     = 16
FRAGMENTS_DEFAULT = 4
REQUEST_TIMEOUT = 60
PROBE_TIMEOUT   = 10
PLAYLIST_MAX    = 9999
NO_FORMATS_MESSAGE = "No video formats were found for this link."
NOTHING_SAVED_MESSAGE = "Nothing was saved from this link. Open the activity log to see why, then retry."
MIX_PREFIX      = "RD"


def fragment_setting(raw: Optional[str]) -> int:
    """Return the number of fragments to download at once, from DOWNLINK_FRAGMENTS."""
    if raw is None or raw == "":
        return FRAGMENTS_DEFAULT
    if not raw.isascii() or not raw.isdigit() or not FRAGMENTS_MIN <= int(raw) <= FRAGMENTS_MAX:
        raise RuntimeError(f"DOWNLINK_FRAGMENTS must be a whole number from {FRAGMENTS_MIN} to {FRAGMENTS_MAX}.")
    return int(raw)


FRAGMENTS = fragment_setting(os.environ.get("DOWNLINK_FRAGMENTS"))

_UNSAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _data_dir() -> str:
    override = os.environ.get("DOWNLINK_DATA_DIR")
    if override:
        return override
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return os.path.join(base, "Downlink")


DATA_DIR = _data_dir()


def cookies_path() -> str:
    return os.path.join(DATA_DIR, "cookies.txt")


def has_cookies() -> bool:
    path = cookies_path()
    return os.path.isfile(path) and os.path.getsize(path) > 0


def _find_ffmpeg() -> Optional[str]:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        log.warning("[WARN] bundled ffmpeg unavailable, trying PATH: error=%s", exc)
        return shutil.which("ffmpeg")


FFMPEG = _find_ffmpeg()


class JobCancelled(BaseException):
    """Raised from a progress hook to stop a download; it skips every except Exception fallback."""


PARTIAL_FILE_PATTERN = re.compile(r"\.(part|ytdl)$|\.f\d+\.[A-Za-z0-9]+(\.part)?$")


def remove_partial_files(since_ts: float) -> int:
    """Delete unfinished download files written after since_ts and return how many were removed."""
    removed = 0
    for root, _, names in os.walk(DOWNLOAD_DIR):
        for name in names:
            path = os.path.join(root, name)
            try:
                if PARTIAL_FILE_PATTERN.search(name) and os.path.getmtime(path) >= since_ts - 2:
                    os.remove(path)
                    removed += 1
            except OSError as exc:
                log.warning("[WARN] partial file not removed: path=%s error=%s", path, exc)
    return removed


def _friendly_error(raw: str) -> str:
    """Turn yt-dlp's raw errors into plain, actionable messages."""
    r = raw.lower()
    if "ffmpeg" in r and ("not found" in r or "not installed" in r):
        return "ffmpeg was not found. Reinstall Downlink and try again."
    if "sign in" in r or re.search(r"\bbot\b", r) or "cookies" in r:
        return (
            "YouTube requires authentication. "
            "Upload your browser cookies in Settings and try again."
        )
    if "429" in r or "too many requests" in r:
        return "YouTube is rate-limiting this IP. Wait a few minutes then try again."
    if "private video" in r or "private" in r:
        return "This video is private and cannot be downloaded."
    if "no video formats" in r or "requested format" in r:
        return "No downloadable formats were found for this video. Try again in a moment, or install the latest Downlink release."
    if "not available" in r or "unavailable" in r:
        return "This video is unavailable (deleted, region-locked, or age-restricted)."
    if "403" in r:
        return "Access denied. The video may be age-restricted or region-locked."
    if "404" in r or "not found" in r:
        return "Video not found. Check the URL is correct and the video exists."
    if "unsupported url" in r:
        return "This URL is not supported. Downlink supports YouTube, TikTok, Vimeo, and 1000+ other sites."
    if "timeout" in r or "socket" in r or "connection" in r:
        return "Connection timed out. Check your internet connection and try again."
    return raw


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
        r = requests.head(url, headers={"User-Agent": "Mozilla/5.0"},
                          timeout=PROBE_TIMEOUT, allow_redirects=True)
    except requests.RequestException as exc:
        log.warning("[WARN] url probe failed, falling back to yt-dlp: error=%s", exc)
        return "ydlp"
    if "filename" in r.headers.get("Content-Disposition", ""):
        return "file"
    ct = r.headers.get("Content-Type", "")
    if "text/html" in ct:
        return "ydlp"
    if any(t in ct for t in ["application/", "video/", "audio/", "image/"]):
        return "file"
    return "ydlp"


def clean_folder_name(name: str) -> str:
    name = re.sub(r'^(album|playlist|ep|single)\s*[-:]\s*', '', name, flags=re.IGNORECASE)
    return name.strip()


def safe_name(name: str) -> str:
    return _UNSAFE_NAME.sub('-', name).strip()


def build_playlist_folder(info: dict) -> str:
    title  = info.get("playlist_title") or info.get("playlist") or info.get("title") or "Unknown"
    artist = (info.get("uploader") or info.get("channel") or
              info.get("artist")   or info.get("creator") or "")
    if not artist and info.get("entries"):
        first = next((e for e in info["entries"] if e), None)
        if first:
            artist = (first.get("artist") or first.get("uploader") or
                      first.get("channel") or first.get("creator") or "")
    artist = re.sub(r'\s*-\s*Topic$', '', artist, flags=re.IGNORECASE).strip()
    title  = clean_folder_name(title)
    folder = f"{title} - {artist}" if artist and artist.lower() not in title.lower() else title
    return safe_name(folder)


class _YtdlpLogger:
    """Feeds yt-dlp messages to the activity log with level tags."""

    def __init__(self, log_hook: Callable[[str], None]):
        self._hook = log_hook

    def debug(self, msg: str) -> None:
        if not msg.startswith("[debug]"):
            self._hook(msg.strip())

    def info(self, msg: str) -> None:
        self._hook(msg.strip())

    def warning(self, msg: str) -> None:
        self._hook(f"[WARN] {msg.strip()}")

    def error(self, msg: str) -> None:
        self._hook(f"[ERROR] {msg.strip()}")


def _engine_opts() -> dict:
    opts = {"js_runtimes": {"node": {"path": JS_RUNTIME} if JS_RUNTIME else {}}}
    if has_cookies():
        opts["cookiefile"] = cookies_path()
    if PROXY:
        opts["proxy"] = PROXY
    if FFMPEG:
        opts["ffmpeg_location"] = FFMPEG
    return opts


def _base_opts(progress_hook: Optional[Callable], log_hook: Optional[Callable] = None) -> dict:
    opts = {
        "noplaylist":                 False,
        "ignoreerrors":               True,
        "skip_unavailable_fragments": True,
        "quiet":                      True,
        "no_warnings":                False,
        "socket_timeout":             30,
        "retries":                    5,
        "fragment_retries":           5,
        "concurrent_fragment_downloads": FRAGMENTS,
        "retry_sleep_functions": {
            "http":     lambda n: min(2 ** n, 16),
            "fragment": lambda n: min(2 ** n, 16),
        },
        "file_access_retries": 3,
        **_engine_opts(),
    }
    if log_hook:
        opts["logger"] = _YtdlpLogger(log_hook)
    if progress_hook:
        opts["progress_hooks"] = [progress_hook]
    return opts


def _outtmpl(folder: Optional[str], single: bool) -> str:
    prefix = f"{DOWNLOAD_DIR}/{folder}/" if folder else f"{DOWNLOAD_DIR}/"
    index  = "%(playlist_index)s - " if folder and not single else ""
    return f"{prefix}{index}%(title).100s.%(ext)s"


def build_video_opts(
    quality: str,
    progress_hook: Optional[Callable],
    extra_extractor_args: Optional[dict] = None,
    folder: Optional[str] = None,
    single: bool = False,
    log_hook: Optional[Callable] = None,
) -> dict:
    fmt       = VIDEO_FORMAT_MAP.get(quality, VIDEO_FORMAT_MAP["best"])
    container = "mkv" if quality in ("4k", "1440p") else "mp4"
    opts = _base_opts(progress_hook, log_hook)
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
    log_hook: Optional[Callable] = None,
) -> dict:
    codec, quality, _ = AUDIO_FORMAT_MAP.get(fmt, AUDIO_FORMAT_MAP["mp3"])
    opts = _base_opts(progress_hook, log_hook)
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
    log_hook: Optional[Callable] = None,
) -> dict:
    opts = _base_opts(progress_hook, log_hook)
    opts.update({
        "outtmpl":             _outtmpl(folder, True),
        "format":              "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "remux_video":         "mp4",
    })
    if extra_extractor_args:
        opts["extractor_args"] = extra_extractor_args
    return opts


def _make_ea(client: Optional[str]) -> dict:
    return {"youtube": {"player_client": [client]}} if client else {}


def _wants_single_video(url: str) -> bool:
    """True for a YouTube video link that has no real playlist attached; auto-generated mixes (RD) are ignored."""
    parts = urlparse(url)
    host  = (parts.hostname or "").lower()
    is_youtube = host == "youtube.com" or host.endswith(".youtube.com")
    if host == "youtu.be":
        names_video = bool(parts.path.strip("/"))
    else:
        names_video = is_youtube and parts.path == "/watch" and "v" in parse_qs(parts.query)
    playlist_id = (parse_qs(parts.query).get("list") or [""])[0]
    return names_video and (not playlist_id or playlist_id.startswith(MIX_PREFIX))


def _record_output(d: dict, collected: list) -> None:
    if d.get("status") != "finished":
        return
    info  = d.get("info_dict", {})
    fname = info.get("filepath") or d.get("filename") or info.get("filename")
    if fname and os.path.exists(str(fname)):
        rel = os.path.relpath(str(fname), DOWNLOAD_DIR)
        if rel not in collected and not rel.startswith(".."):
            collected.append(rel)


def _make_collector(collected: list) -> Callable[[dict], None]:
    def _pp_hook(d: dict) -> None:
        _record_output(d, collected)
    return _pp_hook


def _reported_files(info: dict) -> list:
    """List the files yt-dlp says it produced that exist in the downloads folder, including ones it skipped as already saved."""
    found = []
    for item in [info, *(e for e in info.get("entries") or [] if e)]:
        for produced in item.get("requested_downloads") or []:
            path = produced.get("filepath")
            if not path or not os.path.isfile(path):
                continue
            rel = os.path.relpath(path, DOWNLOAD_DIR)
            if not rel.startswith("..") and rel not in found:
                found.append(rel)
    return found


def _playlist_result(info: Optional[dict], mode: str, collected: list) -> dict:
    if info is None:
        return {"status": "error",
                "message": "yt-dlp returned no data. The content may be private or unavailable."}
    files = collected[:] or _reported_files(info)
    if not info.get("entries"):
        if not files:
            return {"status": "error", "message": NOTHING_SAVED_MESSAGE}
        return {"status": "done", "type": mode, "title": info.get("title", "video"), "files": files}
    entries   = list(info["entries"])
    total     = len(entries)
    succeeded = sum(1 for e in entries if e is not None)
    failed    = total - succeeded
    title     = info.get("title") or info.get("playlist_title") or "Playlist"
    if succeeded == 0:
        return {"status": "error",
                "message": f"All {total} tracks failed. Upload cookies in Settings if this is a private playlist."}
    if not files:
        return {"status": "error", "message": NOTHING_SAVED_MESSAGE}
    msg = f"Downloaded {succeeded} of {total}" + (f" - {failed} skipped" if failed else "")
    return {"status": "done", "type": mode, "title": title, "message": msg, "files": files}


def _scan_new_files(since_ts: float) -> list:
    """Collect files modified after since_ts, for when the hooks miss a file."""
    found = []
    try:
        for root, _, fnames in os.walk(DOWNLOAD_DIR):
            for fname in fnames:
                fpath = os.path.join(root, fname)
                try:
                    modified = os.path.getmtime(fpath)
                except OSError as exc:
                    log.warning("[WARN] file skipped during scan: path=%s error=%s", fpath, exc)
                    continue
                rel = os.path.relpath(fpath, DOWNLOAD_DIR)
                if modified >= since_ts - 2 and not rel.startswith("..") and rel not in found:
                    found.append(rel)
    except OSError as exc:
        log.warning("[WARN] download folder scan failed: error=%s", exc)
    return found


def download_youtube(
    url: str, mode: str, quality_or_fmt: str,
    progress_hook: Optional[Callable] = None,
    log_hook: Optional[Callable] = None,
) -> dict:
    last_error = "Unknown error"
    single_only = _wants_single_video(url)

    for client in YOUTUBE_CLIENTS:
        try:
            ea = _make_ea(client)

            if log_hook:
                log_hook(f"Trying client: {client or 'default'}")

            probe_opts = {
                **_base_opts(None, log_hook),
                "quiet":          True,
                "noplaylist":     single_only,
                "playlistend":    1,
                "extractor_args": ea,
            }
            folder    = YOUTUBE_SINGLES_FOLDER
            is_single = True
            try:
                with yt_dlp.YoutubeDL(probe_opts) as ydl:
                    meta = ydl.extract_info(url, download=False)
                if meta:
                    if log_hook:
                        log_hook(f"Found: {meta.get('title', 'Unknown')}")
                    if bool(meta.get("entries")) or meta.get("_type") == "playlist":
                        is_single = False
                        folder    = build_playlist_folder(meta)
                        if log_hook:
                            log_hook(f"Playlist detected: {folder}")
            except yt_dlp.utils.YoutubeDLError as exc:
                log.warning("[WARN] metadata probe failed, treating as single: client=%s error=%s", client, exc)

            track_total   = [None]
            track_current = [0]

            if not is_single:
                try:
                    flat_opts = {**probe_opts, "extract_flat": True, "playlistend": PLAYLIST_MAX}
                    with yt_dlp.YoutubeDL(flat_opts) as ydl:
                        flat = ydl.extract_info(url, download=False)
                    if flat and flat.get("entries"):
                        track_total[0] = len(list(flat["entries"]))
                        if log_hook:
                            log_hook(f"Tracks to download: {track_total[0]}")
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
                    if log_hook:
                        log_hook(f"Processing track {track_current[0]}: {os.path.basename(d.get('filename', ''))}")
                    if original_hook and track_total[0]:
                        original_hook({
                            "status":     "downloading",
                            "percent":    0,
                            "track_info": f"Track {track_current[0]} of {track_total[0]}",
                        })
                _record_output(d, collected)

            opts = (build_audio_opts(quality_or_fmt, counting_hook, ea, folder, is_single, log_hook)
                    if mode == "audio" else
                    build_video_opts(quality_or_fmt, counting_hook, ea, folder, is_single, log_hook))
            opts["postprocessor_hooks"] = [pp_hook]
            opts["noplaylist"] = single_only

            if log_hook:
                log_hook(f"Starting download into {folder}/")

            start_ts = time.time()
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)

            if info is None:
                raise RuntimeError(NO_FORMATS_MESSAGE)

            if not collected:
                collected = _scan_new_files(start_ts) or _reported_files(info)
            if not collected:
                raise RuntimeError(NOTHING_SAVED_MESSAGE)

            # drops intermediate files such as the .webm left before conversion
            expected_ext = AUDIO_FORMAT_MAP.get(quality_or_fmt, AUDIO_FORMAT_MAP["mp3"])[2]
            if mode == "audio" and len(collected) > 1:
                matched = [f for f in collected if f.lower().endswith(f".{expected_ext}")]
                if matched:
                    collected = matched

            if log_hook:
                log_hook(f"[OK] Download complete: {len(collected)} file(s)")

            return _playlist_result(info, mode, collected)

        except Exception as e:
            last_error = str(e)
            if log_hook:
                log_hook(f"[WARN] Client {client} failed: {last_error[:120]}")
            if "Unsupported URL" in last_error:
                break

    raise Exception(_friendly_error(last_error))


def download_tiktok(
    url: str, mode: str, quality_or_fmt: str,
    progress_hook: Optional[Callable] = None,
    log_hook: Optional[Callable] = None,
) -> dict:
    last_error = "Unknown error"
    for api_host in TIKTOK_API_HOSTS:
        try:
            ea = {"tiktok": {"api_hostname": [api_host]}}
            collected = []
            opts = (build_audio_opts(quality_or_fmt, progress_hook, ea, TIKTOK_FOLDER, True, log_hook)
                    if mode == "audio" else
                    build_tiktok_video_opts(quality_or_fmt, progress_hook, ea, TIKTOK_FOLDER, log_hook))
            opts["postprocessor_hooks"] = [_make_collector(collected)]
            start_ts = time.time()
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            if not collected:
                collected = _scan_new_files(start_ts)
            return _playlist_result(info, mode, collected)
        except Exception as e:
            last_error = str(e)
            if any(x in last_error for x in [
                "Unsupported URL", "account is private",
                "This video is unavailable", "does not exist",
            ]):
                break
    raise Exception(_friendly_error(last_error))


def download_generic_video(
    url: str, mode: str, quality_or_fmt: str,
    progress_hook: Optional[Callable] = None,
    log_hook: Optional[Callable] = None,
) -> dict:
    ea        = {}
    collected = []
    opts = (build_audio_opts(quality_or_fmt, progress_hook, ea, None, True, log_hook)
            if mode == "audio" else
            build_video_opts(quality_or_fmt, progress_hook, ea, None, True, log_hook))
    opts["postprocessor_hooks"] = [_make_collector(collected)]

    start_ts = time.time()
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    if not collected:
        collected = _scan_new_files(start_ts)
    return _playlist_result(info, mode, collected)


def _get_filename(r: requests.Response, url: str) -> str:
    cd = r.headers.get("Content-Disposition", "")
    fname = ""
    if "filename=" in cd:
        fname = cd.split("filename=")[-1].strip().strip('"\'').split(";")[0].strip()
    if not fname:
        fname = url.split("?")[0].rstrip("/").split("/")[-1]
        if not fname or "." not in fname:
            ct  = r.headers.get("Content-Type", "").split(";")[0].strip()
            ext = (mimetypes.guess_extension(ct) or "").replace(".jpe", ".jpg")
            fname = (fname or "download") + ext
    # the name comes from the server, so keep only the last path segment
    fname = safe_name(fname.replace("\\", "/").split("/")[-1])
    return fname if fname not in ("", ".", "..") else "download"


def download_file(url: str, progress_hook: Optional[Callable] = None) -> dict:
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "*/*", "Accept-Encoding": "identity"}
    proxies = {"http": PROXY, "https": PROXY} if PROXY else None
    with requests.get(url, stream=True, headers=headers, timeout=REQUEST_TIMEOUT, proxies=proxies) as r:
        r.raise_for_status()
        if "text/html" in r.headers.get("Content-Type", ""):
            raise Exception("Server returned an HTML page instead of a file.")
        filename   = _get_filename(r, url)
        path       = os.path.join(DOWNLOAD_DIR, filename)
        total      = int(r.headers.get("Content-Length", 0))
        downloaded = 0
        try:
            with open(path, "wb") as f:
                for chunk in r.iter_content(chunk_size=CHUNK_SIZE):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if progress_hook:
                            progress_hook({
                                "status":           "downloading",
                                "downloaded_bytes": downloaded,
                                "total_bytes":      total,
                                "percent":          round(downloaded / total * 100, 1) if total else 0,
                                "track_info":       "",
                            })
        except JobCancelled:
            Path(path).unlink(missing_ok=True)
            raise
    return {"status": "done", "type": "file", "title": filename, "files": [filename]}


def preview_url(url: str) -> dict:
    opts = {
        "quiet":          True,
        "playlistend":    1,
        "noplaylist":     _wants_single_video(url),
        **_engine_opts(),
    }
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
        "count":       (info.get("playlist_count") or len(entries)) if entries else 1,
        "url":         url,
    }


def get_storage_info() -> dict:
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    files = []
    total_bytes = 0
    try:
        for root, _, filenames in os.walk(DOWNLOAD_DIR):
            for name in sorted(filenames):
                path = os.path.join(root, name)
                if os.path.isfile(path):
                    size = os.path.getsize(path)
                    total_bytes += size
                    files.append({"name": os.path.relpath(path, DOWNLOAD_DIR), "size": size})
    except OSError as exc:
        log.warning("[WARN] storage scan incomplete: folder=%s error=%s", DOWNLOAD_DIR, exc)
    files.sort(key=lambda f: f["name"].lower())
    try:
        disk = shutil.disk_usage(DOWNLOAD_DIR)
        disk_free, disk_total = disk.free, disk.total
    except OSError as exc:
        log.warning("[WARN] disk usage unavailable: folder=%s error=%s", DOWNLOAD_DIR, exc)
        disk_free, disk_total = 0, 1
    return {
        "files":       files,
        "total_bytes": total_bytes,
        "disk_free":   disk_free,
        "disk_total":  disk_total,
        "folder":      DOWNLOAD_DIR,
    }


def download(
    url: str,
    mode: str = "video",
    quality: str = "best",
    audio_fmt: str = "mp3",
    progress_hook: Optional[Callable] = None,
    log_hook: Optional[Callable] = None,
) -> dict:
    kind = detect_type(url)
    if kind == "probe":
        kind = probe_url(url)
    url_lower      = url.lower()
    quality_or_fmt = audio_fmt if mode == "audio" else quality

    if log_hook:
        log_hook(f"URL type detected: {kind}")

    if kind == "file":
        try:
            return download_file(url, progress_hook)
        except Exception as e:
            return {"status": "error", "message": _friendly_error(str(e))}

    if kind in ("video", "ydlp"):
        try:
            if "youtu" in url_lower:
                return download_youtube(url, mode, quality_or_fmt, progress_hook, log_hook)
            if "tiktok.com" in url_lower:
                return download_tiktok(url, mode, quality_or_fmt, progress_hook, log_hook)
            return download_generic_video(url, mode, quality_or_fmt, progress_hook, log_hook)
        except Exception as e:
            try:
                return download_file(url, progress_hook)
            except Exception as fallback_exc:
                log.warning("[WARN] direct download fallback failed: error=%s", fallback_exc)
                return {"status": "error", "message": _friendly_error(str(e))}

    return {"status": "error", "message": "Unrecognised URL."}
