import subprocess
import sys

import pytest

import smoke_engine as smoke

GOOD_HEALTH = {"status": "ok", "version": "2.0.0", "ytdlp": "2026.12.12", "can_update": False}


class TestHealth:
    def test_accepts_a_complete_health_reply(self):
        smoke.check_health(GOOD_HEALTH)

    @pytest.mark.parametrize("field", smoke.HEALTH_KEYS)
    def test_fails_when_a_field_is_missing(self, field):
        reply = {k: v for k, v in GOOD_HEALTH.items() if k != field}
        with pytest.raises(smoke.SmokeFailure, match="missing fields"):
            smoke.check_health(reply)

    def test_fails_when_no_yt_dlp_version_is_reported(self):
        with pytest.raises(smoke.SmokeFailure, match="yt-dlp"):
            smoke.check_health({**GOOD_HEALTH, "ytdlp": ""})


class TestFfmpegCheck:
    @pytest.fixture(autouse=True)
    def engine_folder(self, tmp_path, monkeypatch):
        folder = tmp_path / "downlink-backend"
        (folder / "_internal").mkdir(parents=True)
        monkeypatch.setattr(smoke, "ENGINE_DIR", folder)
        self.folder = folder

    def test_accepts_ffmpeg_inside_the_engine_folder(self):
        smoke.check_ffmpeg_is_bundled(f"[INFO] engine ready: version=dev downloads=x ffmpeg={self.folder}/_internal/ffmpeg\n")

    def test_fails_when_the_engine_found_no_ffmpeg(self):
        with pytest.raises(smoke.SmokeFailure, match="no ffmpeg"):
            smoke.check_ffmpeg_is_bundled("[INFO] engine ready: version=dev ffmpeg=None\n")

    def test_fails_when_the_log_has_no_ffmpeg_field(self):
        with pytest.raises(smoke.SmokeFailure, match="no ffmpeg"):
            smoke.check_ffmpeg_is_bundled("[INFO] engine ready\n")

    def test_fails_when_ffmpeg_comes_from_outside_the_engine_folder(self, tmp_path):
        with pytest.raises(smoke.SmokeFailure, match="not inside"):
            smoke.check_ffmpeg_is_bundled(f"[INFO] engine ready: ffmpeg={tmp_path}/system/ffmpeg\n")

    def test_fails_on_a_path_that_only_shares_the_folder_name_prefix(self):
        with pytest.raises(smoke.SmokeFailure, match="not inside"):
            smoke.check_ffmpeg_is_bundled(f"[INFO] engine ready: ffmpeg={self.folder}-other/ffmpeg\n")


class TestStartup:
    def test_fails_at_once_when_the_engine_exits_early(self):
        proc = subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"])
        proc.wait()
        with pytest.raises(smoke.SmokeFailure, match="exited early with code 3"):
            smoke.wait_until_ready(proc, smoke.free_port(), "t" * 64)

    def test_fails_when_the_engine_never_answers(self, monkeypatch):
        monkeypatch.setattr(smoke, "START_TIMEOUT_S", 0.3)
        monkeypatch.setattr(smoke, "POLL_S", 0.05)
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
        try:
            with pytest.raises(smoke.SmokeFailure, match="did not answer"):
                smoke.wait_until_ready(proc, smoke.free_port(), "t" * 64)
        finally:
            proc.kill()
            proc.wait()

    def test_reports_a_missing_built_engine_before_starting_anything(self, tmp_path, monkeypatch):
        monkeypatch.setattr(smoke, "ENGINE_DIR", tmp_path / "nothing")
        with pytest.raises(smoke.SmokeFailure, match="not found"):
            smoke.run()

    def test_picks_a_free_local_port(self):
        assert 0 < smoke.free_port() < 65536
