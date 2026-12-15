"""Tests of prune-caches on recorded JSON of `gh cache list`: the plan, and the script run in dry-run and for real
with a gh that serves the JSON and records what it is asked to delete.

Run them from the root of the repository: python3 -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "..", "prune-caches")
LOADER = importlib.machinery.SourceFileLoader("prune_caches", PATH)
SPEC = importlib.util.spec_from_loader("prune_caches", LOADER)
prune = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(prune)

OS = "Linux-ubuntu-26.04"
SNAPSHOT = "nightly-2026-11-07"
MASTER = "refs/heads/master"
GB = 10**9
_ids = iter(range(1, 10000))


def cache(key, ref, day, size=GB):
    return {
        "id": next(_ids),
        "key": key,
        "ref": ref,
        "sizeInBytes": size,
        "createdAt": "2026-12-%02dT10:00:00Z" % day,
    }


def deps(ref, day, run):
    return cache("stack-deps-%s-%s-%d-1" % (OS, SNAPSHOT, run), ref, day)


def work(ref, day, commit, kind="plain"):
    return cache("stack-work-%s-%s-%s-%s" % (kind, OS, SNAPSHOT, commit * 40), ref, day)


def old(ref, day, werror=False):
    return cache("stack%s-os-%s-%s" % ("-werror" if werror else "", OS, "f" * 64), ref, day)


def deleted(caches, closed=()):
    return {c["key"] for c, _ in prune.plan(caches, MASTER, set(closed))}


class ThePlan(unittest.TestCase):
    def test_the_newest_of_each_ref_and_prefix_stays(self):
        first, second, third = deps(MASTER, 10, 100), deps(MASTER, 12, 300), deps(MASTER, 11, 200)
        other_ref = deps("refs/heads/measure", 9, 50)
        self.assertEqual(deleted([first, second, third, other_ref]), {first["key"], third["key"]})

    def test_the_kinds_of_work_cache_are_apart(self):
        plain1, plain2 = work(MASTER, 10, "a"), work(MASTER, 11, "b")
        werror1, werror2 = work(MASTER, 9, "c", "werror"), work(MASTER, 12, "d", "werror")
        self.assertEqual(deleted([plain1, plain2, werror1, werror2]), {plain1["key"], werror1["key"]})

    def test_the_dependencies_and_the_work_are_apart(self):
        everything = [deps(MASTER, 10, 1), work(MASTER, 10, "a")]
        self.assertEqual(deleted(everything), set())

    def test_another_snapshot_is_another_prefix(self):
        one = deps(MASTER, 10, 1)
        two = cache("stack-deps-%s-lts-24.1-2-1" % OS, MASTER, 11)
        self.assertEqual(deleted([one, two]), set())

    def test_a_closed_pull_request_loses_every_cache(self):
        ref = "refs/pull/73/merge"
        mine = [deps(ref, 10, 1), deps(ref, 11, 2), work(ref, 11, "a")]
        kept = [deps("refs/pull/74/merge", 11, 3), deps(MASTER, 11, 4)]
        self.assertEqual(deleted(mine + kept, closed=[73]), {c["key"] for c in mine})

    def test_an_open_pull_request_keeps_its_newest(self):
        ref = "refs/pull/75/merge"
        one, two = deps(ref, 10, 1), deps(ref, 11, 2)
        self.assertEqual(deleted([one, two], closed=[73]), {one["key"]})

    def test_the_old_caches_wait_for_a_new_dependency_cache_on_the_default_branch(self):
        olds = [old(MASTER, 9), old("refs/pull/75/merge", 10, werror=True)]
        self.assertEqual(deleted(olds), set())
        # a new cache on another ref is not enough
        self.assertEqual(deleted(olds + [deps("refs/heads/measure", 11, 1)]), set())
        # a work cache on master is not enough either
        self.assertEqual(deleted(olds + [work(MASTER, 11, "a")]), set())
        new = deps(MASTER, 11, 1)
        self.assertEqual(deleted(olds + [new]), {c["key"] for c in olds})

    def test_an_unknown_key_is_never_touched(self):
        strangers = [
            cache("cabal-store-linux-abc", MASTER, 1),
            cache("stack-deps-no-run-number", MASTER, 2),
            cache("stack-work-plain-%s-%s-nothex" % (OS, SNAPSHOT), "refs/pull/73/merge", 3),
            cache("npm-linux", "refs/pull/73/merge", 4),
            cache("npm-linux", "refs/pull/73/merge", 5),
        ]
        self.assertEqual(deleted(strangers + [deps(MASTER, 6, 1)], closed=[73]), set())

    def test_the_reason_is_given(self):
        first, second = deps(MASTER, 10, 1), deps(MASTER, 11, 2)
        (found, reason), = prune.plan([first, second], MASTER, set())
        self.assertEqual(found["id"], first["id"])
        self.assertIn("older", reason)

    def test_keys_of_the_workflow_are_told_from_their_run_numbers(self):
        self.assertEqual(
            prune.prefix_of("stack-deps-Linux-ubuntu-26.04-nightly-2026-11-07-49662140980-2"),
            "stack-deps-Linux-ubuntu-26.04-nightly-2026-11-07-",
        )
        self.assertEqual(
            prune.prefix_of("stack-work-werror-Linux-ubuntu-26.04-lts-24.1-" + "ab12" * 10),
            "stack-work-werror-Linux-ubuntu-26.04-lts-24.1-",
        )
        self.assertIsNone(prune.prefix_of("stack-os-Linux-ubuntu-26.04-abc"))


FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
folder = os.environ["FAKE_GH"]
arguments = sys.argv[1:]
if arguments[:2] == ["cache", "list"]:
    print(open(os.path.join(folder, "caches.json")).read())
elif arguments[:2] == ["repo", "view"]:
    print("master")
elif arguments[:2] == ["pr", "view"]:
    print("CLOSED" if arguments[2] in json.load(open(os.path.join(folder, "closed.json"))) else "OPEN")
elif arguments[:2] == ["cache", "delete"]:
    open(os.path.join(folder, "deleted"), "a").write(arguments[2] + "\\n")
    if arguments[2] == os.environ.get("FAKE_GH_GONE"):
        sys.stderr.write("X Could not find a cache matching %s\\n" % arguments[2])
        sys.exit(1)
    if arguments[2] == os.environ.get("FAKE_GH_FAILS"):
        sys.stderr.write("HTTP 500\\n")
        sys.exit(1)
else:
    sys.stderr.write("unexpected gh call: %s\\n" % arguments)
    sys.exit(3)
"""


