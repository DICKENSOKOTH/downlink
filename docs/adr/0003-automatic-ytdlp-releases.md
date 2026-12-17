# 0003 - Automatic yt-dlp releases

## Decision

A weekly workflow pins the newest stable yt-dlp from the package index, raises the patch version, runs the tests, commits to `main`, tags the version and starts the release workflow. The release workflow builds both platforms, smoke-tests the engine and publishes the release only after every platform succeeded. Installed apps update through the existing auto-updater.

## Reason

Sites change often and yt-dlp must follow. A packaged engine cannot update yt-dlp itself, so the only delivery path that needs no action from the maintainer or the user is a new release.

## Threat model (STRIDE)

- Tampering: a malicious or broken yt-dlp release would reach users without review. Mitigations: only versions matching `YYYY.MM.DD[.N]` from the package index over https are accepted; the tests and the engine smoke test must pass; actions are pinned to commit hashes. Residual risk: a compromised upstream release that passes the tests. Accepted for a free tool; disable the workflow to stop it.
- Spoofing and repudiation: every change is a visible commit by the Actions bot and a tag, with a changelog entry.
- Elevation of privilege: the workflow holds only the repository token with contents and actions write. No other secret is used. The version is validated before it reaches any shell command and passed through environment variables.
- Denial of service: a bad release reaches users within hours and there is no automatic rollback. Recovery is a new release with a higher version.
- Information disclosure: none; nothing from users is sent.

## Alternatives rejected

- Download and run yt-dlp inside the installed app: executes code fetched at runtime and needs its own integrity checks and a rework of the packaging.
- Publish by hand: needs the maintainer for every yt-dlp change, which is the problem being solved.
- Publish without a smoke test: ships a build that may not start.
