# 0.x until OrcaSlicer 2.6 ships; 1.0.0 needs the maintainer

**Decision:** releases are 0.x (first: 0.1.0, 2026-12-11). 1.0.0 comes once OrcaSlicer 2.6 is released and every feature is tested on it, and only with the maintainer's approval. OrcaSlicer 2.5 is the minimum; a 2.6 nightly is recommended for live updates (the Spoolman tab turned out to work on 2.5 too, `knowledge/orcaslicer-2-5-vs-2-6.md`).

**Why:** the maintainer's call on 2026-12-11 (8a8c694): the plugin leans on APIs that only 2.6 nightlies have, so calling it 1.0 before 2.6 ships would promise more than a stable OrcaSlicer delivers.

**How to apply:** the README says it ("2.5 vs 2.6 nightly" and the status note). When the upstream watch sees OrcaSlicer 2.6 released, tell the maintainer; the road to 1.0.0 starts there.
