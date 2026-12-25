"""What scripts/prune.py deletes: obsolete alphas and leftover betas, never a stable release or a number's last record."""

import io
import sys
import unittest
import unittest.mock
from contextlib import redirect_stdout
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import prune  # noqa: E402
import release  # noqa: E402

MARK = "<!-- triage-agent -->\n\n> 🤖 **AI agent reply.**\n\n"
STABLES = ("0.1.0", "0.2.0", "0.2.1")


def agent(created: str, body: str) -> prune.Comment:
    return prune.Comment(created, MARK + body, agent=True)


def user(created: str, body: str) -> prune.Comment:
    return prune.Comment(created, body, agent=False)


def thread(
    *comments: prune.Comment, open_: bool = True, fix_released: str = "", fix_pending: bool = False
) -> prune.Thread:
    return prune.Thread(open=open_, comments=comments, fix_released=fix_released, fix_pending=fix_pending)


ONE_TWO = (
    user("2026-12-01T00:00:00Z", "Booking fails on my printer."),
    agent("2026-12-02T00:00:00Z", "Please install `0.2.2-alpha.60.1`."),
    user("2026-12-03T00:00:00Z", "alpha.60.1 still fails."),
    agent("2026-12-04T00:00:00Z", "Please install `0.2.2-alpha.60.2`. The 0.2.2-alpha.60.1 build is gone."),
)


def verdicts(tags, threads, stables=STABLES) -> dict[str, tuple[bool, str]]:
    return {v.tag: (v.delete, v.reason) for v in prune.plan(tags, stables, threads)}


class Stable(unittest.TestCase):
    def test_is_never_a_candidate(self):
        out = verdicts(["v0.1.0", "v0.2.0", "v0.2.1", "v0.3.0"], {}, stables=("0.1.0", "0.2.0", "0.2.1", "0.3.0"))
        self.assertEqual(out, {})

    def test_delete_refuses_a_stable_tag_or_a_release_that_is_not_a_prerelease(self):
        calls = []
        for tag, rel in (
            ("v0.2.1", {"tag_name": "v0.2.1", "prerelease": False}),
            ("v0.2.1", None),
            ("v0.2.2-alpha.60.1", {"tag_name": "v0.2.2-alpha.60.1", "prerelease": False}),
            ("v0.2.2-beta.1", {"tag_name": "v0.2.2-beta.1", "prerelease": False}),
            ("v0.2.2-alpha.60.1", {"tag_name": "v0.2.3-alpha.60.1", "prerelease": True}),
            ("latest", None),
        ):
            with self.subTest(tag), self.assertRaises(release.ReleaseError):
                prune.delete(tag, rel, calls.append)
        with self.assertRaisesRegex(release.ReleaseError, "draft"):
            prune.delete(
                "v0.2.2-beta.1", {"tag_name": "v0.2.2-beta.1", "prerelease": True, "draft": True}, calls.append
            )
        with self.assertRaisesRegex(release.ReleaseError, "Latest"):
            prune.delete(
                "v0.2.2-beta.1", {"tag_name": "v0.2.2-beta.1", "prerelease": True}, calls.append, "v0.2.2-beta.1"
            )
        self.assertEqual(calls, [])

    def test_delete_removes_a_prerelease_with_its_tag_or_a_tag_without_a_release(self):
        calls = []
        prune.delete("v0.2.2-alpha.60.1", {"tag_name": "v0.2.2-alpha.60.1", "prerelease": True}, calls.append)
        prune.delete("v0.2.2-beta.1", None, calls.append)
        self.assertEqual(
            calls,
            [
                ["gh", "release", "delete", "v0.2.2-alpha.60.1", "-R", release.SLUG, "--cleanup-tag", "--yes"],
                ["gh", "api", "-X", "DELETE", f"repos/{release.SLUG}/git/refs/tags/v0.2.2-beta.1"],
            ],
        )


