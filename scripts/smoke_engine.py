"""Start the built engine and check that it serves /health only with the token and carries its own ffmpeg."""

import http.client
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "backend" / "dist"
ENGINE_DIR = DIST / "downlink-backend"
ENGINE_NAME = "downlink-backend.exe" if sys.platform == "win32" else "downlink-backend"
TOKEN_COOKIE = "downlink_token"
HOST = "127.0.0.1"
START_TIMEOUT_S = 90
POLL_S = 0.25
HEALTH_KEYS = ("status", "version", "ytdlp", "can_update")


class SmokeFailure(Exception):
    pass


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def get(port: int, path: str, token: str = ""):
    conn = http.client.HTTPConnection(HOST, port, timeout=5)
    try:
        conn.request("GET", path, headers={"Cookie": f"{TOKEN_COOKIE}={token}"} if token else {})
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def wait_until_ready(proc: subprocess.Popen, port: int, token: str) -> dict:
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise SmokeFailure(f"the engine exited early with code {proc.returncode}")
        try:
            status, body = get(port, "/health", token)
            if status == 200:
                return json.loads(body)
        except OSError:
            pass
        time.sleep(POLL_S)
    raise SmokeFailure(f"the engine did not answer /health within {START_TIMEOUT_S} seconds")


def check_health(health: dict) -> None:
    missing = [key for key in HEALTH_KEYS if key not in health]
    if missing:
        raise SmokeFailure(f"/health is missing fields: {missing}")
    if not health["ytdlp"]:
        raise SmokeFailure("/health reports no yt-dlp version")


def check_ffmpeg_is_bundled(log_text: str) -> None:
    match = re.search(r"ffmpeg=(.+)$", log_text, re.MULTILINE)
    if not match or match.group(1).strip() == "None":
        raise SmokeFailure("the engine found no ffmpeg")
    if not Path(match.group(1).strip()).resolve().is_relative_to(ENGINE_DIR.resolve()):
        raise SmokeFailure(f"ffmpeg is not inside the engine folder: {match.group(1).strip()}")


def run() -> None:
    if not (ENGINE_DIR / ENGINE_NAME).is_file():
        raise SmokeFailure(f"built engine not found: {ENGINE_DIR / ENGINE_NAME}")
    shutil.copytree(ROOT / "frontend", DIST / "frontend", dirs_exist_ok=True)

    token, port = secrets.token_hex(32), free_port()
    with tempfile.TemporaryDirectory() as work:
        env = {
            **os.environ, "DOWNLINK_TOKEN": token, "DOWNLINK_PORT": str(port),
            "DOWNLINK_DOWNLOAD_DIR": f"{work}/downloads", "DOWNLINK_DATA_DIR": f"{work}/data",
        }
        log_path = Path(work) / "engine.log"
        with open(log_path, "w", encoding="utf-8") as log:
            proc = subprocess.Popen([str(ENGINE_DIR / ENGINE_NAME)], env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            check_health(wait_until_ready(proc, port, token))
            print("[OK] /health answers with the token")
            if get(port, "/health")[0] != 403:
                raise SmokeFailure("/health answered without the token")
            print("[OK] /health is refused without the token")
            check_ffmpeg_is_bundled(log_path.read_text(encoding="utf-8", errors="replace"))
            print("[OK] ffmpeg is bundled inside the engine")
        except SmokeFailure:
            print(log_path.read_text(encoding="utf-8", errors="replace")[-2000:])
            raise
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    try:
        run()
    except SmokeFailure as exc:
        print(f"[FAIL] {exc}")
        sys.exit(1)
