import sys
import time
import uuid
from pathlib import Path

import pytest
from starlette.websockets import WebSocketDisconnect

import main

NETSCAPE = "# Netscape HTTP Cookie File\n"
YT_LINE = ".youtube.com\tTRUE\t/\tTRUE\t0\tNAME\tVALUE\n"
OTHER_LINE = ".example.test\tTRUE\t/\tTRUE\t0\tNAME\tVALUE\n"


@pytest.fixture()
def no_worker(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_run_download", lambda *args: calls.append(args))
    return calls


class TestTokenGate:
    def test_refuses_requests_without_the_token(self, anonymous_client):
        assert anonymous_client.get("/health").status_code == 403

    def test_refuses_a_wrong_token(self, anonymous_client):
        anonymous_client.cookies.set(main.TOKEN_COOKIE, "x" * 48)
        assert anonymous_client.get("/health").status_code == 403

    def test_refuses_the_frontend_without_the_token(self, anonymous_client):
        assert anonymous_client.get("/").status_code == 403

    def test_refuses_mutating_calls_without_the_token(self, anonymous_client, no_worker):
        assert anonymous_client.post("/download", json={"url": "https://example.test/a"}).status_code == 403
        assert anonymous_client.delete("/files/a.mp3").status_code == 403
        assert anonymous_client.post("/upload-cookies", content=NETSCAPE + YT_LINE).status_code == 403
        assert no_worker == []

    def test_refuses_websockets_without_the_token(self, anonymous_client):
        with pytest.raises(WebSocketDisconnect):
            with anonymous_client.websocket_connect("/ws/anything"):
                pass

    def test_serves_requests_with_the_token(self, client):
        res = client.get("/health")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"

    def test_health_reports_engine_versions_and_whether_it_can_update(self, client, monkeypatch):
        body = client.get("/health").json()
        assert body["ytdlp"] and body["version"]
        assert body["can_update"] is True
        monkeypatch.setattr(main.sys, "frozen", True, raising=False)
        assert client.get("/health").json()["can_update"] is False

    def test_serves_the_frontend_with_the_token(self, client):
        assert client.get("/").status_code == 200

    def test_refuses_to_start_without_a_strong_token(self, monkeypatch):
        monkeypatch.setenv("DOWNLINK_TOKEN", "short")
        with pytest.raises(RuntimeError):
            main._required_token()


class TestDownloadValidation:
    @pytest.mark.parametrize("body", [
        {"mode": "bogus"}, {"quality": "9k"}, {"audio_fmt": "midi"}, {"mode": None},
    ])
    def test_rejects_unsupported_options(self, client, no_worker, body):
        res = client.post("/download", json={"url": "https://example.test/a", **body})
        assert res.status_code == 422
        assert main.jobs == {}

    @pytest.mark.parametrize("url", ["ftp://example.test/a", "javascript:alert(1)", "file:///etc/passwd", " , "])
    def test_rejects_non_http_urls(self, client, no_worker, url):
        assert client.post("/download", json={"url": url}).status_code == 400
        assert main.jobs == {}

    def test_rejects_the_whole_request_when_one_url_is_bad(self, client, no_worker):
        res = client.post("/download", json={"url": "https://example.test/a,ftp://x"})
        assert res.status_code == 400
        assert main.jobs == {}

    def test_starts_one_job_per_url(self, client, no_worker):
        res = client.post("/download", json={"url": "https://example.test/a, https://example.test/b"})
        assert res.status_code == 200
        assert res.json()["count"] == 2
        assert len(main.jobs) == 2

    def test_accepts_every_documented_quality_and_audio_format(self, client, no_worker):
        for quality in ("best", "4k", "1440p", "1080p", "720p"):
            assert client.post("/download", json={"url": "https://example.test/a", "quality": quality}).status_code == 200
        for fmt in ("mp3", "flac", "wav", "opus", "aac", "alac"):
            assert client.post("/download", json={"url": "https://example.test/a", "mode": "audio", "audio_fmt": fmt}).status_code == 200


class TestJobs:
    def test_unknown_job_returns_404(self, client):
        assert client.get(f"/job/{uuid.uuid4()}").status_code == 404

    def test_reports_a_queued_job(self, client, no_worker):
        job_id = client.post("/download", json={"url": "https://example.test/a"}).json()["job_ids"][0]
        job = client.get(f"/job/{job_id}").json()
        assert job["status"] == "queued"
        assert job["log"] == []

    def test_a_crashing_download_ends_as_an_error_without_leaking_the_exception(self, client, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("secret internal detail")

        monkeypatch.setattr(main, "download", boom)
        main.jobs["j"] = {"status": "queued", "log": [], "created_at": time.time()}
        main._run_download("j", "https://example.test/a", "video", "best", "mp3")
        assert main.jobs["j"]["status"] == "error"
        assert "secret internal detail" not in main.jobs["j"]["message"]

    def test_a_finished_download_records_its_files(self, client, monkeypatch):
        monkeypatch.setattr(main, "download", lambda *a, **k: {"status": "done", "title": "t", "files": ["t.mp3"], "type": "audio"})
        main.jobs["j"] = {"status": "queued", "log": [], "created_at": time.time()}
        main._run_download("j", "https://example.test/a", "audio", "best", "mp3")
        assert main.jobs["j"]["status"] == "done"
        assert main.jobs["j"]["files"] == ["t.mp3"]
        assert any("[OK]" in line for line in main.jobs["j"]["log"])

    def test_activity_log_lines_carry_a_level_tag(self):
        assert main._tagged("hello") == "[INFO] hello"
        assert main._tagged("[WARN] careful") == "[WARN] careful"


class TestCancel:
    def _queued(self, client, no_worker):
        return client.post("/download", json={"url": "https://example.test/a"}).json()["job_ids"][0]

    def test_cancelling_a_queued_job_stops_it_before_it_starts(self, client, no_worker):
        job_id = self._queued(client, no_worker)
        assert client.post(f"/job/{job_id}/cancel").json() == {"status": "cancelled"}
        assert client.get(f"/job/{job_id}").json()["status"] == "cancelled"
        main._run_download(job_id, "https://example.test/a", "video", "best", "mp3")
        assert client.get(f"/job/{job_id}").json()["status"] == "cancelled"

    def test_cancelling_a_running_job_flags_it_and_the_next_progress_update_stops_it(self, client, monkeypatch):
        def slow_download(url, mode, quality, audio_fmt, progress_hook, log_hook):
            main.jobs["j"]["cancel_requested"] = True
            progress_hook({"downloaded_bytes": 1, "total_bytes": 10})
            raise AssertionError("the download must stop at the progress update")

        monkeypatch.setattr(main, "download", slow_download)
        monkeypatch.setattr(main, "remove_partial_files", lambda since: 2)
        main.jobs["j"] = {"status": "queued", "log": [], "created_at": time.time()}
        main._run_download("j", "https://example.test/a", "video", "best", "mp3")
        assert main.jobs["j"]["status"] == "cancelled"
        assert main.jobs["j"]["files"] == []

    def test_cancel_request_on_a_downloading_job_reports_cancelling(self, client):
        main.jobs["j"] = {"status": "downloading", "log": [], "created_at": time.time()}
        assert client.post("/job/j/cancel").json() == {"status": "cancelling"}
        assert main.jobs["j"]["cancel_requested"] is True
        assert main.jobs["j"]["status"] == "downloading"
        assert main.jobs["j"]["message"] == "Cancelling..."

    @pytest.mark.parametrize("state", ["done", "error", "cancelled"])
    def test_refuses_to_cancel_a_job_that_already_finished(self, client, state):
        main.jobs["j"] = {"status": state, "log": [], "created_at": time.time()}
        assert client.post("/job/j/cancel").status_code == 409
        assert main.jobs["j"]["status"] == state

    def test_cancelling_twice_is_refused_the_second_time(self, client, no_worker):
        job_id = self._queued(client, no_worker)
        assert client.post(f"/job/{job_id}/cancel").status_code == 200
        assert client.post(f"/job/{job_id}/cancel").status_code == 409

    def test_cancelling_an_unknown_job_returns_404(self, client):
        assert client.post(f"/job/{uuid.uuid4()}/cancel").status_code == 404

    def test_refuses_to_cancel_without_the_token(self, anonymous_client):
        assert anonymous_client.post("/job/j/cancel").status_code == 403


class TestJobStates:
    @pytest.mark.parametrize("start,target,allowed", [
        ("queued", "downloading", True), ("queued", "cancelled", True), ("queued", "done", False),
        ("downloading", "done", True), ("downloading", "error", True), ("downloading", "cancelled", True),
        ("downloading", "queued", False), ("done", "downloading", False), ("error", "done", False),
        ("cancelled", "downloading", False),
    ])
    def test_only_allowed_transitions_change_the_state(self, start, target, allowed):
        job = {"status": start}
        assert main._transition(job, target) is allowed
        assert job["status"] == (target if allowed else start)

    def test_a_finished_job_cannot_be_overwritten_by_a_late_update(self):
        job = {"status": "cancelled", "message": "Cancelled"}
        assert main._transition(job, "done", message="Complete") is False
        assert job["message"] == "Cancelled"


class TestRequestIds:
    def test_every_response_carries_a_request_id(self, client):
        assert len(client.get("/health").headers["x-request-id"]) == 12

    def test_refused_requests_carry_a_request_id_too(self, anonymous_client):
        assert anonymous_client.get("/health").headers["x-request-id"]

    def test_each_request_gets_its_own_id(self, client):
        assert client.get("/health").headers["x-request-id"] != client.get("/health").headers["x-request-id"]


class TestFiles:
    @pytest.mark.parametrize("rel", ["/etc/passwd", "../x", "a/../../x", "../Downlink2/s.txt", "."])
    def test_resolver_refuses_paths_outside_the_download_folder(self, rel):
        assert main.resolve_download_path(rel) is None

    def test_resolver_accepts_nested_paths(self, download_root):
        assert main.resolve_download_path("a/b.mp3") == str(download_root / "a" / "b.mp3")

    def test_delete_removes_a_file_then_reports_not_found(self, client, download_root):
        (download_root / "gone.mp3").write_bytes(b"x")
        assert client.delete("/files/gone.mp3").status_code == 200
        assert not (download_root / "gone.mp3").exists()
        assert client.delete("/files/gone.mp3").status_code == 404

    def test_delete_removes_the_folder_when_it_becomes_empty(self, client, download_root):
        folder = download_root / "album"
        folder.mkdir(exist_ok=True)
        (folder / "1.mp3").write_bytes(b"x")
        client.delete("/files/album/1.mp3")
        assert not folder.exists()

    def test_delete_keeps_a_folder_that_still_has_files(self, client, download_root):
        folder = download_root / "keep"
        folder.mkdir(exist_ok=True)
        (folder / "1.mp3").write_bytes(b"x")
        (folder / "2.mp3").write_bytes(b"x")
        client.delete("/files/keep/1.mp3")
        assert (folder / "2.mp3").exists()

    def test_delete_refuses_a_sibling_folder_sharing_the_prefix(self, client, download_root):
        sibling = Path(str(download_root) + "2")
        sibling.mkdir(exist_ok=True)
        (sibling / "d.txt").write_text("keep")
        res = client.delete("/files/..%2FDownlink2%2Fd.txt")
        assert res.status_code in (400, 404)
        assert (sibling / "d.txt").exists()

    def test_delete_refuses_to_remove_a_folder(self, client, download_root):
        (download_root / "dir").mkdir(exist_ok=True)
        assert client.delete("/files/dir").status_code == 404
        assert (download_root / "dir").exists()

    def test_storage_lists_files_with_sizes(self, client, download_root):
        (download_root / "s.mp3").write_bytes(b"abcd")
        data = client.get("/storage").json()
        assert {"name": "s.mp3", "size": 4} in data["files"]
        assert data["folder"] == main.DOWNLOAD_DIR


class TestCookies:
    def test_reports_no_cookies_when_the_file_is_missing(self, client, cookies_file):
        assert client.get("/cookies-status").json() == {"present": False, "cookies": 0, "has_youtube": False}

    def test_saves_valid_cookies_and_reports_them(self, client, cookies_file):
        res = client.post("/upload-cookies", content=NETSCAPE + YT_LINE + OTHER_LINE)
        assert res.status_code == 200
        assert res.json()["cookies"] == 2
        assert res.json()["has_youtube"] is True
        assert client.get("/cookies-status").json() == {"present": True, "cookies": 2, "has_youtube": True}

    def test_warns_when_no_youtube_cookies_are_present(self, client, cookies_file):
        res = client.post("/upload-cookies", content=NETSCAPE + OTHER_LINE)
        assert res.json()["has_youtube"] is False
        assert "Warning" in res.json()["message"]

    def test_counts_httponly_cookie_lines(self, client, cookies_file):
        res = client.post("/upload-cookies", content=NETSCAPE + "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t0\tN\tV\n")
        assert res.json()["cookies"] == 1

    def test_replaces_the_previous_file_entirely(self, client, cookies_file):
        client.post("/upload-cookies", content=NETSCAPE + YT_LINE + OTHER_LINE)
        client.post("/upload-cookies", content=NETSCAPE + OTHER_LINE)
        assert cookies_file.read_text() == NETSCAPE + OTHER_LINE

    @pytest.mark.parametrize("content,status", [
        (b"", 400),
        (b"not a cookie file\n" + YT_LINE.encode(), 400),
        (NETSCAPE.encode(), 400),
        (b"\xff\xfe\x00bad", 400),
        (b"# Netscape HTTP Cookie File\n" + b"x" * (main.MAX_COOKIE_BYTES + 1), 413),
    ])
    def test_rejects_bad_uploads_and_keeps_the_previous_file(self, client, cookies_file, content, status):
        client.post("/upload-cookies", content=NETSCAPE + YT_LINE)
        before = cookies_file.read_text()
        assert client.post("/upload-cookies", content=content).status_code == status
        assert cookies_file.read_text() == before

    @pytest.mark.skipif(sys.platform == "win32", reason="Windows ignores POSIX permission bits")
    def test_stores_the_file_readable_only_by_its_owner(self, client, cookies_file):
        client.post("/upload-cookies", content=NETSCAPE + YT_LINE)
        assert cookies_file.stat().st_mode & 0o077 == 0

    def test_leaves_no_temporary_file_behind(self, client, cookies_file):
        client.post("/upload-cookies", content=NETSCAPE + YT_LINE)
        assert not Path(str(cookies_file) + ".tmp").exists()


class TestYtdlpUpdate:
    def test_packaged_builds_refuse_to_run_pip(self, client, monkeypatch):
        monkeypatch.setattr(main.sys, "frozen", True, raising=False)
        monkeypatch.setattr(main.subprocess, "run", lambda *a, **k: pytest.fail("pip must not run"))
        res = client.post("/update-ytdlp").json()
        assert res["status"] == "error"

    def test_reports_a_failed_update_without_the_raw_pip_output(self, client, monkeypatch):
        class Result:
            returncode = 1
            stderr = "traceback with /home/user/secret/path"

        monkeypatch.setattr(main.subprocess, "run", lambda *a, **k: Result())
        res = client.post("/update-ytdlp").json()
        assert res["status"] == "error"
        assert "/home/user" not in res["message"]
