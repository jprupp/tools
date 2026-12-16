"""Tests of drop-git-deps and stack-deps-fingerprint, on a made-up Stack root, stack.yaml and lock file.

Run them from the root of the repository: python3 -m unittest discover -s tests
"""

import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DROP = os.path.join(HERE, "..", "drop-git-deps")
FINGERPRINT = os.path.join(HERE, "..", "stack-deps-fingerprint")

STACK_YAML = """resolver: nightly-2026-11-07
packages:
  - .
extra-deps:
  - hashtables-1.4.2
  # a comment
  - git: https://github.com/jprupp/warpy.git
    commit: %(warpy)s
  - git: https://github.com/jprupp/haskoin-core.git
    commit: %(core)s
    subdirs:
      - one
      - two
nix:
  packages:
  - perl
"""

LOCK = """packages:
- completed:
    hackage: hashtables-1.4.2@sha256:00,1
    pantry-tree:
      sha256: 00
      size: 1
  original:
    hackage: hashtables-1.4.2
- completed:
    commit: %(warpy)s
    git: https://github.com/jprupp/warpy.git
    name: warpy
    pantry-tree:
      sha256: 00
      size: 1
    version: 0.1.0
  original:
    commit: %(warpy)s
    git: https://github.com/jprupp/warpy.git
- completed:
    commit: %(core)s
    git: https://github.com/jprupp/haskoin-core.git
    name: haskoin-core
    pantry-tree:
      sha256: 00
      size: 1
    version: 4.0.0
  original:
    commit: %(core)s
    git: https://github.com/jprupp/haskoin-core.git
"""

A, B, C = "a" * 40, "b" * 40, "c" * 40


