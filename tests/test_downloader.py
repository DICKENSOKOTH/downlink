import os
from pathlib import Path

import pytest
import requests

import downloader as dl


class FakeResponse:
    def __init__(self, headers=None):
        self.headers = headers or {}


class TestDetectType:
    @pytest.mark.parametrize("url,kind", [
        ("https://example.test/a.pdf", "file"),
        ("https://example.test/a.MP3?token=1", "file"),
        ("https://www.youtube.com/watch?v=1", "video"),
        ("https://youtu.be/abc", "video"),
        ("https://example.test/live/index.m3u8", "video"),
        ("https://example.test/page", "probe"),
    ])
    def test_classifies_urls(self, url, kind):
        assert dl.detect_type(url) == kind


class TestFilenames:
    def test_ignores_path_segments_in_a_server_supplied_name(self):
        r = FakeResponse({"Content-Disposition": 'attachment; filename="../../etc/cron.d/evil"'})
        assert dl._get_filename(r, "https://example.test/x") == "evil"

    def test_ignores_windows_separators_in_a_server_supplied_name(self):
        r = FakeResponse({"Content-Disposition": 'attachment; filename="..\\..\\evil.exe"'})
        assert dl._get_filename(r, "https://example.test/x") == "evil.exe"

    @pytest.mark.parametrize("name", ["..", "."])
    def test_falls_back_to_a_safe_name(self, name):
        r = FakeResponse({"Content-Disposition": f'attachment; filename="{name}"'})
        assert dl._get_filename(r, "https://example.test/").startswith("download")

    def test_uses_the_url_name_when_the_header_is_missing(self):
        assert dl._get_filename(FakeResponse(), "https://example.test/files/report.pdf?x=1") == "report.pdf"

    def test_guesses_an_extension_from_the_content_type(self):
        r = FakeResponse({"Content-Type": "image/png"})
        assert dl._get_filename(r, "https://example.test/image").endswith(".png")

    def test_replaces_characters_windows_cannot_store(self):
        assert dl.safe_name('a<b>c:d"e|f?g*h') == "a-b-c-d-e-f-g-h"


class TestOutputTemplate:
    def test_playlist_items_are_numbered_inside_their_folder(self):
        assert dl._outtmpl("Album", False).endswith("/Album/%(playlist_index)s - %(title).100s.%(ext)s")

    def test_single_items_are_not_numbered(self):
        assert dl._outtmpl("YouTube", True).endswith("/YouTube/%(title).100s.%(ext)s")

    def test_items_without_a_folder_land_in_the_download_root(self):
        assert dl._outtmpl(None, True) == f"{dl.DOWNLOAD_DIR}/%(title).100s.%(ext)s"


class TestRecordOutput:
    def test_records_a_finished_file_once(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))
        (tmp_path / "a.mp3").write_bytes(b"x")
        collected = []
        event = {"status": "finished", "info_dict": {"filepath": str(tmp_path / "a.mp3")}}
        dl._record_output(event, collected)
        dl._record_output(event, collected)
        assert collected == ["a.mp3"]

    def test_ignores_unfinished_events(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))
        collected = []
        dl._record_output({"status": "started", "filename": str(tmp_path / "a.mp3")}, collected)
        assert collected == []

    def test_ignores_files_outside_the_download_folder(self, tmp_path, monkeypatch):
        root = tmp_path / "dl"
        root.mkdir()
        outside = tmp_path / "outside.mp3"
        outside.write_bytes(b"x")
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(root))
        collected = []
        dl._record_output({"status": "finished", "filename": str(outside)}, collected)
        assert collected == []

    def test_ignores_files_that_do_not_exist(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))
        collected = []
        dl._record_output({"status": "finished", "filename": str(tmp_path / "missing.mp3")}, collected)
        assert collected == []


