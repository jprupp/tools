"""Tests of haskell-release on a made-up package, with stand-ins for stack and curl: what a second run does after
a release that stopped half way.

Run them from the root of the repository: python3 -m unittest discover -s tests
"""

import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "haskell-release")

# A stand-in for stack: it writes the two archives that the script looks for, and notes each upload in $FAKE_LOG.
STACK = """\
#!/usr/bin/env bash
set -eu
case "$1" in
  path) echo "$FAKE_DIST" ;;
  sdist) tar -czf "$FAKE_DIST/demo-1.2.3.tar.gz" -T /dev/null ;;
  haddock)
    mkdir -p "$FAKE_DIST/demo-1.2.3-docs"
    echo page > "$FAKE_DIST/demo-1.2.3-docs/index.html"
    tar -czf "$FAKE_DIST/demo-1.2.3-docs.tar.gz" -C "$FAKE_DIST" demo-1.2.3-docs
    ;;
  upload)
    echo "upload as $HACKAGE_USERNAME" >> "$FAKE_LOG"
    [ "${FAKE_UPLOAD:-ok}" = ok ] || { echo "stack: Hackage refused the account" >&2; exit 1; }
    ;;
esac
"""

# A stand-in for curl: the upload of the documentation (a PUT) answers 200, and the question whether Hackage has
# the version answers $FAKE_HAS_PACKAGE.
CURL = """\
#!/usr/bin/env bash
set -eu
case " $* " in
  *" PUT "*) cat > /dev/null; echo "documentation" >> "$FAKE_LOG"; printf 200 ;;
  *) printf '%s' "${FAKE_HAS_PACKAGE:-404}" ;;
esac
"""


def git(cwd, *args):
    return subprocess.run(("git",) + args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Release(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.origin = os.path.join(root, "origin.git")
        self.repo = os.path.join(root, "repo")
        self.dist = os.path.join(root, "dist")
        self.log = os.path.join(root, "log")
        fakes = os.path.join(root, "bin")
        os.makedirs(self.dist)
        os.makedirs(fakes)
        for name, text in (("stack", STACK), ("curl", CURL)):
            path = os.path.join(fakes, name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        git(root, "init", "-q", "--bare", "-b", "master", self.origin)
        git(root, "init", "-q", "-b", "master", self.repo)
        git(self.repo, "config", "user.name", "Tester")
        git(self.repo, "config", "user.email", "tester@example.org")
        git(self.repo, "remote", "add", "origin", self.origin)
        with open(os.path.join(self.repo, "package.yaml"), "w") as f:
            f.write("name: demo\nversion: 1.2.3\n")
        with open(os.path.join(self.repo, "CHANGELOG.md"), "w") as f:
            f.write("# Changelog\n\n## [1.2.3]\n\n- Something.\n")
        self.commit("the package")
        self.env = dict(
            os.environ,
            PATH=fakes + os.pathsep + os.environ["PATH"],
            FAKE_DIST=self.dist,
            FAKE_LOG=self.log,
            HACKAGE_USERNAME="someone",
            HACKAGE_PASSWORD="secret",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, message):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", message)
        git(self.repo, "push", "-q", "origin", "master")

    def release(self, **env):
        return subprocess.run(
            ["bash", SCRIPT], cwd=self.repo, env=dict(self.env, **env), capture_output=True, text=True
        )

    def logged(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().split("\n")[:-1]

    def tag_on_origin(self):
        return git(self.origin, "rev-parse", "-q", "--verify", "refs/tags/v1.2.3^{commit}")

    def test_a_first_run_tags_and_uploads(self):
        done = self.release()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.tag_on_origin(), git(self.repo, "rev-parse", "master"))
        self.assertEqual(self.logged(), ["upload as someone", "documentation"])

    def test_a_run_after_a_refused_account_goes_on_from_the_tag(self):
        refused = self.release(FAKE_UPLOAD="refused")
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(self.tag_on_origin(), git(self.repo, "rev-parse", "master"))
        self.assertEqual(self.logged(), ["upload as someone"])
        again = self.release()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("tag v1.2.3 is on this commit already: kept", again.stdout)
        self.assertIn("tag v1.2.3 is on this commit on origin already: kept", again.stdout)
        self.assertEqual(self.logged(), ["upload as someone", "upload as someone", "documentation"])

    def test_a_tag_on_this_commit_that_origin_lacks_is_pushed(self):
        git(self.repo, "tag", "-a", "v1.2.3", "-m", "demo 1.2.3")
        done = self.release()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.tag_on_origin(), git(self.repo, "rev-parse", "master"))

    def test_a_plain_tag_on_this_commit_is_kept(self):
        git(self.repo, "tag", "v1.2.3")
        git(self.repo, "push", "-q", "origin", "v1.2.3")
        done = self.release()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.logged(), ["upload as someone", "documentation"])

    def test_a_tag_on_another_commit_stops_the_release(self):
        git(self.repo, "tag", "-a", "v1.2.3", "-m", "demo 1.2.3")
        git(self.repo, "push", "-q", "origin", "v1.2.3")
        self.commit("more")
        done = self.release()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("tag v1.2.3 exists already, on another commit", done.stderr)
        self.assertEqual(self.logged(), [])

    def test_a_tag_on_another_commit_on_origin_alone_stops_the_release(self):
        git(self.repo, "tag", "-a", "v1.2.3", "-m", "demo 1.2.3")
        git(self.repo, "push", "-q", "origin", "v1.2.3")
        git(self.repo, "tag", "-d", "v1.2.3")
        self.commit("more")
        done = self.release()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("tag v1.2.3 exists on origin already, on another commit", done.stderr)
        self.assertEqual(self.logged(), [])

    def test_a_version_that_hackage_has_gets_its_documentation_only(self):
        self.assertEqual(self.release().returncode, 0)
        os.remove(self.log)
        again = self.release(FAKE_HAS_PACKAGE="200")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("is on Hackage already", again.stdout)
        self.assertEqual(self.logged(), ["documentation"])

    def test_a_dry_run_only_warns_of_a_tag_on_another_commit(self):
        git(self.repo, "tag", "-a", "v1.2.3", "-m", "demo 1.2.3")
        self.commit("more")
        done = subprocess.run(
            ["bash", SCRIPT, "--dry-run"], cwd=self.repo, env=self.env, capture_output=True, text=True
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("warning: tag v1.2.3 exists already, on another commit", done.stderr)
        self.assertEqual(self.logged(), [])


if __name__ == "__main__":
    unittest.main()
