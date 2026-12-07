# AI Agent Instructions

This document provides guidance for AI coding assistants (Claude, Cursor, Copilot, etc.) working on this codebase.

It is the home for agent guidance specifically. Documentation written for people
lives in [docs/](docs/) and is linked from the README: [installation](docs/installation.md),
[configuration](docs/configuration.md), [voices](docs/voices.md),
[SkywarnPlus-NG](docs/skywarnplus-ng.md), [sound pack](docs/soundpack.md) and
[development](docs/development.md). When a change alters how asl-tts-ng is
installed, configured or developed, update the relevant page there as well as this one.

## About asl-tts-ng

asl-tts-ng is a drop-in replacement for AllStarLink 3's `asl-tts`. It speaks with
ElevenLabs voices (`output_format=ulaw_8000`), caches clips on disk, and runs the
stock Piper `/usr/bin/asl-tts` on any failure. Its main caller is SkywarnPlus-NG,
which uses it for weather alerts. It also re-records saytime-weather-rb's word clips
(`build-soundpack`).

The whole program is `asl_tts_ng.py`. Tests are in `tests/test_asl_tts_ng.py`.

## For AI Agents

**CRITICAL**: When working in this repository, follow these rules:

### 1. Never Weaken the Fallback

Weather alerts must never go silent. Every failure, expected or not, must end in
`os.execv` of the `fallback` program (`/usr/bin/asl-tts`) with the caller's arguments.

❌ **Don't:**
- catch an exception and return without falling back;
- add a network call, retry or wait that isn't inside the `timeout` deadline;
- let a config or logging problem stop the program before it can fall back;
- remove or narrow `_last_resort`, or the broad `except` in `tts_main`.

✅ **Do:** add a test in the `Fallback` class for every new failure mode, and check
`assert_fell_back` passes for it.

### 2. Standard Library Only

The runtime is Python 3 standard library only. The node runs Python 3.13 with no pip
packages, and `install.sh` copies a single file. Don't add runtime dependencies to
`pyproject.toml` or imports outside the standard library. Dev tools (pytest, ruff) go
in the `dev` dependency group.

### 3. Never Log or Commit Keys

- Never log, print or put the API key in an exception message. Tests use `FAKE_KEY`
  and `assert_key_not_logged`; keep that check on any new path that handles the key.
- Never commit a real key, a `.conf` file or a `.env` file. `.gitignore` ignores
  `*.conf` except the example.
- Example node numbers are `123456`. Don't use a real node number, callsign,
  location or county in docs or tests.

### 4. Keep asl-tts Compatibility

The flags and output match the stock script: `-n NODE -t TEXT [-f FILE] [-v VOICE]
[-cp]`, writing `FILE.ul` (8 kHz mono μ-law). Argument errors go to `asl-tts` so it
prints its own usage. Don't add new flags to the TTS mode; new behaviour goes in a
config key or a subcommand.

### 5. Run Tests and Lint

Before you finish, run everything CI runs:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

`bash -n install.sh` checks the installer's syntax. `install.sh` must never
overwrite an existing `/etc/asl-tts-ng.conf`, and must keep it root:asterisk 0640.

### 6. Keep Docs in Sync

A new or changed config key goes in `asl-tts-ng.conf.example`, `DEFAULTS` in
`asl_tts_ng.py` and [docs/configuration.md](docs/configuration.md). A new command goes
in the module docstring and [docs/installation.md](docs/installation.md). Keep the
README to an overview, quick start and links.

### 7. Pull Request Format

Open PRs with `gh pr create` and follow the template at
`.github/pull_request_template.md`. **`gh pr create` does not auto-apply the
template**, so fill the sections in yourself and pass them with `--body-file`.
State honestly what was tested, and whether anything was tried on a real node.

## Sadr

### Build and test
- Run `uv sync --locked`, then `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` and `bash -n install.sh`. CI runs only uv's default Python, and the node runs Python 3.13, so also run `uv run --python 3.13 pytest`.

### Security notes
- `api_base` comes from /etc/asl-tts-ng.conf, which install.sh keeps root:asterisk 0640, or from the `ASL_TTS_NG_API_BASE` or `ASL_TTS_NG_CONFIG` environment variable. Command-line arguments never set it. Open it only with http and https handlers, so that Semgrep's dynamic-urllib-use-detected rule does not apply. Upkeep PR #1 adds `_open_http` for this, and new API calls go through it.