class TestEngineOptions:
    def test_points_yt_dlp_at_ffmpeg_when_it_is_known(self, monkeypatch):
        monkeypatch.setattr(dl, "FFMPEG", "/opt/ffmpeg")
        assert dl._engine_opts()["ffmpeg_location"] == "/opt/ffmpeg"

    def test_omits_the_ffmpeg_location_when_it_is_unknown(self, monkeypatch):
        monkeypatch.setattr(dl, "FFMPEG", None)
        assert "ffmpeg_location" not in dl._engine_opts()

    def test_uses_cookies_only_when_the_file_has_content(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DATA_DIR", str(tmp_path))
        assert "cookiefile" not in dl._engine_opts()
        (tmp_path / "cookies.txt").write_text("")
        assert "cookiefile" not in dl._engine_opts()
        (tmp_path / "cookies.txt").write_text("# Netscape HTTP Cookie File\n")
        assert dl._engine_opts()["cookiefile"] == str(tmp_path / "cookies.txt")

    def test_uses_the_supplied_javascript_runtime(self, monkeypatch):
        monkeypatch.setattr(dl, "JS_RUNTIME", "/opt/app/Downlink")
        assert dl._engine_opts()["js_runtimes"] == {"node": {"path": "/opt/app/Downlink"}}

    def test_searches_for_node_when_no_runtime_is_supplied(self, monkeypatch):
        monkeypatch.setattr(dl, "JS_RUNTIME", None)
        assert dl._engine_opts()["js_runtimes"] == {"node": {}}

    def test_never_downloads_solver_scripts_at_run_time(self):
        assert "remote_components" not in dl._engine_opts()

    def test_audio_options_use_the_requested_codec(self):
        opts = dl.build_audio_opts("flac", None)
        assert opts["postprocessors"][0]["preferredcodec"] == "flac"

    def test_unknown_audio_format_falls_back_to_mp3(self):
        assert dl.build_audio_opts("nope", None)["postprocessors"][0]["preferredcodec"] == "mp3"

    @pytest.mark.parametrize("quality,container", [("4k", "mkv"), ("1440p", "mkv"), ("1080p", "mp4"), ("best", "mp4")])
    def test_picks_the_container_for_each_quality(self, quality, container):
        assert dl.build_video_opts(quality, None)["merge_output_format"] == container


class TestYoutubeLinks:
    @pytest.mark.parametrize("url", [
        "https://www.youtube.com/watch?v=abc",
        "https://www.youtube.com/watch?v=abc&list=RDabc&start_radio=1",
        "https://youtu.be/abc",
        "https://youtu.be/abc?list=RDabc",
    ])
    def test_links_that_name_one_video_or_a_mix_download_only_that_video(self, url):
        assert dl._wants_single_video(url) is True

    @pytest.mark.parametrize("url", [
        "https://www.youtube.com/playlist?list=PL1",
        "https://www.youtube.com/watch?v=abc&list=PL1",
        "https://youtu.be/abc?list=PL1",
        "https://www.youtube.com/watch?v=abc&list=OLAK5uy_x",
        "https://www.youtube.com/@channel/videos",
        "https://youtu.be/",
        "https://example.test/watch?v=abc",
    ])
    def test_real_playlists_and_other_links_are_not_forced_to_one_video(self, url):
        assert dl._wants_single_video(url) is False

    def test_the_default_client_is_tried_before_any_override(self):
        assert dl.YOUTUBE_CLIENTS[0] is None
        assert dl._make_ea(None) == {}
        assert dl._make_ea("mweb") == {"youtube": {"player_client": ["mweb"]}}

    def test_never_passes_a_js_runtime_as_an_extractor_argument(self):
        assert all("js_runtimes" not in str(dl._make_ea(c)) for c in dl.YOUTUBE_CLIENTS)


class FakeYoutubeDL:
    attempts = []

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True):
        if not download:
            return {"title": "T"}
        client = self.opts.get("extractor_args", {}).get("youtube", {}).get("player_client")
        FakeYoutubeDL.attempts.append(client)
        if client is None:
            return None
        saved = os.path.join(dl.DOWNLOAD_DIR, "T.mp4")
        os.makedirs(dl.DOWNLOAD_DIR, exist_ok=True)
        Path(saved).write_bytes(b"x")
        return {"title": "T", "requested_downloads": [{"filepath": saved}]}