class Beta(unittest.TestCase):
    def test_goes_once_its_version_or_a_later_one_is_released(self):
        out = verdicts(["v0.2.1-beta.1", "v0.2.1-beta.2", "v0.2.0-beta.1"], {})
        self.assertTrue(all(delete for delete, _ in out.values()), out)
        self.assertIn("v0.2.1", out["v0.2.1-beta.2"][1])

    def test_of_an_unreleased_version_stays(self):
        self.assertEqual(verdicts(["v0.2.2-beta.1"], {})["v0.2.2-beta.1"][0], False)


class ResolvedAlphas(unittest.TestCase):
    def test_of_a_closed_issue_all_go(self):
        out = verdicts(["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2"], {"60": thread(*ONE_TWO, open_=False)})
        self.assertEqual({tag: delete for tag, (delete, _) in out.items()}, dict.fromkeys(out, True))
        self.assertIn("#60 is closed", out["v0.2.2-alpha.60.2"][1])

    def test_of_an_open_issue_whose_fix_is_released_all_go(self):
        out = verdicts(["v0.2.2-alpha.60.2"], {"60": thread(*ONE_TWO, fix_released="0.2.2")})
        self.assertEqual(out["v0.2.2-alpha.60.2"], (True, "its fix is in v0.2.2"))

    def test_stay_while_the_thread_does_not_name_them(self):
        # Deleting the only record of a number would let release.py cut it again.
        out = verdicts(["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.3"], {"60": thread(*ONE_TWO, open_=False)})
        self.assertEqual(out["v0.2.2-alpha.60.1"][0], True)
        self.assertEqual(out["v0.2.2-alpha.60.3"][0], False)
        self.assertIn("no marked comment on #60 names it", out["v0.2.2-alpha.60.3"][1])

    def test_stay_while_only_comments_their_authors_can_edit_name_them(self):
        # A reporter can delete their own comment, and with it the number's only record.
        comments = (user("2026-12-03T00:00:00Z", "alpha.60.1 still fails"),)
        out = verdicts(["v0.2.2-alpha.60.1"], {"60": thread(*comments, open_=False)})
        self.assertEqual(out["v0.2.2-alpha.60.1"][0], False)

    def test_of_a_closed_issue_stay_while_the_fix_pr_is_open_or_unreleased(self):
        # The reporter closed it mid-test, or a merge auto-closed it before the release.
        out = verdicts(
            ["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2"], {"60": thread(*ONE_TWO, open_=False, fix_pending=True)}
        )
        self.assertEqual(out["v0.2.2-alpha.60.2"][0], False)
        self.assertIn("closed, but its fix PR", out["v0.2.2-alpha.60.2"][1])
        self.assertEqual(out["v0.2.2-alpha.60.1"], (True, "superseded by alpha.60.2"))

    def test_with_no_thread_stay(self):
        self.assertEqual(verdicts(["v0.2.2-alpha.61.1"], {})["v0.2.2-alpha.61.1"][0], False)