class TheScript(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        gh = os.path.join(self.folder, "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH)
        os.chmod(gh, 0o755)
        # the cache of a closed pull request, two of master (the older goes), an old one, and a stranger
        self.closed = cache("stack-deps-%s-%s-1-1" % (OS, SNAPSHOT), "refs/pull/73/merge", 10)
        self.older = deps(MASTER, 10, 2)
        self.newer = deps(MASTER, 12, 3)
        self.old = old(MASTER, 5)
        self.stranger = cache("other", MASTER, 1)
        self.caches = [self.closed, self.older, self.newer, self.old, self.stranger]
        with open(os.path.join(self.folder, "caches.json"), "w") as f:
            json.dump(self.caches, f)
        with open(os.path.join(self.folder, "closed.json"), "w") as f:
            json.dump(["73"], f)

    def run_script(self, *arguments, **extra):
        env = dict(os.environ, PATH=self.folder + os.pathsep + os.environ["PATH"], FAKE_GH=self.folder, **extra)
        return subprocess.run(["python3", PATH, *arguments], env=env, capture_output=True, text=True)

    def asked_to_delete(self):
        try:
            with open(os.path.join(self.folder, "deleted")) as f:
                return f.read().split()
        except FileNotFoundError:
            return []

    def test_a_dry_run_prints_the_plan_and_deletes_nothing(self):
        done = self.run_script("--dry-run", "--repo", "jprupp/haskoin-store")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.asked_to_delete(), [])
        for found in (self.closed, self.older, self.old):
            self.assertIn(found["key"], done.stdout)
            self.assertIn(str(found["id"]), done.stdout)
        self.assertNotIn(self.newer["key"], done.stdout)
        self.assertNotIn(self.stranger["key"], done.stdout)
        self.assertIn("would delete 3 caches, 2000 MB left", done.stdout)
        self.assertIn("pull request 73 is closed", done.stdout)

    def test_a_real_run_deletes_by_id(self):
        done = self.run_script("--repo", "jprupp/haskoin-store")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            sorted(self.asked_to_delete()), sorted(str(c["id"]) for c in (self.closed, self.older, self.old))
        )
        self.assertIn("deleted 3 caches", done.stdout)

    def test_a_cache_that_is_gone_is_no_failure_but_another_error_is(self):
        done = self.run_script("--repo", "jprupp/haskoin-store", FAKE_GH_GONE=str(self.older["id"]))
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.run_script("--repo", "jprupp/haskoin-store", FAKE_GH_FAILS=str(self.older["id"]))
        self.assertEqual(done.returncode, 1)
        self.assertIn("could not delete", done.stderr)

    def test_the_repositories_come_from_the_config_file(self):
        config = os.path.join(self.folder, "prune-caches.conf")
        with open(config, "w") as f:
            f.write("# the repositories\nREPOS=jprupp/haskoin-store jprupp/nqe  # two\n")
        done = self.run_script("--dry-run", "--config", config)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("jprupp/haskoin-store:", done.stdout)
        self.assertIn("jprupp/nqe:", done.stdout)

    def test_a_missing_config_file_is_an_error_that_names_it(self):
        done = self.run_script("--dry-run", "--config", os.path.join(self.folder, "none.conf"))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("none.conf", done.stderr)


if __name__ == "__main__":
    unittest.main()