class TestYoutubeClientFallback:
    @pytest.fixture(autouse=True)
    def own_downloads_folder(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path / "dl"))

    def test_retries_with_the_next_client_when_one_finds_no_formats(self, monkeypatch):
        FakeYoutubeDL.attempts = []
        monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", FakeYoutubeDL)
        logs = []
        result = dl.download_youtube("https://youtu.be/abc", "video", "720p", None, logs.append)
        assert result["status"] == "done"
        assert FakeYoutubeDL.attempts == [None, ["mweb"]]
        assert logs[-1] == "[OK] Download complete: 1 file(s)"

    def test_reports_a_clear_error_when_every_client_finds_nothing(self, monkeypatch):
        class Empty(FakeYoutubeDL):
            def extract_info(self, url, download=True):
                return {"title": "T"} if not download else None

        monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", Empty)
        with pytest.raises(Exception, match="No downloadable formats"):
            dl.download_youtube("https://youtu.be/abc", "video", "720p")

    def test_a_single_video_link_ignores_its_attached_mix(self, monkeypatch):
        seen = []

        class Spy(FakeYoutubeDL):
            def __init__(self, opts):
                seen.append(opts["noplaylist"])
                super().__init__(opts)

        FakeYoutubeDL.attempts = []
        monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", Spy)
        dl.download_youtube("https://www.youtube.com/watch?v=abc&list=RDabc", "video", "720p")
        assert seen and all(seen)


class TestFragmentSetting:
    @pytest.mark.parametrize("raw,expected", [(None, 4), ("", 4), ("1", 1), ("4", 4), ("16", 16), ("08", 8)])
    def test_accepts_unset_and_in_range_values(self, raw, expected):
        assert dl.fragment_setting(raw) == expected

    @pytest.mark.parametrize("raw", ["0", "17", "-1", "4.5", "abc", " 4", "4 ", "1e1", "99999999999"])
    def test_refuses_values_outside_one_to_sixteen_or_not_whole_numbers(self, raw):
        with pytest.raises(RuntimeError, match="DOWNLINK_FRAGMENTS"):
            dl.fragment_setting(raw)

    def test_refuses_non_ascii_digits(self):
        with pytest.raises(RuntimeError):
            dl.fragment_setting("\u0664")

    def test_every_download_uses_the_configured_fragment_count(self, monkeypatch):
        monkeypatch.setattr(dl, "FRAGMENTS", 6)
        assert dl.build_video_opts("720p", None)["concurrent_fragment_downloads"] == 6
        assert dl.build_audio_opts("mp3", None)["concurrent_fragment_downloads"] == 6

    def test_default_is_four_fragments(self):
        assert dl.FRAGMENTS == 4


class TestNothingSaved:
    @pytest.fixture(autouse=True)
    def own_downloads_folder(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path / "dl"))

    def test_a_client_that_swallows_its_error_and_saves_nothing_falls_through_to_the_next(self, monkeypatch):
        class FailsFirst(FakeYoutubeDL):
            def extract_info(self, url, download=True):
                client = self.opts.get("extractor_args", {}).get("youtube", {}).get("player_client")
                if download and client is None:
                    FakeYoutubeDL.attempts.append(client)
                    return {"title": "T"}
                return super().extract_info(url, download)

        FakeYoutubeDL.attempts = []
        monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", FailsFirst)
        result = dl.download_youtube("https://youtu.be/abc", "video", "720p")
        assert result["status"] == "done"
        assert result["files"] == ["T.mp4"]
        assert FakeYoutubeDL.attempts == [None, ["mweb"]]

    def test_reports_failure_when_every_client_saves_nothing(self, monkeypatch):
        class SavesNothing(FakeYoutubeDL):
            def extract_info(self, url, download=True):
                return {"title": "T"}

        monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", SavesNothing)
        with pytest.raises(Exception, match="Nothing was saved"):
            dl.download_youtube("https://youtu.be/abc", "video", "720p")

    def test_a_file_that_already_exists_still_counts_as_saved(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))
        existing = tmp_path / "T.mp4"
        existing.write_bytes(b"x")
        result = dl._playlist_result({"title": "T", "requested_downloads": [{"filepath": str(existing)}]}, "video", [])
        assert result == {"status": "done", "type": "video", "title": "T", "files": ["T.mp4"]}

    def test_a_reported_file_that_is_missing_does_not_count(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))
        info = {"title": "T", "requested_downloads": [{"filepath": str(tmp_path / "gone.mp4")}]}
        assert dl._playlist_result(info, "video", [])["status"] == "error"

    def test_a_reported_file_outside_the_downloads_folder_does_not_count(self, tmp_path, monkeypatch):
        folder = tmp_path / "dl"
        folder.mkdir()
        outside = tmp_path / "other.mp4"
        outside.write_bytes(b"x")
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(folder))
        info = {"title": "T", "requested_downloads": [{"filepath": str(outside)}]}
        assert dl._playlist_result(info, "video", [])["status"] == "error"

    def test_a_playlist_that_saved_nothing_is_an_error_not_a_success(self):
        info = {"title": "P", "entries": [{"title": "a"}, {"title": "b"}]}
        result = dl._playlist_result(info, "video", [])
        assert result["status"] == "error"
        assert "Nothing was saved" in result["message"]

    def test_a_playlist_with_saved_files_reports_the_counts(self):
        info = {"title": "P", "entries": [{"title": "a"}, None]}
        result = dl._playlist_result(info, "video", ["P/01 - a.mp4"])
        assert result["status"] == "done"
        assert result["message"] == "Downloaded 1 of 2 - 1 skipped"

    def test_a_successful_download_is_unchanged(self):
        assert dl._playlist_result({"title": "T"}, "audio", ["T.mp3"])["files"] == ["T.mp3"]


