"""Tests of haskell-release on a made-up package, with stand-ins for stack and curl: what a second run does after
a release that stopped half way, and the hooks of release.d.

Run them from the root of the repository: python3 -m unittest discover -s tests
"""

import os
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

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
    echo "upload as ${HACKAGE_USERNAME:-the token ${HACKAGE_KEY:-}}" >> "$FAKE_LOG"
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
  *" POST "*) cat > /dev/null; echo "post package" >> "$FAKE_LOG"; printf '%s' "${FAKE_POST_STATUS:-200}" ;;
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
        # git without the settings of the machine: commits and tags are signed with a key of the test
        patch = mock.patch.dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
        patch.start()
        self.addCleanup(patch.stop)
        key = os.path.join(root, "signing-key")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
        signers = os.path.join(root, "allowed-signers")
        with open(key + ".pub") as public, open(signers, "w") as f:
            f.write("tester@example.org " + public.read())
        git(root, "init", "-q", "--bare", "-b", "master", self.origin)
        git(root, "init", "-q", "-b", "master", self.repo)
        git(self.repo, "config", "user.name", "Tester")
        git(self.repo, "config", "user.email", "tester@example.org")
        git(self.repo, "config", "gpg.format", "ssh")
        git(self.repo, "config", "gpg.ssh.allowedSignersFile", signers)
        git(self.repo, "config", "user.signingkey", key)
        git(self.repo, "config", "commit.gpgsign", "true")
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
            XDG_STATE_HOME=os.path.join(root, "state"),
            XDG_CONFIG_HOME=os.path.join(root, "config"),
            HACKAGE_USERNAME="someone",
            HACKAGE_PASSWORD="secret",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, message):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", message)
        git(self.repo, "push", "-q", "origin", "master")

    def release(self, *args, **env):
        return subprocess.run(
            ["bash", SCRIPT, *args], cwd=self.repo, env=dict(self.env, **env), capture_output=True, text=True
        )

    def hook(self, stage, name, body, executable=True):
        """A hook of release.d/STAGE that notes its name in the log, then runs BODY."""
        folder = os.path.join(self.repo, "release.d", stage)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write('#!/usr/bin/env bash\nset -eu\necho "%s/%s" >> "$FAKE_LOG"\n%s\n' % (stage, name, body))
        if executable:
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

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
        self.assertIn("-----BEGIN SSH SIGNATURE-----", git(self.origin, "cat-file", "tag", "v1.2.3"))
        self.assertEqual(self.logged(), ["upload as someone", "documentation"])

    def test_an_unsigned_commit_stops_the_release_before_the_build(self):
        git(self.repo, "commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "unsigned")
        git(self.repo, "push", "-q", "origin", "master")
        done = self.release()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("has no signature that checks here", done.stderr)
        self.assertEqual(git(self.repo, "tag", "-l"), "")
        self.assertEqual(self.logged(), [])

    def test_a_branch_other_than_master_stops_the_release(self):
        git(self.repo, "checkout", "-q", "-b", "old-line")
        git(self.repo, "push", "-q", "origin", "old-line")
        done = self.release()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("not on master (on old-line)", done.stderr)
        self.assertEqual(self.logged(), [])

    def test_a_named_branch_is_released_in_the_place_of_master(self):
        git(self.repo, "checkout", "-q", "-b", "old-line")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "a fix of the old line")
        git(self.repo, "push", "-q", "origin", "old-line")
        done = self.release("--branch=old-line")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.tag_on_origin(), git(self.repo, "rev-parse", "old-line"))
        self.assertNotEqual(self.tag_on_origin(), git(self.repo, "rev-parse", "master"))
        self.assertEqual(self.logged(), ["upload as someone", "documentation"])

    def test_a_named_branch_ahead_of_origin_stops_the_release(self):
        git(self.repo, "checkout", "-q", "-b", "old-line")
        git(self.repo, "push", "-q", "origin", "old-line")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "not pushed")
        done = self.release("--branch=old-line")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("old-line is", done.stderr)
        self.assertIn("pull or push first", done.stderr)
        self.assertEqual(self.logged(), [])

    def test_a_named_branch_that_origin_lacks_stops_the_release(self):
        git(self.repo, "checkout", "-q", "-b", "old-line")
        done = self.release("--branch=old-line")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("origin has no branch old-line", done.stderr)
        self.assertEqual(self.logged(), [])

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
        git(self.repo, "tag", "-s", "v1.2.3", "-m", "demo 1.2.3")
        done = self.release()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.tag_on_origin(), git(self.repo, "rev-parse", "master"))

    def test_an_unsigned_tag_on_this_commit_stops_the_release(self):
        git(self.repo, "tag", "v1.2.3")
        done = self.release()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("tag v1.2.3 is not signed", done.stderr)
        self.assertEqual(self.logged(), [])

    def test_an_unsigned_tag_on_origin_alone_stops_the_release(self):
        git(self.repo, "tag", "-a", "v1.2.3", "-m", "demo 1.2.3")
        git(self.repo, "push", "-q", "origin", "v1.2.3")
        git(self.repo, "tag", "-d", "v1.2.3")
        done = self.release()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("tag v1.2.3 on origin is not signed", done.stderr)
        self.assertEqual(self.logged(), [])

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

    def test_hooks_run_in_order_around_the_tag_and_the_upload(self):
        # the first notes whether the tag exists yet; the names say the order, not the order they were written in
        self.hook("before-tag", "20-build", "")
        self.hook("before-tag", "10-tests", 'git rev-parse -q --verify refs/tags/v1.2.3 >> "$FAKE_LOG" || true')
        self.hook("after-upload", "10-publish", 'git rev-parse -q --verify refs/tags/v1.2.3 > /dev/null')
        self.commit("hooks")
        done = self.release()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.logged(),
            ["before-tag/10-tests", "before-tag/20-build", "upload as someone", "documentation",
             "after-upload/10-publish"],
        )

    def account(self, text, mode=0o600):
        path = os.path.join(self.tmp.name, "hackage.toml")
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)
        return "--account=" + path

    def test_an_account_file_with_a_token_uploads_with_the_token_alone(self):
        option = self.account('["hackage.haskell.org"]\nusername = "me"\ntoken = "abc"\npassword = "pw"\n')
        done = self.release(option)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("upload as the token abc", self.logged())

    def test_the_account_file_of_the_configuration_folder_is_read_through_a_link(self):
        kept = self.account('["hackage.haskell.org"]\ntoken = "linked"\n')[len("--account=") :]
        folder = os.path.join(self.env["XDG_CONFIG_HOME"], "haskell-release")
        os.makedirs(folder)
        os.symlink(kept, os.path.join(folder, "hackage.toml"))
        done = self.release()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("upload as the token linked", self.logged())

    def test_an_account_file_without_a_token_uploads_with_its_username_and_password(self):
        option = self.account('["hackage.haskell.org"]\nusername = "me"\npassword = "pw"\n')
        done = self.release(option)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("upload as me", self.logged())

    def test_an_account_file_open_to_others_stops_the_release_before_anything(self):
        option = self.account('["hackage.haskell.org"]\ntoken = "abc"\n', 0o644)
        done = self.release(option)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("open to others", done.stderr)
        self.assertEqual(self.logged(), [])

    def test_a_hook_gets_the_release_and_not_the_account(self):
        self.hook(
            "before-tag",
            "10-say",
            'echo "$RELEASE_NAME $RELEASE_VERSION $RELEASE_TAG ${HACKAGE_PASSWORD:-none}" >> "$FAKE_LOG"\n'
            '[ "$RELEASE_COMMIT" = "$(git rev-parse HEAD)" ]\n[ -f "$RELEASE_SDIST" ]\n[ -d "$RELEASE_WORK" ]\n'
            "! read -r line",
        )
        self.commit("hooks")
        done = self.release()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.logged()[:2], ["before-tag/10-say", "demo 1.2.3 v1.2.3 none"])

    def test_a_failed_hook_before_the_tag_publishes_nothing_and_the_next_run_goes_on_from_it(self):
        self.hook("before-tag", "10-tests", "")
        self.hook("before-tag", "20-build", '[ "${FAKE_BUILD:-ok}" = ok ]')
        self.hook("after-upload", "10-publish", "")
        self.commit("hooks")
        failed = self.release(FAKE_BUILD="broken")
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("hook release.d/before-tag/20-build failed", failed.stderr)
        self.assertEqual(git(self.repo, "tag", "-l"), "")
        self.assertEqual(self.logged(), ["before-tag/10-tests", "before-tag/20-build"])
        again = self.release()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("hook before-tag/10-tests ended well for this commit already: skipped", again.stdout)
        self.assertEqual(
            self.logged()[2:],
            ["before-tag/20-build", "upload as someone", "documentation", "after-upload/10-publish"],
        )

    def test_a_failed_hook_after_the_upload_is_the_only_one_run_again(self):
        self.hook("before-tag", "10-tests", "")
        self.hook("after-upload", "10-cache", "")
        self.hook("after-upload", "20-packages", '[ "${FAKE_PUBLISH:-ok}" = ok ]')
        self.commit("hooks")
        failed = self.release(FAKE_PUBLISH="broken")
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(self.tag_on_origin(), git(self.repo, "rev-parse", "master"))
        again = self.release(FAKE_HAS_PACKAGE="200")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(
            self.logged(),
            ["before-tag/10-tests", "upload as someone", "documentation", "after-upload/10-cache",
             "after-upload/20-packages", "documentation", "after-upload/20-packages"],
        )

    def test_again_runs_every_hook_once_more(self):
        self.hook("before-tag", "10-tests", "")
        self.commit("hooks")
        self.assertEqual(self.release("--dry-run").returncode, 0)
        self.assertEqual(self.release("--dry-run").returncode, 0)
        self.assertEqual(self.logged(), ["before-tag/10-tests"])
        self.assertEqual(self.release("--dry-run", "--again").returncode, 0)
        self.assertEqual(self.logged(), ["before-tag/10-tests", "before-tag/10-tests"])

    def test_a_dry_run_runs_the_hooks_before_the_tag_alone_and_the_release_does_not_repeat_them(self):
        self.hook("before-tag", "10-tests", "")
        self.hook("after-upload", "10-publish", "")
        self.commit("hooks")
        dry = self.release("--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(self.logged(), ["before-tag/10-tests"])
        self.assertEqual(git(self.repo, "tag", "-l"), "")
        done = self.release()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.logged(), ["before-tag/10-tests", "upload as someone", "documentation", "after-upload/10-publish"]
        )

    def test_a_new_commit_runs_the_hooks_again(self):
        self.hook("before-tag", "10-tests", "")
        self.commit("hooks")
        self.assertEqual(self.release("--dry-run").returncode, 0)
        self.commit("a fix")
        self.assertEqual(self.release("--dry-run").returncode, 0)
        self.assertEqual(self.logged(), ["before-tag/10-tests", "before-tag/10-tests"])

    def test_a_file_that_cannot_run_stops_the_release_before_the_build(self):
        self.hook("before-tag", "10-tests", "")
        self.hook("after-upload", "notes.txt", "", executable=False)
        self.commit("hooks")
        done = self.release()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("release.d/after-upload/notes.txt is not an executable file", done.stderr)
        self.assertEqual(self.logged(), [])

    def test_a_hook_that_leaves_a_file_in_the_tree_stops_the_release_before_the_tag(self):
        self.hook("before-tag", "10-tests", "touch left-behind")
        self.commit("hooks")
        done = self.release()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("a hook left changes or untracked files", done.stderr)
        self.assertEqual(git(self.repo, "tag", "-l"), "")
        self.assertEqual(self.logged(), ["before-tag/10-tests"])

    def _make_prebuilt(self, with_internal=False):
        pre = os.path.join(self.tmp.name, "prebuilt")
        os.makedirs(pre, exist_ok=True)
        sdist = os.path.join(pre, "demo-1.2.3.tar.gz")
        subprocess.run(["tar", "-czf", sdist, "-T", "/dev/null"], check=True)
        docs_dir = os.path.join(pre, "demo-1.2.3-docs")
        os.makedirs(docs_dir, exist_ok=True)
        with open(os.path.join(docs_dir, "index.html"), "w") as f:
            f.write("page\n")
        if with_internal:
            internal = os.path.join(docs_dir, "internal")
            os.makedirs(internal, exist_ok=True)
            with open(os.path.join(internal, "demo:internal.txt"), "w") as f:
                f.write("drop me\n")
        docs = os.path.join(pre, "demo-1.2.3-docs.tar.gz")
        subprocess.run(["tar", "-czf", docs, "-C", pre, "demo-1.2.3-docs"], check=True)
        return sdist, docs

    def test_prebuilt_sdist_and_docs_skip_stack_and_upload_with_curl(self):
        sdist, docs = self._make_prebuilt(with_internal=True)
        # Replace fake stack with one that fails if ever invoked
        with open(os.path.join(self.tmp.name, "bin", "stack"), "w") as f:
            f.write("#!/usr/bin/env bash\necho 'stack should not run' >&2\nexit 99\n")
        self.hook("before-tag", "10-check", 'echo "sdist=$RELEASE_SDIST" >> "$FAKE_LOG"')
        self.commit("prebuilt")
        done = self.release(f"--sdist={sdist}", f"--docs={docs}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("leaving out the documentation of internal", done.stdout)
        self.assertEqual(self.tag_on_origin(), git(self.repo, "rev-parse", "master"))
        self.assertEqual(
            self.logged(),
            ["before-tag/10-check", f"sdist={os.path.realpath(sdist)}", "post package", "documentation"],
        )

    def test_prebuilt_requires_both_sdist_and_docs(self):
        sdist, docs = self._make_prebuilt()
        r1 = self.release(f"--sdist={sdist}")
        self.assertNotEqual(r1.returncode, 0)
        self.assertIn("--sdist and --docs must be given together", r1.stderr)
        r2 = self.release(f"--docs={docs}")
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("--sdist and --docs must be given together", r2.stderr)

    def test_prebuilt_dry_run_skips_stack_and_publishes_nothing(self):
        sdist, docs = self._make_prebuilt()
        with open(os.path.join(self.tmp.name, "bin", "stack"), "w") as f:
            f.write("#!/usr/bin/env bash\necho 'stack should not run' >&2\nexit 99\n")
        done = self.release("--dry-run", f"--sdist={sdist}", f"--docs={docs}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("dry run done", done.stdout)
        self.assertEqual(git(self.repo, "tag", "-l"), "")
        self.assertEqual(self.logged(), [])


if __name__ == "__main__":
    unittest.main()
