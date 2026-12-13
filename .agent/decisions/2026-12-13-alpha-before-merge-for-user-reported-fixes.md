# Alpha before merge for user-reported fixes; pre-release versions come from the tag

**Decision (maintainer, 2026-12-13):** a fix for a problem a user reported gets an alpha build from its unmerged branch, `vX.Y.Z-alpha.<issue>.<n>`, published as a GitHub pre-release (never Latest). The PR merges only after the reporter or another affected user explicitly confirms the alpha works; then it ships as a normal patch release. No reply after 7 days: one reminder, then it stays open and the maintainer decides. "Fixed" is written only when a named test proves it. Betas, `vX.Y.Z-beta.<n>`, are previews of `main` only. Dependabot, refactors and unreported work keep the old flow. Supersedes the "never `--prerelease`" part of `2026-12-11-0x-releases-are-normal-releases.md`: stable releases stay normal and Latest.

**Why:** issues were declared fixed and the reporters came back several times saying it still didn't work.

**Mechanism:** an alpha or beta changes no file. `scripts/release.py`, run by the release workflow and locally by `scripts/release-check`, checks the tag and writes generated notes; the workflow builds and tests the plugin with `SPOOLMAN_PLUGIN_VERSION` set to the tag's version, publishes with `--prerelease --latest=false`, then checks GitHub's Latest is still the newest stable release. Rejected: a commit on the fix branch setting an alpha version in `pyproject.toml` (it must be undone before every merge, and a missed revert leaves an alpha version on `main`), and rebuilding after `scripts/verify` (the published file would not be the tested one).

**Guards and their reasons:**
- An alpha's branch may not change `.github/workflows/`, `scripts/` or `pyproject.toml`: a tag push runs the tagged commit's workflow with write access, so only `main`'s tooling may decide what becomes Latest. External PRs are re-pushed to a branch here before tagging.
- `X.Y.Z` is the next patch or minor of the latest release, whose tag must be in the alpha's history: a stale branch would otherwise give the reporter a build without fixes they already had, and a typo like `0.30.0` or a 1.0.0 (the maintainer's call) would pass.
- `<n>` counts per issue and never restarts, so "alpha.60.2" names one build.
- An alpha on `main` is refused (main gets a beta), so "merge first, alpha later" can't happen.
- The merge must carry the confirmed code: `git diff <alpha tag> <PR head> -- src/` empty apart from a rebase on `main`.
- The asset name stays `spoolman_for_orcaslicer.py`: OrcaSlicer keys a plugin by its file name, so a renamed file installs as a second plugin.