class OpenIssueAlphas(unittest.TestCase):
    def test_the_newest_stays_and_a_superseded_one_goes(self):
        out = verdicts(["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2"], {"60": thread(*ONE_TWO)})
        self.assertEqual(out["v0.2.2-alpha.60.2"][0], False)
        self.assertEqual(out["v0.2.2-alpha.60.1"], (True, "superseded by alpha.60.2"))

    def test_a_failed_tag_without_a_release_is_superseded_too(self):
        # .1's run failed and was never announced; .2 was. Thread names 2 >= 1.
        comments = (agent("2026-12-04T00:00:00Z", "Please install `0.2.2-alpha.60.2`."),)
        out = verdicts(["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2"], {"60": thread(*comments)})
        self.assertEqual(out["v0.2.2-alpha.60.1"][0], True)

    def test_a_superseded_one_stays_while_the_reporter_is_still_on_it(self):
        comments = (
            *ONE_TWO,
            user("2026-12-05T00:00:00Z", "Still testing 0.2.2-alpha.60.1, will try the new one later"),
        )
        out = verdicts(["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2"], {"60": thread(*comments)})
        self.assertEqual(out["v0.2.2-alpha.60.1"][0], False)
        self.assertIn("still", out["v0.2.2-alpha.60.1"][1])

    def test_once_the_reporter_moved_on_it_goes(self):
        comments = (
            *ONE_TWO,
            user("2026-12-05T00:00:00Z", "Still on alpha.60.1"),
            user("2026-12-06T00:00:00Z", "alpha.60.2 works!"),
        )
        out = verdicts(["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2"], {"60": thread(*comments)})
        self.assertEqual(out["v0.2.2-alpha.60.1"][0], True)

    def test_a_reply_before_the_newer_alphas_comment_does_not_keep_it(self):
        self.assertEqual(
            verdicts(["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2"], {"60": thread(*ONE_TWO)})["v0.2.2-alpha.60.1"][0], True
        )

    def test_a_superseded_one_stays_until_a_marked_comment_announces_the_newer_one(self):
        comments = (
            agent("2026-12-02T00:00:00Z", "Please install `0.2.2-alpha.60.1`."),
            user("2026-12-03T00:00:00Z", "I saw a 0.2.2-alpha.60.2 on the releases page?"),  # not an announcement
        )
        out = verdicts(["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2"], {"60": thread(*comments)})
        self.assertEqual(out["v0.2.2-alpha.60.1"][0], False)
        self.assertEqual(out["v0.2.2-alpha.60.2"][0], False)

    def test_other_issues_numbers_do_not_count(self):
        comments = (
            agent("2026-12-02T00:00:00Z", "Please install `0.2.2-alpha.160.2`, 0.2.2-alpha.6.2 or alpha.600.2."),
        )
        out = verdicts(["v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2"], {"60": thread(*comments)})
        self.assertEqual(out["v0.2.2-alpha.60.1"][0], False)

    def test_numbers_are_read_whole(self):
        self.assertEqual(release.named_alphas("alpha.60.10, alpha.60.1x, alpha.60.01, xalpha.60.5", "60"), (1, 10))


