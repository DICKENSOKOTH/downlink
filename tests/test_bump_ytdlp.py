import json
from datetime import date

import pytest

import bump_ytdlp as tool

CHANGELOG = """# Changelog

## [Unreleased]

## [2.0.0] - 2026-12-16

### Added

- Something.

[Unreleased]: https://example.test/org/repo/compare/v2.0.0...HEAD
[2.0.0]: https://example.test/org/repo/compare/v1.0.0...v2.0.0
"""


def make_repo(tmp_path, pin="2026.12.12", version="2.0.0", changelog=CHANGELOG, requirements=None):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "requirements.txt").write_text(
        requirements if requirements is not None else f"fastapi\nyt-dlp[default]=={pin}\nrequests\n", encoding="utf-8")
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "downlink", "version": version, "build": {"appId": "x"}}, indent=2) + "\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return tmp_path


def snapshot(root):
    return {p.name: p.read_text(encoding="utf-8") for p in (root / "backend" / "requirements.txt", root / "package.json", root / "CHANGELOG.md")}


def run(root, latest):
    return tool.bump(root, fetch=lambda: latest, today=lambda: date(2026, 12, 20))


class TestBump:
    def test_pins_the_newer_version_and_bumps_the_patch_number(self, tmp_path):
        root = make_repo(tmp_path)
        assert run(root, "2026.12.19") == tool.Bump("2.0.1", "2026.12.19")
        assert "yt-dlp[default]==2026.12.19" in (root / "backend" / "requirements.txt").read_text()
        assert json.loads((root / "package.json").read_text())["version"] == "2.0.1"

    def test_leaves_other_requirements_and_package_fields_untouched(self, tmp_path):
        root = make_repo(tmp_path)
        run(root, "2026.12.19")
        assert (root / "backend" / "requirements.txt").read_text() == "fastapi\nyt-dlp[default]==2026.12.19\nrequests\n"
        assert json.loads((root / "package.json").read_text())["build"] == {"appId": "x"}

    def test_adds_a_changelog_entry_and_moves_the_compare_links(self, tmp_path):
        root = make_repo(tmp_path)
        run(root, "2026.12.19")
        text = (root / "CHANGELOG.md").read_text()
        assert "## [Unreleased]\n\n## [2.0.1] - 2026-12-20\n\n### Changed\n\n- Update yt-dlp to 2026.12.19.\n\n## [2.0.0]" in text
        assert "[Unreleased]: https://example.test/org/repo/compare/v2.0.1...HEAD\n[2.0.1]: https://example.test/org/repo/compare/v2.0.0...v2.0.1\n[2.0.0]:" in text

    def test_does_nothing_when_the_pin_is_already_current(self, tmp_path):
        root = make_repo(tmp_path)
        before = snapshot(root)
        assert run(root, "2026.12.12") is None
        assert snapshot(root) == before

    def test_does_nothing_when_the_index_reports_an_older_version(self, tmp_path):
        root = make_repo(tmp_path)
        before = snapshot(root)
        assert run(root, "2026.11.30") is None
        assert snapshot(root) == before

    def test_running_twice_changes_nothing_the_second_time(self, tmp_path):
        root = make_repo(tmp_path)
        run(root, "2026.12.19")
        after_first = snapshot(root)
        assert run(root, "2026.12.19") is None
        assert snapshot(root) == after_first

    def test_a_fourth_version_part_counts_as_newer(self, tmp_path):
        root = make_repo(tmp_path)
        assert run(root, "2026.12.12.1") is not None

    @pytest.mark.parametrize("requirements", ["fastapi\nyt-dlp[default]\n", "fastapi\nyt-dlp>=2026.1.1\n", "fastapi\n"])
    def test_refuses_requirements_without_an_exact_yt_dlp_pin(self, tmp_path, requirements):
        root = make_repo(tmp_path, requirements=requirements)
        before = snapshot(root)
        with pytest.raises(ValueError, match="pinned yt-dlp"):
            run(root, "2026.12.19")
        assert snapshot(root) == before

    @pytest.mark.parametrize("changelog", ["# Changelog\n\n## [2.0.0] - 2026-12-16\n", "# Changelog\n\n## [Unreleased]\n\n## [2.0.0] - 2026-12-16\n"])
    def test_writes_nothing_when_the_changelog_cannot_take_the_entry(self, tmp_path, changelog):
        root = make_repo(tmp_path, changelog=changelog)
        before = snapshot(root)
        with pytest.raises(ValueError, match="CHANGELOG"):
            run(root, "2026.12.19")
        assert snapshot(root) == before

    def test_writes_nothing_when_the_app_version_is_malformed(self, tmp_path):
        root = make_repo(tmp_path, version="2.0")
        before = snapshot(root)
        with pytest.raises(ValueError, match="app version"):
            run(root, "2026.12.19")
        assert snapshot(root) == before


class TestVersions:
    @pytest.mark.parametrize("old,new", [("2.0.0", "2.0.1"), ("2.0.9", "2.0.10"), ("9.9.9", "9.9.10")])
    def test_bumps_only_the_patch_number(self, old, new):
        assert tool.next_app_version(old) == new

    @pytest.mark.parametrize("bad", ["2.0", "2.0.0.1", "v2.0.0", "2.0.x", ""])
    def test_refuses_malformed_app_versions(self, bad):
        with pytest.raises(ValueError):
            tool.next_app_version(bad)

    def test_compares_versions_by_number_not_by_text(self):
        assert tool.version_key("2026.12.9") < tool.version_key("2026.12.10")
        assert tool.version_key("2026.12.12") < tool.version_key("2026.12.12.1")


class TestLatestFromIndex:
    class Reply:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, *a):
            return self.body

    def reply(self, version):
        return self.Reply(json.dumps({"info": {"version": version}}).encode())

    def test_returns_the_version_the_index_reports(self, monkeypatch):
        monkeypatch.setattr(tool.urllib.request, "urlopen", lambda url, timeout: self.reply("2026.12.19"))
        assert tool.latest_ytdlp() == "2026.12.19"

    @pytest.mark.parametrize("bad", ["2026.12.19rc1", "1.0", "latest", "2026.12.19; rm -rf /", ""])
    def test_refuses_a_version_that_does_not_look_like_a_stable_release(self, monkeypatch, bad):
        monkeypatch.setattr(tool.urllib.request, "urlopen", lambda url, timeout: self.reply(bad))
        with pytest.raises(ValueError, match="unexpected yt-dlp version"):
            tool.latest_ytdlp()

    def test_asks_the_index_over_https_with_a_timeout(self, monkeypatch):
        seen = {}

        def fake(url, timeout):
            seen.update(url=url, timeout=timeout)
            return self.reply("2026.12.19")

        monkeypatch.setattr(tool.urllib.request, "urlopen", fake)
        tool.latest_ytdlp()
        assert seen["url"].startswith("https://") and seen["timeout"] > 0

    def test_lets_a_network_failure_propagate(self, monkeypatch):
        def down(url, timeout):
            raise OSError("no route")

        monkeypatch.setattr(tool.urllib.request, "urlopen", down)
        with pytest.raises(OSError):
            tool.latest_ytdlp()
