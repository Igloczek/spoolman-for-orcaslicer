# Contributing

Requirements: Python 3.10 or newer and [uv](https://docs.astral.sh/uv/) (for ruff). To try a change in OrcaSlicer, `python3 dev/install.py` builds the plugin and copies it into OrcaSlicer's plugin folder.

```sh
scripts/verify          # everything CI runs: ruff, the tests, the build, the tests against the built file
python3 scripts/guard.py  # before a release: the real-path tests, and every changed line of src/ run by a test
```

`tests/test_real_spoolman.py` replays recordings of real Spoolman servers (the oldest supported release and the latest) through the plugin's own HTTP client, sync, push and booking. When a change alters what the plugin asks Spoolman, or a new Spoolman release is out, record them again with `python3 dev/record_spoolman.py` (needs Docker; it starts a throwaway Spoolman with made-up spools).

The plugin is the package in `src/spoolman_for_orcaslicer/`, with no dependencies beyond Python's standard library and OrcaSlicer's `orca` module. OrcaSlicer installs a plugin as one file, so `python3 scripts/build.py` bundles the package into `dist/spoolman_for_orcaslicer.py`. For the bundle to work, modules import each other's names without renaming them, and no two modules define the same top-level name; the build stops if they do.

The version lives in `pyproject.toml` only; the build writes it into the plugin's header. Alpha builds change no file: the release workflow passes the tag's version to the build (`SPOOLMAN_PLUGIN_VERSION`), and `scripts/release.py` checks the tag and writes their notes. There are no betas: `main` is only released as stable. `scripts/prune.py` lists obsolete alphas and leftover betas (a dry run) and, with `--delete`, deletes their releases and tags; stable releases are never touched.

Keep changes focused and add a regression test for behavior changes. User-facing changes update the README and `CHANGELOG.md`.

By participating, you agree to follow the [Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct/).

## Releasing

When and what to release is decided by the project's playbook in [`.agent/oss/`](.agent/oss/README.md). The mechanics here:

- **Stable:** a `Release X.Y.Z` pull request sets `version` in `pyproject.toml` and adds the `CHANGELOG.md` section (`## X.Y.Z - YYYY-MM-DD`, `### Added` / `### Changed` / `### Fixed`, in user language, crediting reporters and contributors). Run `scripts/verify` and `python3 scripts/guard.py` on it. After it merges, tag the merge commit and push the tag by name: `git tag vX.Y.Z <sha> && git push origin vX.Y.Z` (never `--tags`). `.github/workflows/release.yml` checks the tag matches `pyproject.toml`, runs `scripts/verify` and publishes the release with the built `spoolman_for_orcaslicer.py` and the changelog section as notes. Release notes are short: a one-line lead, bullets that open with a bold user-facing sentence, then how to install.
- **Alpha** (`vX.Y.Z-alpha.<issue>.<n>`): from the fix's unmerged branch, up to date with `main` (it may lack changes to `.agent/oss/`, which the release never runs), whose release tooling (`.github/`, `scripts/release.py`, `scripts/release-check`, `scripts/verify`) is identical to `main`'s. On the exact commit with a clean tree, `scripts/release-check <tag>` runs what the workflow will (the tag's format and number, the issue is open, the branch lacks nothing else from `main`, `scripts/verify` on the plugin built with the tag's version) and prints the notes; then push the branch, `git tag <tag> <sha> && git push origin <tag>`. The workflow builds the plugin with the tag's version (`SPOOLMAN_PLUGIN_VERSION`) in a read-only job, and a second job that runs no repository code publishes it as a pre-release, never Latest. `scripts/release.py` takes the next `<n>` from the issue's tags and the numbers its marked agent comments name, and refuses a beta, an alpha on `main` or a skipped or repeated number. If a run fails, cut the next `<n>`; the failed tag is never moved or reused.
- **Prune:** `python3 scripts/prune.py` lists obsolete alphas and leftover betas and why (a dry run); read it, then `--delete`.