class Gather(unittest.TestCase):
    """gather() reads GitHub through gh_api; a fake answers it here."""

    def fake(self, routes: dict):
        def gh(path: str) -> list:
            if path not in routes:
                raise AssertionError(f"unexpected gh api {path}")
            answer = routes[path]
            if isinstance(answer, Exception):
                raise answer
            return answer

        return gh

    ROUTES: ClassVar[dict] = {
        "tags": [
            {"name": "v0.2.1", "commit": {"sha": "s021"}},
            {"name": "v0.2.2-alpha.60.1", "commit": {"sha": "a1"}},
            {"name": "v0.2.2-alpha.60.2", "commit": {"sha": "a2"}},
            {"name": "v0.2.2-alpha.61.1", "commit": {"sha": "b1"}},
            {"name": "v0.2.2-beta.1", "commit": {"sha": "m1"}},
            {"name": "unrelated", "commit": {"sha": "x"}},
        ],
        "releases": [
            {"tag_name": "v0.2.1", "prerelease": False, "draft": False},
            {"tag_name": "v0.2.0", "prerelease": False, "draft": True},
            {"tag_name": "v0.2.2-alpha.60.2", "prerelease": True, "draft": False},
        ],
        "issues/60": [{"state": "open", "body": "it breaks", "author_association": "NONE"}],
        "issues/60/comments": [
            {"created_at": "2026-12-02T00:00:00Z", "author_association": "OWNER", "body": MARK + "0.2.2-alpha.60.1"},
            {"created_at": "2026-12-03T00:00:00Z", "author_association": "NONE", "body": MARK + "fake marker"},
            {"created_at": "2026-12-04T00:00:00Z", "author_association": "OWNER", "body": "no marker"},
        ],
        "issues/61": [{"state": "closed", "body": "", "author_association": "NONE"}],
        "issues/61/comments": [],
        "issues/60/timeline": [{"event": "labeled"}],
        "issues/61/timeline": [],
        "commits/a1/pulls": [],
        "commits/a2/pulls": [
            {"number": 5, "state": "closed", "merged_at": None, "merge_commit_sha": "zz"},
            {"number": 6, "state": "closed", "merged_at": "2026-12-05T00:00:00Z", "merge_commit_sha": "m60"},
        ],
        "compare/m60...v0.2.1": [{"status": "ahead"}],
        "commits/b1/pulls": [{"number": 9, "state": "open", "merged_at": None, "merge_commit_sha": "zz"}],
        "releases/latest": [{"tag_name": "v0.2.1"}],
    }

    def test_reads_tags_releases_and_threads(self):
        facts = prune.gather(self.fake(self.ROUTES))
        self.assertEqual(facts.stables, ("0.2.1",))  # a draft is no release
        self.assertIn("v0.2.0", facts.releases)  # but its tag is not bare
        self.assertEqual(facts.latest, "v0.2.1")
        self.assertIn("v0.2.2-beta.1", facts.tags)
        self.assertEqual(facts.releases["v0.2.2-alpha.60.2"]["prerelease"], True)
        sixty = facts.threads["60"]
        self.assertTrue(sixty.open)
        self.assertEqual([c.agent for c in sixty.comments], [False, True, False, False])
        self.assertEqual(sixty.fix_released, "0.2.1")
        self.assertFalse(sixty.fix_pending)
        self.assertFalse(facts.threads["61"].open)
        self.assertTrue(facts.threads["61"].fix_pending)

    def test_a_merge_not_in_the_latest_release_is_no_released_fix(self):
        routes = {**self.ROUTES, "compare/m60...v0.2.1": [{"status": "diverged"}]}
        sixty = prune.gather(self.fake(routes)).threads["60"]
        self.assertEqual((sixty.fix_released, sixty.fix_pending), ("", True))

    def test_finds_the_fix_pr_of_a_rebased_alpha_through_the_issue(self):
        # The fix branch was rebased after .1 was cut: GitHub no longer ties the alpha's commit to any PR,
        # but the open PR's `Refs #61` cross-references the issue, which the reporter closed mid-test.
        routes = {
            **self.ROUTES,
            "commits/b1/pulls": [],
            "issues/61/timeline": [
                {
                    "event": "cross-referenced",
                    "source": {"issue": {"number": 7, "repository": {"full_name": "a/b"}, "pull_request": {}}},
                },
                {
                    "event": "cross-referenced",
                    "source": {"issue": {"number": 70, "repository": {"full_name": release.SLUG}}},
                },
                {
                    "event": "cross-referenced",
                    "source": {
                        "issue": {
                            "number": 71,
                            "repository": {"full_name": release.SLUG.upper()},
                            "pull_request": {},
                            "body": "Booking fix.\n\nRefs #61",
                        }
                    },
                },
                {  # the same PR again, from a second mention
                    "event": "cross-referenced",
                    "source": {
                        "issue": {
                            "number": 71,
                            "repository": {"full_name": release.SLUG},
                            "pull_request": {},
                            "title": "Fixes: #61",
                        }
                    },
                },
                {  # only mentions the issue: not its fix (pulls/72 is never asked)
                    "event": "cross-referenced",
                    "source": {
                        "issue": {
                            "number": 72,
                            "repository": {"full_name": release.SLUG},
                            "pull_request": {},
                            "title": "Docs",
                            "body": "Like #61 and refs #610",
                        }
                    },
                },
            ],
            "pulls/71": [{"number": 71, "state": "open", "merged_at": None, "merge_commit_sha": None}],
        }
        asked = []
        fake = self.fake(routes)
        facts = prune.gather(lambda path: asked.append(path) or fake(path))
        self.assertEqual(asked.count("pulls/71"), 1)
        self.assertTrue(facts.threads["61"].fix_pending)
        out = {v.tag: v.delete for v in prune.plan(facts.tags, facts.stables, facts.threads)}
        self.assertFalse(out.get("v0.2.2-alpha.61.1", False))

    def cross_reference(self, number: int, body: str) -> dict:
        source = {
            "number": number,
            "repository": {"full_name": release.SLUG},
            "pull_request": {},
            "title": "",
            "body": body,
        }
        return {"event": "cross-referenced", "source": {"issue": source}}

    def one_alpha(self, item: dict, **more) -> dict:
        """v0.2.4 is out and v0.2.5-alpha.38.1 is announced on #38. GitHub ties its commit to no PR, as for
        every open fork PR. The docs PR #39 (`Refs #38`) is merged and in v0.2.4."""
        return {
            "tags": [
                {"name": "v0.2.4", "commit": {"sha": "s024"}},
                {"name": "v0.2.5-alpha.38.1", "commit": {"sha": "f1"}},
            ],
            "releases": [
                {"tag_name": "v0.2.4", "prerelease": False, "draft": False},
                {"tag_name": "v0.2.5-alpha.38.1", "prerelease": True, "draft": False},
            ],
            "releases/latest": [{"tag_name": "v0.2.4"}],
            "issues/38": [{"number": 38, "state": "open", "body": "", "author_association": "NONE", **item}],
            "issues/38/comments": [
                {
                    "created_at": "2026-12-24T17:00:00Z",
                    "author_association": "OWNER",
                    "body": MARK + "Please try `0.2.5-alpha.38.1`.",
                }
            ],
            "issues/38/timeline": [self.cross_reference(39, "Refs #38.")],
            "commits/f1/pulls": [],
            "pulls/39": [
                {"number": 39, "state": "closed", "merged_at": "2026-12-24T09:34:45Z", "merge_commit_sha": "m39"}
            ],
            "compare/m39...v0.2.4": [{"status": "ahead"}],
            **more,
        }

    def pruned(self, routes: dict) -> dict[str, tuple[bool, str]]:
        facts = prune.gather(self.fake(routes))
        return verdicts(facts.tags, facts.threads, facts.stables)

    FORK_PR: ClassVar[dict] = {"pull_request": {"merged_at": None}}

    def test_an_open_fork_prs_alpha_stays_when_a_released_pr_references_it(self):
        own = {"number": 38, "state": "open", "merged_at": None, "merge_commit_sha": "test-merge"}
        routes = self.one_alpha(self.FORK_PR, **{"pulls/38": [own]})
        self.assertTrue(prune.gather(self.fake(routes)).threads["38"].fix_pending)
        self.assertFalse(self.pruned(routes)["v0.2.5-alpha.38.1"][0])

    def test_a_merged_prs_own_alpha_goes_once_it_is_released(self):
        own = {"number": 38, "state": "closed", "merged_at": "2026-12-26T00:00:00Z", "merge_commit_sha": "m38"}
        for status, gone in (("diverged", False), ("ahead", True)):
            with self.subTest(status):
                routes = self.one_alpha(
                    {**self.FORK_PR, "state": "closed"},
                    **{"pulls/38": [own], "compare/m38...v0.2.4": [{"status": status}]},
                )
                self.assertEqual(self.pruned(routes)["v0.2.5-alpha.38.1"][0], gone)

    def test_a_pr_closed_without_merging_drops_its_alpha(self):
        own = {"number": 38, "state": "closed", "merged_at": None, "merge_commit_sha": None}
        routes = self.one_alpha({**self.FORK_PR, "state": "closed"}, **{"pulls/38": [own]})
        self.assertEqual(self.pruned(routes)["v0.2.5-alpha.38.1"], (True, "#38 is closed"))

    def test_a_failed_lookup_of_the_alphas_own_pr_deletes_nothing(self):
        routes = self.one_alpha(self.FORK_PR, **{"pulls/38": release.ReleaseError("gh api failed")})
        calls = []
        with redirect_stdout(io.StringIO()), unittest.mock.patch("sys.stderr", io.StringIO()):
            code = prune.main(
                ["prune.py", "--delete"], gather=lambda: prune.gather(self.fake(routes)), run=calls.append
            )
        self.assertEqual((code, calls), (1, []))

    def test_an_open_issues_alpha_stays_when_a_released_pr_only_references_it(self):
        # #38 as an ordinary issue: the fix is in a fork PR that doesn't say `Refs #38`, so nothing finds it.
        self.assertFalse(self.pruned(self.one_alpha({}))["v0.2.5-alpha.38.1"][0])

    def test_an_older_alphas_released_pr_does_not_delete_a_newer_alpha(self):
        routes = self.one_alpha({}, **{"issues/38/timeline": []})
        routes["commits/f1/pulls"] = routes["pulls/39"]
        routes["tags"] = [*routes["tags"], {"name": "v0.2.5-alpha.38.2", "commit": {"sha": "f2"}}]
        routes["commits/f2/pulls"] = []
        routes["issues/38/comments"] = [
            *routes["issues/38/comments"],
            {"author_association": "OWNER", "body": MARK + "Please try `0.2.5-alpha.38.2`."},
        ]
        out = self.pruned(routes)
        self.assertEqual(out["v0.2.5-alpha.38.1"], (True, "superseded by alpha.38.2"))
        self.assertFalse(out["v0.2.5-alpha.38.2"][0])

    def test_a_closed_issue_with_no_pr_found_keeps_its_newest_alpha(self):
        routes = {**self.ROUTES, "commits/b1/pulls": []}
        thread = prune.gather(self.fake(routes)).threads["61"]
        self.assertFalse(thread.prs_found)
        comments = (agent("2026-12-02T00:00:00Z", "Please install `0.2.2-alpha.61.1`."),)
        closed = prune.Thread(open=False, comments=comments, prs_found=False)
        out = verdicts(["v0.2.2-alpha.61.1"], {"61": closed})
        self.assertEqual(out["v0.2.2-alpha.61.1"][0], False)
        self.assertIn("no PR", out["v0.2.2-alpha.61.1"][1])

    def test_fails_closed_when_github_cannot_answer(self):
        routes = {**self.ROUTES, "issues/61/comments": release.ReleaseError("gh api failed")}
        with self.assertRaisesRegex(release.ReleaseError, "gh api failed"):
            prune.gather(self.fake(routes))