class Sandbox:
    """A checkout and a home, with a Stack root that holds a snapshot database with three packages, two from git"""

    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        self.repo = os.path.join(self.tmp.name, "repo")
        self.log = os.path.join(self.tmp.name, "stack-calls")
        os.makedirs(self.home)
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        self.snapshot = os.path.join(self.home, ".stack", "snapshots", "x86_64-linux", "abc", "9.12.4")
        self.db = os.path.join(self.snapshot, "pkgdb")
        os.makedirs(self.db)
        for package in ("hashtables-1.4.2", "warpy-0.1.0", "haskoin-core-4.0.0"):
            self.write(os.path.join(self.db, package + ".conf"), "name: " + package + "\n")
            os.makedirs(os.path.join(self.snapshot, "lib", "x86_64-linux-ghc-9.12.4", package))
        # a stack that records its arguments
        self.write(os.path.join(self.tmp.name, "stack"), '#!/bin/sh\necho "$@" >> "%s"\n' % self.log)
        os.chmod(os.path.join(self.tmp.name, "stack"), 0o755)

    def write(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def pins(self, warpy=A, core=B, lock=True, yaml=True):
        if yaml:
            self.write(os.path.join(self.repo, "stack.yaml"), STACK_YAML % {"warpy": warpy, "core": core})
        if lock:
            self.write(os.path.join(self.repo, "stack.yaml.lock"), LOCK % {"warpy": warpy, "core": core})

    def run(self, *arguments):
        env = dict(os.environ, HOME=self.home)
        return subprocess.run(
            ["bash", DROP, *arguments], cwd=self.repo, env=env, capture_output=True, text=True
        )

    def drop(self, *flags):
        done = self.run(*flags, os.path.join(self.tmp.name, "stack"), "--no-nix")
        self.assertion(done)
        return done

    def assertion(self, done):
        if done.returncode != 0:
            raise AssertionError(done.stdout + done.stderr)

    def confs(self):
        return sorted(f[: -len(".conf")] for f in os.listdir(self.db) if f.endswith(".conf"))

    def record(self):
        path = os.path.join(self.home, ".stack", "jprupp-git-pins")
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return f.read()

    def recached(self):
        if not os.path.exists(self.log):
            return False
        with open(self.log) as log:
            return "recache" in log.read()


class DropGitDeps(unittest.TestCase):
    def setUp(self):
        self.box = Sandbox(self)

    def test_without_the_option_the_git_packages_are_dropped(self):
        self.box.pins()
        self.box.drop()
        self.assertEqual(self.box.confs(), ["hashtables-1.4.2"])
        self.assertTrue(self.box.recached())
        library = os.path.join(self.box.snapshot, "lib", "x86_64-linux-ghc-9.12.4", "warpy-0.1.0")
        self.assertFalse(os.path.exists(library))

    def test_no_record_drops_every_git_package(self):
        self.box.pins()
        self.box.drop("--if-changed")
        self.assertEqual(self.box.confs(), ["hashtables-1.4.2"])

    def test_the_same_pins_drop_nothing(self):
        self.box.pins()
        self.box.assertion(self.box.run("--record"))
        done = self.box.drop("--if-changed")
        self.assertIn("nothing dropped", done.stdout)
        self.assertEqual(len(self.box.confs()), 3)
        self.assertFalse(self.box.recached())

    def test_another_commit_drops_every_git_package_and_keeps_the_old_record_until_recorded(self):
        self.box.pins()
        self.box.assertion(self.box.run("--record"))
        old = self.box.record()
        self.box.pins(warpy=C)
        self.box.drop("--if-changed")
        self.assertEqual(self.box.confs(), ["hashtables-1.4.2"])
        # a build that fails after the drop must not hide the change from the next run
        self.assertEqual(self.box.record(), old)
        self.box.assertion(self.box.run("--record"))
        self.assertNotEqual(self.box.record(), old)
        self.assertIn("warpy " + C, self.box.record())

    def test_a_change_of_stack_yaml_alone_counts(self):
        self.box.pins()
        self.box.assertion(self.box.run("--record"))
        # the lock file is old, stack.yaml has a new commit
        self.box.write(os.path.join(self.box.repo, "stack.yaml"), STACK_YAML % {"warpy": C, "core": B})
        self.box.drop("--if-changed")
        self.assertEqual(self.box.confs(), ["hashtables-1.4.2"])

    def test_a_lock_completed_by_the_build_is_not_recorded(self):
        # a commit moved a pin in stack.yaml and left an old lock file; the build
        # completes the lock file before --record; the record must be the pins
        # as checked out, or the next run of the same commit drops everything
        self.box.pins()
        self.box.write(os.path.join(self.box.repo, "stack.yaml"), STACK_YAML % {"warpy": C, "core": B})
        self.box.drop("--if-changed")
        self.box.pins(warpy=C)  # what Stack's build writes back
        self.box.assertion(self.box.run("--record"))
        self.box.pins()
        self.box.write(os.path.join(self.box.repo, "stack.yaml"), STACK_YAML % {"warpy": C, "core": B})
        done = self.box.drop("--if-changed")
        self.assertIn("nothing dropped", done.stdout)

    def test_the_record_holds_the_names_and_the_commits_sorted(self):
        self.box.pins()
        self.box.assertion(self.box.run("--record"))
        self.assertEqual(
            self.box.record().splitlines(),
            [
                "lock haskoin-core " + B,
                "lock warpy " + A,
                "yaml haskoin-core " + B,
                "yaml warpy " + A,
            ],
        )

    def test_no_lock_file_drops_nothing_and_is_no_error(self):
        self.box.pins(lock=False)
        self.box.drop("--if-changed")
        self.box.drop()
        self.assertEqual(len(self.box.confs()), 3)

    def test_no_git_pin_drops_nothing_and_is_no_error(self):
        self.box.write(os.path.join(self.box.repo, "stack.yaml"), "resolver: lts-24.1\nextra-deps:\n  - a-1\n")
        self.box.write(os.path.join(self.box.repo, "stack.yaml.lock"), "packages: []\n")
        self.box.drop("--if-changed")
        self.box.assertion(self.box.run("--record"))
        self.assertEqual(self.box.record(), "")
        self.box.drop("--if-changed")
        self.assertEqual(len(self.box.confs()), 3)

    def test_nothing_at_all_is_no_error(self):
        self.box.drop("--if-changed")
        self.assertEqual(len(self.box.confs()), 3)

    def test_the_option_without_a_command_is_a_mistake(self):
        self.assertEqual(self.box.run("--if-changed").returncode, 2)
        self.assertEqual(self.box.run().returncode, 2)
        self.assertEqual(self.box.run("--record", "stack").returncode, 2)


def fingerprint(root):
    done = subprocess.run(["bash", FINGERPRINT, root], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


class StackDepsFingerprint(unittest.TestCase):
    def setUp(self):
        self.box = Sandbox(self)
        self.root = os.path.join(self.box.home, ".stack")

    def test_the_same_hash_twice_on_an_unchanged_folder(self):
        self.assertEqual(fingerprint(self.root), fingerprint(self.root))

    def test_an_empty_root_has_a_hash_and_a_missing_root_the_same(self):
        empty = os.path.join(self.box.tmp.name, "empty")
        os.makedirs(empty)
        self.assertRegex(fingerprint(empty), r"^[0-9a-f]{64}$")
        self.assertEqual(fingerprint(empty), fingerprint(os.path.join(empty, "none")))
        self.assertNotEqual(fingerprint(empty), fingerprint(self.root))

    def test_a_package_added_changed_or_removed(self):
        first = fingerprint(self.root)
        new = os.path.join(self.box.db, "extra-1.0.conf")
        self.box.write(new, "name: extra\n")
        added = fingerprint(self.root)
        self.assertNotEqual(first, added)
        self.box.write(new, "name: extra\nversion: 2\n")
        changed = fingerprint(self.root)
        self.assertNotEqual(added, changed)
        os.remove(new)
        self.assertEqual(fingerprint(self.root), first)

    def test_a_package_dropped(self):
        first = fingerprint(self.root)
        os.remove(os.path.join(self.box.db, "warpy-0.1.0.conf"))
        self.assertNotEqual(fingerprint(self.root), first)

    def test_a_compiler_appears(self):
        first = fingerprint(self.root)
        os.makedirs(os.path.join(self.root, "programs", "x86_64-linux", "ghc-9.12.4"))
        self.assertNotEqual(fingerprint(self.root), first)

    def test_the_record_of_the_pins_changes(self):
        first = fingerprint(self.root)
        record = os.path.join(self.root, "jprupp-git-pins")
        self.box.write(record, "lock warpy " + A + "\n")
        one = fingerprint(self.root)
        self.assertNotEqual(first, one)
        self.box.write(record, "lock warpy " + C + "\n")
        self.assertNotEqual(one, fingerprint(self.root))

    def test_the_cache_of_the_database_does_not_count(self):
        first = fingerprint(self.root)
        self.box.write(os.path.join(self.box.db, "package.cache"), "binary")
        self.assertEqual(fingerprint(self.root), first)


if __name__ == "__main__":
    unittest.main()
