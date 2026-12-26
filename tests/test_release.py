"""What scripts/release.py accepts as a release tag, and the notes it publishes."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build  # noqa: E402
import release  # noqa: E402

CHANGELOG = """# Changelog

## 0.3.0 - 2026-12-20

### Fixed

- **Something users notice.**

## 0.2.1 - 2026-12-11

### Fixed

- **Older fix.**
"""

BRANCH = release.Facts(on_main=False, releases=("0.1.0", "0.2.0", "0.2.1"), has_latest=True)
MAIN = release.Facts(on_main=True, releases=("0.1.0", "0.2.0", "0.2.1"), has_latest=True)


def plan(tag: str, facts: release.Facts = BRANCH, project: str = "0.2.1") -> release.Release:
    return release.plan(tag, project, CHANGELOG, facts)


def with_(facts: release.Facts, **changes) -> release.Facts:
    return release.Facts(**{**facts.__dict__, **changes})


class StableTag(unittest.TestCase):
    def test_matches_the_project_version_takes_its_changelog_section_and_becomes_latest(self):
        out = plan("v0.3.0", MAIN, project="0.3.0")
        self.assertEqual(out.version, "0.3.0")
        self.assertFalse(out.prerelease)
        self.assertIn("**Something users notice.**", out.notes)
        self.assertNotIn("Older fix", out.notes)

    def test_must_match_the_project_version(self):
        with self.assertRaisesRegex(release.ReleaseError, "pyproject"):
            plan("v0.3.0", MAIN, project="0.2.1")

    def test_needs_a_changelog_section(self):
        with self.assertRaisesRegex(release.ReleaseError, "CHANGELOG"):
            plan("v0.2.2", MAIN, project="0.2.2")

    def test_must_be_on_main(self):
        with self.assertRaisesRegex(release.ReleaseError, "main"):
            plan("v0.3.0", BRANCH, project="0.3.0")

    def test_must_come_after_the_latest_release(self):
        with self.assertRaisesRegex(release.ReleaseError, "after"):
            plan("v0.2.0", MAIN, project="0.2.0")


class AlphaTag(unittest.TestCase):
    def test_is_a_prerelease_for_the_issue_that_leaves_the_stable_release_latest(self):
        out = plan("v0.2.2-alpha.60.1")
        self.assertEqual(out.version, "0.2.2-alpha.60.1")
        self.assertTrue(out.prerelease)
        self.assertEqual(out.issue, "60")
        self.assertIn("#60", out.notes)
        self.assertIn("named exactly `spoolman_for_orcaslicer.py`", out.notes)
        self.assertIn("releases/latest/download/spoolman_for_orcaslicer.py", out.notes)
        self.assertNotIn("Something users notice", out.notes)

    def test_is_for_the_next_patch_or_minor_only(self):
        self.assertEqual(plan("v0.3.0-alpha.60.1").version, "0.3.0-alpha.60.1")
        for tag in (
            "v0.2.1-alpha.60.1",
            "v0.2.3-alpha.60.1",
            "v0.4.0-alpha.60.1",
            "v0.30.0-alpha.60.1",
            "v1.0.0-alpha.60.1",
        ):
            with self.subTest(tag), self.assertRaisesRegex(release.ReleaseError, "next patch or minor"):
                plan(tag)

    def test_needs_the_latest_release_in_its_history(self):
        with self.assertRaisesRegex(release.ReleaseError, "latest release"):
            plan("v0.2.2-alpha.60.1", with_(BRANCH, has_latest=False))

    def test_is_never_built_from_main(self):
        with self.assertRaisesRegex(release.ReleaseError, "unmerged branch"):
            plan("v0.2.2-alpha.60.1", with_(BRANCH, on_main=True))

    def test_counts_the_issue_builds_on_without_gaps_or_repeats(self):
        facts = with_(BRANCH, builds=(1, 2))
        self.assertEqual(plan("v0.3.0-alpha.60.3", facts).version, "0.3.0-alpha.60.3")
        for tag in ("v0.3.0-alpha.60.1", "v0.3.0-alpha.60.2", "v0.3.0-alpha.60.4"):
            with self.subTest(tag), self.assertRaisesRegex(release.ReleaseError, "next alpha for #60 is number 3"):
                plan(tag, facts)
        with self.assertRaisesRegex(release.ReleaseError, "number 1"):
            plan("v0.2.2-alpha.60.2")

    def test_never_reuses_a_number_named_in_the_issue_after_its_tag_was_deleted(self):
        # .1 and .2 were cut, announced on #60 and pruned: the tags are gone, the thread remembers.
        facts = with_(BRANCH, named=(1, 2))
        self.assertEqual(plan("v0.2.2-alpha.60.3", facts).version, "0.2.2-alpha.60.3")
        for tag in ("v0.2.2-alpha.60.1", "v0.2.2-alpha.60.2", "v0.2.2-alpha.60.4"):
            with self.subTest(tag), self.assertRaisesRegex(release.ReleaseError, "next alpha for #60 is number 3"):
                plan(tag, facts)
        self.assertEqual(
            plan("v0.2.2-alpha.60.4", with_(BRANCH, builds=(3,), named=(1, 2))).version, "0.2.2-alpha.60.4"
        )

    def test_refuses_release_tooling_that_differs_from_main(self):
        with self.assertRaisesRegex(release.ReleaseError, "tooling differs from main"):
            plan("v0.2.2-alpha.60.1", with_(BRANCH, tooling=(".github/workflows/release.yml",)))

    def test_needs_an_issue_and_a_build_number(self):
        for tag in ("v0.2.2-alpha.60", "v0.2.2-alpha", "v0.2.2-alpha.1.2.3", "v0.2.2-alpha.x.1"):
            with self.subTest(tag), self.assertRaises(release.ReleaseError):
                plan(tag)

    def test_numbers_have_no_leading_zeros_and_start_at_one(self):
        for tag in (
            "v0.2.2-alpha.060.1",
            "v0.2.2-alpha.60.01",
            "v0.2.2-alpha.0.1",
            "v0.2.2-alpha.60.0",
            "v00.2.2-alpha.60.1",
        ):
            with self.subTest(tag), self.assertRaises(release.ReleaseError):
                plan(tag)


class BetaTag(unittest.TestCase):
    """main is only ever released as stable: no beta previews."""

    def test_is_refused_on_main_and_on_a_branch(self):
        for tag in ("v0.2.2-beta.1", "v0.3.0-beta.1", "v0.2.2-beta.2"):
            for facts in (MAIN, BRANCH):
                with (
                    self.subTest(tag, on_main=facts.on_main),
                    self.assertRaisesRegex(release.ReleaseError, "not vX.Y.Z"),
                ):
                    plan(tag, facts)

    def test_is_no_release_tag(self):
        self.assertIsNone(release.TAG.fullmatch("v0.2.2-beta.1"))


class OtherTags(unittest.TestCase):
    def test_are_refused(self):
        for tag in (
            "0.2.2",
            "v0.2",
            "v0.2.2-rc.1",
            "v0.2.2-alpha.60.1+build",
            "v0.2.2 ",
            "vv0.2.2",
            "v0.2.2-ALPHA.60.1",
        ):
            with self.subTest(tag), self.assertRaises(release.ReleaseError):
                plan(tag, MAIN)


def run(cwd: Path, *args: str) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


class RepoFacts(unittest.TestCase):
    """repo_facts reads the tagged commit's place in a real git history."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        repo = cls.repo = Path(cls.tmp.name)
        env = (
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
        )

        def commit(path: str) -> None:
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(path)
            run(repo, "git", "add", path)
            run(repo, "git", *env, "commit", "-qm", path)

        run(repo, "git", "init", "-q", "-b", "main")
        commit("a.txt")
        run(repo, "git", *env, "tag", "v0.2.0")
        run(repo, "git", "checkout", "-qb", "old-fix")
        commit("src/old.py")  # branched before v0.2.1
        run(repo, "git", "checkout", "-q", "main")
        commit("b.txt")
        run(repo, "git", *env, "tag", "v0.2.1")
        run(repo, "git", "checkout", "-qb", "fix")
        commit("src/fix.py")
        run(repo, "git", *env, "tag", "v0.2.2-alpha.60.1")
        run(repo, "git", *env, "tag", "v0.2.2-alpha.61.1")
        run(repo, "git", "checkout", "-qb", "tooling")
        commit("scripts/release.py")
        run(repo, "git", "checkout", "-q", "main")
        commit("scripts/verify")  # main's tooling moves on after "fix" branched
        run(repo, "git", *env, "tag", "v0.2.2-beta.1")  # a leftover from when main had betas
        run(repo, "git", "checkout", "-qb", "fix-rebased")
        commit("src/fix2.py")
        run(repo, "git", "update-ref", "refs/remotes/origin/main", "main")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def facts(self, ref: str, tag: str, thread: str = "") -> release.Facts:
        run(self.repo, "git", "checkout", "-q", ref)
        return release.repo_facts(tag, self.repo, thread=lambda issue: thread)

    def test_a_fix_branch_up_to_date_with_main(self):
        facts = self.facts("fix-rebased", "v0.2.2-alpha.60.2")
        self.assertFalse(facts.on_main)
        self.assertTrue(facts.has_latest)
        self.assertEqual(sorted(facts.releases), ["0.2.0", "0.2.1"])
        self.assertEqual(facts.builds, (1,))
        self.assertEqual(facts.tooling, ())

    def test_an_alpha_reads_the_numbers_its_issue_thread_names(self):
        asked = []

        def thread(issue: str) -> str:
            asked.append(issue)
            return "Install `0.2.2-alpha.60.3` ([download](.../v0.2.2-alpha.60.3/x.py)); alpha.160.9 and alpha.6.7 are others"

        run(self.repo, "git", "checkout", "-q", "fix-rebased")
        facts = release.repo_facts("v0.2.2-alpha.60.4", self.repo, thread=thread)
        self.assertEqual(asked, ["60"])
        self.assertEqual(facts.named, (3,))
        # A deleted tag re-pushed from a stale clone: its own number counts once the thread names it.
        self.assertEqual(release.repo_facts("v0.2.2-alpha.60.3", self.repo, thread=thread).named, (3,))
        self.assertEqual(self.facts("main", "v0.2.2", "alpha.60.3").named, ())

    def test_the_thread_text_is_the_marked_comments_of_people_with_write_access(self):
        # Anyone else could make the numbers skip ahead by naming alpha.60.999.
        answers = {
            "issues/60": [{"body": "alpha.60.7 broke", "author_association": "OWNER"}],
            "issues/60/comments": [
                {"body": "<!-- triage-agent -->\nInstall 0.2.2-alpha.60.2", "author_association": "OWNER"},
                {"body": "<!-- triage-agent -->\nalpha.60.999", "author_association": "NONE"},
                {"body": "alpha.60.998", "author_association": "OWNER"},
            ],
        }
        with mock.patch.object(release, "gh_api", side_effect=lambda path: answers[path]):
            self.assertEqual(release.named_alphas(release.thread_text("60"), "60"), (2,))

    def test_fails_closed_when_the_issue_thread_cannot_be_read(self):
        def thread(issue: str) -> str:
            raise release.ReleaseError("gh api failed")

        run(self.repo, "git", "checkout", "-q", "fix-rebased")
        with self.assertRaisesRegex(release.ReleaseError, "gh api failed"):
            release.repo_facts("v0.2.2-alpha.60.2", self.repo, thread=thread)

    def test_a_branch_behind_mains_tooling(self):
        self.assertEqual(self.facts("fix", "v0.2.2-alpha.60.2").tooling, ("scripts/verify",))

    def test_a_branch_that_changes_tooling(self):
        self.assertEqual(
            sorted(self.facts("tooling", "v0.2.2-alpha.60.2").tooling), ["scripts/release.py", "scripts/verify"]
        )

    def test_the_tag_itself_is_not_counted(self):
        self.assertEqual(self.facts("fix", "v0.2.2-alpha.60.1").builds, ())
        self.assertNotIn("0.2.1", self.facts("main", "v0.2.1").releases)

    def test_a_branch_from_before_the_latest_release(self):
        self.assertFalse(self.facts("old-fix", "v0.2.2-alpha.62.1").has_latest)

    def test_main(self):
        facts = self.facts("main", "v0.2.2")
        self.assertTrue(facts.on_main)
        self.assertTrue(facts.has_latest)
        self.assertEqual(facts.builds, ())  # a leftover beta tag is no build of a stable release
        self.assertEqual(facts.tooling, ())

    def test_fails_closed_without_origin_main(self):
        run(self.repo, "git", "update-ref", "-d", "refs/remotes/origin/main")
        try:
            with self.assertRaisesRegex(release.ReleaseError, "origin/main"):
                self.facts("tooling", "v0.2.2-alpha.60.2")
        finally:
            run(self.repo, "git", "update-ref", "refs/remotes/origin/main", "main")