class TestCancellation:
    def test_a_cancel_is_not_swallowed_by_the_client_fallback(self, monkeypatch):
        class Cancelling(FakeYoutubeDL):
            def extract_info(self, url, download=True):
                if not download:
                    return {"title": "T"}
                FakeYoutubeDL.attempts.append("tried")
                raise dl.JobCancelled()

        FakeYoutubeDL.attempts = []
        monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", Cancelling)
        with pytest.raises(dl.JobCancelled):
            dl.download_youtube("https://youtu.be/abc", "video", "720p")
        assert FakeYoutubeDL.attempts == ["tried"]

    def test_a_cancel_is_not_swallowed_by_the_direct_download_fallback(self, monkeypatch):
        monkeypatch.setattr(dl, "detect_type", lambda url: "video")

        def cancelled(*args, **kwargs):
            raise dl.JobCancelled()

        monkeypatch.setattr(dl, "download_generic_video", cancelled)
        monkeypatch.setattr(dl, "download_file", lambda *a, **k: pytest.fail("must not fall back to a file download"))
        with pytest.raises(dl.JobCancelled):
            dl.download("https://example.test/v", "video", "best", "mp3")

    def test_a_cancelled_file_download_removes_its_partial_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))

        class Response:
            headers = {"Content-Type": "application/zip", "Content-Length": "100"}

            def raise_for_status(self):
                pass

            def iter_content(self, chunk_size):
                yield b"x" * 10

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        monkeypatch.setattr(dl.requests, "get", lambda *a, **k: Response())

        def hook(_):
            raise dl.JobCancelled()

        with pytest.raises(dl.JobCancelled):
            dl.download_file("https://example.test/a.zip", hook)
        assert list(tmp_path.iterdir()) == []

    def test_reports_progress_for_every_chunk_even_without_a_content_length(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))
        seen = []

        class Response:
            headers = {"Content-Type": "application/zip"}

            def raise_for_status(self):
                pass

            def iter_content(self, chunk_size):
                yield b"abc"
                yield b"de"

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        monkeypatch.setattr(dl.requests, "get", lambda *a, **k: Response())
        dl.download_file("https://example.test/a.zip", seen.append)
        assert [e["downloaded_bytes"] for e in seen] == [3, 5]

    def test_removes_only_unfinished_files_written_since_the_job_started(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))
        now = __import__("time").time()
        old = tmp_path / "old.mp4.part"
        old.write_bytes(b"x")
        os.utime(old, (1, 1))
        for name in ("new.mp4.part", "new.f137.mp4", "new.f251.webm.part", "new.mp4.ytdl"):
            (tmp_path / name).write_bytes(b"x")
        done = tmp_path / "finished.mp4"
        done.write_bytes(b"x")
        assert dl.remove_partial_files(now) == 4
        assert sorted(p.name for p in tmp_path.iterdir()) == ["finished.mp4", "old.mp4.part"]