class Main(unittest.TestCase):
    def run_main(self, argv: list[str], facts: prune.Facts) -> tuple[int, str, list]:
        calls = []
        out = io.StringIO()
        with redirect_stdout(out):
            code = prune.main(argv, gather=lambda: facts, run=calls.append)
        return code, out.getvalue(), calls

    FACTS = prune.Facts(
        tags=("v0.2.1", "v0.2.1-beta.1", "v0.2.2-beta.1"),
        releases={
            "v0.2.1": {"tag_name": "v0.2.1", "prerelease": False},
            "v0.2.1-beta.1": {"tag_name": "v0.2.1-beta.1", "prerelease": True},
        },
        stables=("0.2.1",),
        threads={},
    )

    def test_is_a_dry_run_by_default(self):
        code, out, calls = self.run_main(["prune.py"], self.FACTS)
        self.assertEqual((code, calls), (0, []))
        self.assertIn("would delete v0.2.1-beta.1", out)
        self.assertIn("keep v0.2.2-beta.1", out)
        self.assertNotIn("v0.2.1:", out)

    def test_deletes_with_the_flag(self):
        code, _, calls = self.run_main(["prune.py", "--delete"], self.FACTS)
        self.assertEqual(code, 0)
        self.assertEqual(
            calls, [["gh", "release", "delete", "v0.2.1-beta.1", "-R", release.SLUG, "--cleanup-tag", "--yes"]]
        )

    def test_a_malformed_answer_is_an_error_not_a_traceback(self):
        def broken():
            raise KeyError("commit")

        err = io.StringIO()
        with redirect_stdout(io.StringIO()), unittest.mock.patch("sys.stderr", err):
            code = prune.main(["prune.py", "--delete"], gather=broken, run=lambda cmd: None)
        self.assertEqual(code, 1)
        self.assertIn("error:", err.getvalue())

    def test_says_when_there_is_nothing(self):
        facts = prune.Facts(tags=("v0.2.1",), releases={}, stables=("0.2.1",), threads={})
        self.assertIn("No alpha or beta", self.run_main(["prune.py"], facts)[1])


if __name__ == "__main__":
    unittest.main()
