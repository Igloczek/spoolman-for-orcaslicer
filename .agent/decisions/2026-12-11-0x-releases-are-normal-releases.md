# 0.x releases are normal releases, not pre-releases

**Decision:** every release, 0.x included, is a normal GitHub release marked Latest. The release workflow never passes `--prerelease` for a stable `vX.Y.Z` tag. Since 2026-12-13 only alpha builds are pre-releases (`2026-12-13-alpha-before-merge-for-user-reported-fixes.md`; betas were dropped the same day, `2026-12-13-release-on-confirmation-no-betas.md`).

**Why:** the maintainer, 2026-12-11 (PR #2): "the 0.x is enough to say this isn't ready". A pre-release hides the plugin from the repository's Latest release and breaks the `releases/latest/download/spoolman_for_orcaslicer.py` link the README uses.
