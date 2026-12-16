import time
import uuid
from pathlib import Path

import pytest

from backend import main

VALID_URL = "https://example.test/video"


def make_done_job(files: list[str], title: str = "album") -> str:
    job_id = str(uuid.uuid4())
    main.jobs[job_id] = {"status": "done", "title": title, "files": files, "created_at": time.time()}
    return job_id


class TestDownloadValidation:
    def test_rejects_unknown_mode(self, client):
        res = client.post("/download", json={"url": VALID_URL, "mode": "bogus"})
        assert res.status_code == 422

    def test_rejects_unknown_quality(self, client):
        res = client.post("/download", json={"url": VALID_URL, "quality": "9k"})
        assert res.status_code == 422

    def test_rejects_unknown_audio_format(self, client):
        res = client.post("/download", json={"url": VALID_URL, "audio_fmt": "midi"})
        assert res.status_code == 422

    @pytest.mark.parametrize("url", ["ftp://example.test/a", "javascript:alert(1)", " , "])
    def test_rejects_non_http_urls(self, client, url):
        assert client.post("/download", json={"url": url}).status_code == 400

    def test_rejects_one_bad_url_in_a_list_without_starting_any_job(self, client):
        res = client.post("/download", json={"url": f"{VALID_URL},ftp://x"})
        assert res.status_code == 400
        assert main.jobs == {}

    def test_returns_429_once_the_rate_limit_is_used_up(self, client, monkeypatch):
        monkeypatch.setattr(main, "RATE_LIMIT", 0)
        res = client.post("/download", json={"url": VALID_URL})
        assert res.status_code == 429
        assert main.jobs == {}


class TestSchedule:
    def test_rejects_a_time_in_the_past(self, client):
        res = client.post("/schedule", json={"url": VALID_URL, "run_at": 1})
        assert res.status_code == 400
        assert main.scheduled == {}

    def test_rejects_unknown_quality(self, client):
        res = client.post("/schedule", json={"url": VALID_URL, "run_at": time.time() + 600, "quality": "9k"})
        assert res.status_code == 422
        assert main.scheduled == {}

    def test_accepts_then_cancels_then_reports_not_found(self, client):
        res = client.post("/schedule", json={"url": VALID_URL, "run_at": time.time() + 600})
        sched_id = res.json()["sched_id"]
        assert client.delete(f"/scheduled/{sched_id}").status_code == 200
        assert client.delete(f"/scheduled/{sched_id}").status_code == 404


class TestPageInjection:
    def test_queue_page_rejects_script_in_job_ids(self, client):
        res = client.get("/download-queue", params={"jobs": "</script><script>alert(1)</script>"})
        assert res.status_code == 400
        assert "<script>alert" not in res.text

    def test_queue_page_rejects_one_bad_id_among_valid_ones(self, client):
        res = client.get("/download-queue", params={"jobs": f"{uuid.uuid4()},x"})
        assert res.status_code == 400

    def test_queue_page_rejects_empty_job_list(self, client):
        assert client.get("/download-queue").status_code == 400

    def test_queue_page_renders_valid_ids_with_ascii_markers_only(self, client):
        job_id = str(uuid.uuid4())
        res = client.get("/download-queue", params={"jobs": job_id})
        assert res.status_code == 200
        assert job_id in res.text
        assert res.text.isascii()

    def test_waiting_page_rejects_quote_in_job_id(self, client):
        assert client.get("/waiting/%22%3Balert(1)%3B").status_code == 400

    def test_waiting_page_accepts_uuid(self, client):
        assert client.get(f"/waiting/{uuid.uuid4()}").status_code == 200


class TestPathContainment:
    @pytest.mark.parametrize("rel", ["/etc/passwd", "../x", "a/../../x", "../Fetchr2/s.txt"])
    def test_resolver_refuses_paths_outside_the_download_folder(self, rel):
        assert main.resolve_download_path(rel) is None

    def test_resolver_accepts_nested_paths(self, download_root):
        assert main.resolve_download_path("a/b.mp3") == str(download_root / "a" / "b.mp3")

    def test_serve_refuses_a_sibling_folder_sharing_the_prefix(self, client, download_root):
        sibling = Path(str(download_root) + "2")
        sibling.mkdir(exist_ok=True)
        (sibling / "s.txt").write_text("secret")
        res = client.get("/serve/..%2FFetchr2%2Fs.txt")
        assert res.status_code in (400, 404)
        assert (sibling / "s.txt").exists()

    def test_delete_refuses_a_sibling_folder_sharing_the_prefix(self, client, download_root):
        sibling = Path(str(download_root) + "2")
        sibling.mkdir(exist_ok=True)
        (sibling / "d.txt").write_text("keep")
        res = client.delete("/files/..%2FFetchr2%2Fd.txt")
        assert res.status_code in (400, 404)
        assert (sibling / "d.txt").exists()


class TestServing:
    def test_serve_streams_then_deletes_file_and_empty_folder(self, client, download_root):
        folder = download_root / "pl"
        folder.mkdir(exist_ok=True)
        (folder / "t.mp3").write_bytes(b"abc")
        res = client.get("/serve/pl/t.mp3")
        assert res.status_code == 200
        assert res.content == b"abc"
        assert not folder.exists()

    def test_serve_reports_not_found_on_the_second_request(self, client, download_root):
        (download_root / "once.mp3").write_bytes(b"abc")
        assert client.get("/serve/once.mp3").status_code == 200
        assert client.get("/serve/once.mp3").status_code == 404

    def test_serve_keeps_a_folder_that_still_has_files(self, client, download_root):
        folder = download_root / "keep"
        folder.mkdir(exist_ok=True)
        (folder / "a.mp3").write_bytes(b"a")
        (folder / "b.mp3").write_bytes(b"b")
        client.get("/serve/keep/a.mp3")
        assert (folder / "b.mp3").exists()

    def test_serve_job_zips_multiple_files_then_removes_them(self, client, download_root):
        folder = download_root / "al"
        folder.mkdir(exist_ok=True)
        for name in ("1.mp3", "2.mp3"):
            (folder / name).write_bytes(b"z")
        job_id = make_done_job(["al/1.mp3", "al/2.mp3"])
        res = client.get(f"/serve-job/{job_id}")
        assert res.status_code == 200
        assert res.headers["content-type"] == "application/zip"
        assert not folder.exists()
        assert client.get(f"/serve-job/{job_id}").status_code == 404

    def test_serve_job_returns_404_for_a_job_that_is_not_done(self, client):
        job_id = str(uuid.uuid4())
        main.jobs[job_id] = {"status": "downloading", "files": [], "created_at": time.time()}
        assert client.get(f"/serve-job/{job_id}").status_code == 404

    def test_serve_job_ignores_files_outside_the_download_folder(self, client):
        job_id = make_done_job(["../../etc/passwd"])
        assert client.get(f"/serve-job/{job_id}").status_code == 404

    def test_delete_removes_an_existing_file_then_reports_not_found(self, client, download_root):
        (download_root / "gone.mp3").write_bytes(b"x")
        assert client.delete("/files/gone.mp3").status_code == 200
        assert client.delete("/files/gone.mp3").status_code == 404


class TestJobs:
    def test_unknown_job_returns_404(self, client):
        assert client.get(f"/job/{uuid.uuid4()}").status_code == 404

    def test_old_jobs_are_dropped(self, client):
        main.jobs["old"] = {"created_at": 0}
        main.jobs["new"] = {"created_at": time.time()}
        main.clean_old_jobs()
        assert list(main.jobs) == ["new"]
