# Agents close issues only for spam, off-topic, duplicates, a reporter's confirmation or the maintainer's decision

> **Superseded by the shared playbook (2026-12-13, `2026-12-13-adopt-oss-autopilot-playbook.md`).** The rules for closing (`.agent/oss/topics/closing.md`, `standing-rules.md` rule 7) are in `.agent/oss/`, which wins where this note differs. Kept for the history and reasons.

**Decision (maintainer, 2026-12-13):** an agent closes an issue only when it is spam, off-topic or not about this project, a duplicate (linking the original), when the reporter confirms it is fixed, answered or no longer needed, or when the maintainer decides. Nothing closes on a timer or by default: no reply, no reproduction, `awaiting-confirmation`, a fix that shipped without a confirmation, an answer the reporter hasn't acknowledged, a dropped fix. The 7-day reminder and the escalation after it never close an issue.

**Out-of-scope requests stay open.** A request for something in "What doesn't matter" (other slicers, rebuilding Spoolman's UI, runtime dependencies, non-Klipper measured booking) is about this project, so it gets the explanation and `wontfix` but stays open; the daily sweep lists open `wontfix` issues for the maintainer, who closes them or not. Only a request that is not about this project at all counts as off-topic.

**Why:** an issue closed on an agent's assumption hides a problem the reporter may still have, and closing someone's request is the maintainer's call. `.github/triage.md` "Closing issues" overrides the generic triage procedure, which also closes issues as "answered" or "already shipped".

**Not covered:** closing pull requests (a dropped fix's PR, an external PR after its re-pushed branch merges) is unchanged.
