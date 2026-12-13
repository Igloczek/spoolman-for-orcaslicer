# Contributing

Requirements: Python 3.10 or newer and [uv](https://docs.astral.sh/uv/) (for ruff). To try a change in OrcaSlicer, `python3 dev/install.py` builds the plugin and copies it into OrcaSlicer's plugin folder.

```sh
scripts/verify   # everything CI runs: ruff, the tests, the build, the tests against the built file
```

The plugin is the package in `src/spoolman_for_orcaslicer/`, with no dependencies beyond Python's standard library and OrcaSlicer's `orca` module. OrcaSlicer installs a plugin as one file, so `python3 scripts/build.py` bundles the package into `dist/spoolman_for_orcaslicer.py`. For the bundle to work, modules import each other's names without renaming them, and no two modules define the same top-level name; the build stops if they do.

The version lives in `pyproject.toml` only; the build writes it into the plugin's header. Alpha builds change no file: the release workflow passes the tag's version to the build (`SPOOLMAN_PLUGIN_VERSION`), and `scripts/release.py` checks the tag and writes their notes. There are no betas: `main` is only released as stable. `scripts/prune.py` lists obsolete alphas and leftover betas (a dry run) and, with `--delete`, deletes their releases and tags; stable releases are never touched.

Keep changes focused and add a regression test for behavior changes. User-facing changes update the README and `CHANGELOG.md`.

By participating, you agree to follow the [Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct/).