@unittest.skipIf(os.name == "nt", "scripts/release-check is a shell script")
class ReleaseCheckBehindMain(unittest.TestCase):
    """scripts/release-check on a fix branch while main moves on: the real script and release.py, in a real clone.

    Only gh (the issue is open, its thread names no alpha) and scripts/verify are stand-ins."""

    GH = '#!/bin/sh\ncase "$*" in *"--jq .state") echo open ;; *) echo "{}" ;; esac\n'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.main, self.clone, tools = (Path(tmp.name) / d for d in ("main", "clone", "tools"))
        self.write(tools / "gh", self.GH)
        identity = {
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        env = mock.patch.dict(os.environ, {**identity, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"})
        env.start()
        self.addCleanup(env.stop)

        self.write(self.main / "scripts" / "verify", "#!/bin/sh\n")
        for name in ("release-check", "release.py"):
            shutil.copy(ROOT / "scripts" / name, self.main / "scripts" / name)
        self.write(self.main / "pyproject.toml", 'version = "0.2.1"\n')
        self.write(self.main / "CHANGELOG.md", CHANGELOG)
        self.write(self.main / "src" / "plugin.py", "plugin = 1\n")
        run(self.main, "git", "init", "-q", "-b", "main")
        self.commit(self.main)
        run(self.main, "git", "tag", "v0.2.1")
        run(self.main.parent, "git", "clone", "-q", str(self.main), str(self.clone))
        run(self.clone, "git", "checkout", "-qb", "fix")
        self.write(self.clone / "src" / "fix.py", "fix = 1\n")
        self.commit(self.clone)

    def write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def commit(self, repo: Path) -> None:
        run(repo, "git", "add", "-A")
        run(repo, "git", "commit", "-qm", "change")

    def main_adds(self, *paths: str) -> None:
        for path in paths:
            self.write(self.main / path, "new\n")
        self.commit(self.main)

    def check(self) -> subprocess.CompletedProcess:
        script = str(self.clone / "scripts" / "release-check")
        return subprocess.run([script, "v0.2.2-alpha.60.1"], capture_output=True, text=True, check=False)

    def assert_passes(self) -> None:
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("OK: tag", done.stdout)

    def assert_refused(self, reason: str) -> None:
        done = self.check()
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("OK: tag", done.stdout)
        self.assertIn(reason, done.stderr)

    def test_an_up_to_date_branch_passes(self):
        self.assert_passes()

    def test_a_branch_behind_by_the_vendored_playbook_only_passes(self):
        self.main_adds(".agent/oss/VERSION.json", ".agent/oss/topics/alphas.md")
        self.assert_passes()

    def test_a_branch_behind_by_another_file_is_refused(self):
        self.main_adds("src/other.py")
        self.assert_refused("src/other.py")

    def test_a_branch_behind_by_the_playbook_and_another_file_is_refused(self):
        self.main_adds(".agent/oss/VERSION.json", ".agent/oss.json")
        self.assert_refused(".agent/oss.json")

    def test_a_file_main_moved_into_the_playbook_is_refused(self):
        self.main_adds(".agent/oss/README.md")
        run(self.main, "git", "mv", "src/plugin.py", ".agent/oss/plugin.py")
        self.commit(self.main)
        self.assert_refused("src/plugin.py")

    def test_is_refused_when_git_cannot_compare_the_branch_with_main(self):
        run(self.main, "git", "checkout", "-q", "--orphan", "rewritten")
        self.main_adds(".agent/oss/VERSION.json")
        run(self.main, "git", "branch", "-qM", "rewritten", "main")
        self.assert_refused("no merge base")


class Workflow(unittest.TestCase):
    """.github/workflows/release.yml, read as text: no YAML parser in the standard library."""

    text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

    def test_a_deleted_tag_starts_no_build_or_publish(self):
        # scripts/prune.py deletes alpha and leftover beta tags; a push event for that must not run red.
        for job in ("build", "publish"):
            block = self.text.split(f"\n  {job}:\n", 1)[1].split("\n  publish:\n", 1)[0]
            with self.subTest(job):
                self.assertIn("if: github.event.deleted != true", block.split("steps:", 1)[0])

    def test_both_jobs_read_a_tag_as_stable_or_alpha_only(self):
        # Each job decides from the tag name alone what is a pre-release: a beta tag must stop both.
        for job in ("build", "publish"):
            block = self.text.split(f"\n  {job}:\n", 1)[1].split("\n  publish:\n", 1)[0]
            with self.subTest(job):
                self.assertIn("alpha", block)
                self.assertNotIn("beta", block)

    def test_the_build_job_can_read_the_alphas_thread_and_nothing_more(self):
        block = self.text.split("\n  build:\n", 1)[1].split("steps:", 1)[0]
        for scope in ("contents: read", "issues: read", "pull-requests: read"):
            self.assertIn(scope, block)
        self.assertNotIn("write", block)


class BuiltVersion(unittest.TestCase):
    """The build writes the release's version into the header; pyproject.toml keeps the stable one."""

    def test_build_takes_the_version_from_the_environment(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {"SPOOLMAN_PLUGIN_VERSION": "0.2.2-alpha.60.1"}),
        ):
            text = build.build(Path(tmp) / "plugin.py").read_text(encoding="utf-8")
        self.assertIn('# version = "0.2.2-alpha.60.1"\n', text)

    def test_build_refuses_a_version_that_is_not_a_release(self):
        for version in ('1" evil', "0.2.2-alpha.60", "0.2.2-beta.1", "0.2.2-beta.1.2", "01.2.3", "0.2.2-alpha.0.1"):
            with (
                self.subTest(version),
                tempfile.TemporaryDirectory() as tmp,
                mock.patch.dict(os.environ, {"SPOOLMAN_PLUGIN_VERSION": version}),
                self.assertRaises(build.BuildError),
            ):
                build.build(Path(tmp) / "plugin.py")

    def test_cli_fails_with_a_message(self):
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "release.py"), "v0.2.2-rc.1", os.devnull],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("::error::", done.stdout)


if __name__ == "__main__":
    unittest.main()