class TestPreview:
    def test_reports_the_full_playlist_size_not_the_one_entry_fetched(self, monkeypatch):
        class Playlist(FakeYoutubeDL):
            def extract_info(self, url, download=True):
                return {"title": "P", "entries": [{"id": "a"}], "playlist_count": 13}

        monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", Playlist)
        info = dl.preview_url("https://www.youtube.com/playlist?list=PL1")
        assert info["is_playlist"] is True
        assert info["count"] == 13

    def test_reports_one_item_for_a_single_video(self, monkeypatch):
        class Single(FakeYoutubeDL):
            def extract_info(self, url, download=True):
                return {"title": "V", "duration": 61}

        monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", Single)
        info = dl.preview_url("https://youtu.be/abc")
        assert info["is_playlist"] is False
        assert info["count"] == 1


class TestFfmpegLookup:
    def test_prefers_the_bundled_binary_over_path(self, monkeypatch):
        import imageio_ffmpeg

        monkeypatch.setattr(dl.shutil, "which", lambda name: pytest.fail("PATH must not be searched"))
        assert dl._find_ffmpeg() == imageio_ffmpeg.get_ffmpeg_exe()

    def test_falls_back_to_path_when_the_bundled_binary_is_missing(self, monkeypatch):
        import imageio_ffmpeg

        def missing():
            raise RuntimeError("no binary")

        monkeypatch.setattr(imageio_ffmpeg, "get_ffmpeg_exe", missing)
        monkeypatch.setattr(dl.shutil, "which", lambda name: "/usr/bin/ffmpeg")
        assert dl._find_ffmpeg() == "/usr/bin/ffmpeg"

    def test_reports_none_when_no_ffmpeg_exists_anywhere(self, monkeypatch):
        import imageio_ffmpeg

        def missing():
            raise RuntimeError("no binary")

        monkeypatch.setattr(imageio_ffmpeg, "get_ffmpeg_exe", missing)
        monkeypatch.setattr(dl.shutil, "which", lambda name: None)
        assert dl._find_ffmpeg() is None


class TestFriendlyErrors:
    @pytest.mark.parametrize("raw,needle", [
        ("ERROR: Sign in to confirm you are not a bot", "cookies"),
        ("HTTP Error 429: Too Many Requests", "rate-limiting"),
        ("Private video", "private"),
        ("Unsupported URL: x", "not supported"),
        ("ffmpeg not found", "ffmpeg"),
        ("Requested format is not available", "formats"),
    ])
    def test_translates_known_errors(self, raw, needle):
        assert needle in dl._friendly_error(raw).lower()

    def test_words_that_merely_contain_bot_are_not_treated_as_a_bot_check(self):
        assert "authentication" not in dl._friendly_error("both streams ended early")

    def test_passes_unknown_errors_through(self):
        assert dl._friendly_error("something odd") == "something odd"


class TestProbe:
    def test_falls_back_to_yt_dlp_when_the_request_fails(self, monkeypatch):
        def fail(*a, **k):
            raise requests.ConnectionError("down")

        monkeypatch.setattr(dl.requests, "head", fail)
        assert dl.probe_url("https://example.test/x") == "ydlp"

    @pytest.mark.parametrize("headers,kind", [
        ({"Content-Disposition": "attachment; filename=a.bin"}, "file"),
        ({"Content-Type": "text/html"}, "ydlp"),
        ({"Content-Type": "application/zip"}, "file"),
    ])
    def test_reads_the_response_headers(self, monkeypatch, headers, kind):
        monkeypatch.setattr(dl.requests, "head", lambda *a, **k: FakeResponse(headers))
        assert dl.probe_url("https://example.test/x") == kind


class TestStorage:
    def test_reports_files_sizes_and_folder(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))
        (tmp_path / "b.mp3").write_bytes(b"12")
        (tmp_path / "A.mp3").write_bytes(b"1234")
        info = dl.get_storage_info()
        assert [f["name"] for f in info["files"]] == ["A.mp3", "b.mp3"]
        assert info["total_bytes"] == 6
        assert info["folder"] == str(tmp_path)

    def test_scan_finds_only_recent_files(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "DOWNLOAD_DIR", str(tmp_path))
        old = tmp_path / "old.mp3"
        old.write_bytes(b"x")
        os.utime(old, (1, 1))
        (tmp_path / "new.mp3").write_bytes(b"x")
        assert dl._scan_new_files(__import__("time").time() - 5) == ["new.mp3"]
