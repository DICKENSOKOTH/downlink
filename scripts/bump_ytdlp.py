"""Pin the newest stable yt-dlp, bump the patch version and add a changelog entry."""

import json
import os
import re
import urllib.request
from datetime import date
from pathlib import Path
from typing import Callable, NamedTuple, Optional

ROOT = Path(__file__).resolve().parent.parent
PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
FETCH_TIMEOUT_S = 30

YTDLP_VERSION = re.compile(r"^\d{4}\.\d{2}\.\d{2}(\.\d+)?$")
APP_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
PIN = re.compile(r"^(yt-dlp(?:\[[^\]]*\])?==)(\S+)$", re.MULTILINE)
UNRELEASED_HEADING = "## [Unreleased]\n"
UNRELEASED_LINK = re.compile(r"^\[Unreleased\]: (\S+)/compare/v\S+\.\.\.HEAD$", re.MULTILINE)


class Bump(NamedTuple):
    app_version: str
    ytdlp_version: str


def latest_ytdlp() -> str:
    """Return the newest stable yt-dlp version published on the package index."""
    with urllib.request.urlopen(PYPI_URL, timeout=FETCH_TIMEOUT_S) as response:
        version = json.load(response)["info"]["version"]
    if not YTDLP_VERSION.match(version):
        raise ValueError(f"unexpected yt-dlp version from the package index: {version!r}")
    return version


def version_key(version: str) -> tuple:
    return tuple(int(part) for part in version.split("."))


def pinned_ytdlp(requirements: str) -> str:
    match = PIN.search(requirements)
    if not match:
        raise ValueError("backend/requirements.txt has no pinned yt-dlp")
    return match.group(2)


def next_app_version(version: str) -> str:
    if not APP_VERSION.match(version):
        raise ValueError(f"unexpected app version: {version!r}")
    major, minor, patch = (int(part) for part in version.split("."))
    return f"{major}.{minor}.{patch + 1}"


def add_changelog_entry(text: str, previous: str, current: str, ytdlp: str, day: str) -> str:
    link = UNRELEASED_LINK.search(text)
    if UNRELEASED_HEADING not in text or not link:
        raise ValueError("CHANGELOG.md is missing the Unreleased heading or its compare link")
    base = link.group(1)
    entry = f"\n## [{current}] - {day}\n\n### Changed\n\n- Update yt-dlp to {ytdlp}.\n"
    text = text.replace(UNRELEASED_HEADING, UNRELEASED_HEADING + entry, 1)
    return UNRELEASED_LINK.sub(
        f"[Unreleased]: {base}/compare/v{current}...HEAD\n[{current}]: {base}/compare/v{previous}...v{current}",
        text, count=1,
    )


def bump(root: Path = ROOT, fetch: Callable[[], str] = latest_ytdlp, today: Callable[[], date] = date.today) -> Optional[Bump]:
    """Update the pin, version and changelog when a newer yt-dlp exists; return what changed or None."""
    requirements_file = root / "backend" / "requirements.txt"
    package_file = root / "package.json"
    changelog_file = root / "CHANGELOG.md"

    requirements = requirements_file.read_text(encoding="utf-8")
    latest = fetch()
    if version_key(latest) <= version_key(pinned_ytdlp(requirements)):
        return None

    package = json.loads(package_file.read_text(encoding="utf-8"))
    previous = package["version"]
    current = next_app_version(previous)
    package["version"] = current

    new_requirements = PIN.sub(lambda match: match.group(1) + latest, requirements, count=1)
    new_package = json.dumps(package, indent=2, ensure_ascii=False) + "\n"
    new_changelog = add_changelog_entry(changelog_file.read_text(encoding="utf-8"), previous, current, latest, today().isoformat())

    requirements_file.write_text(new_requirements, encoding="utf-8")
    package_file.write_text(new_package, encoding="utf-8")
    changelog_file.write_text(new_changelog, encoding="utf-8")
    return Bump(current, latest)


def main() -> None:
    result = bump()
    if result is None:
        print("[INFO] yt-dlp pin is already the newest stable version")
        return
    print(f"[OK] pinned yt-dlp {result.ytdlp_version}, app version {result.app_version}")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"version={result.app_version}\nytdlp={result.ytdlp_version}\n")


if __name__ == "__main__":
    main()
