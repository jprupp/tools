"""Tests of the job "script" of ci-local's steps (ci-local.d/steps/job.sh): the commands of SCRIPTS run as steps,
from the root of the checkout, with the seconds of each, and the job stops at the first that fails.

Run them from the root of the repository: python3 -m unittest discover -s tests
"""

import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JOB = os.path.join(HERE, "..", "ci-local.d", "steps", "job.sh")


def run_job(scripts, cwd):
    env = dict(os.environ, SCRIPTS=scripts)
    return subprocess.run(["bash", JOB, "script"], cwd=cwd, env=env, capture_output=True, text=True)


class ScriptJob(unittest.TestCase):
    def test_each_command_is_a_step_run_from_the_checkout(self):
        with tempfile.TemporaryDirectory() as checkout:
            done = run_job("echo one > first\n\necho two > second\n", checkout)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("Run echo one > first", done.stdout)
            self.assertIn("Run echo two > second", done.stdout)
            self.assertRegex(done.stdout, r"seconds per step: Run echo one > first \d+, Run echo two > second \d+")
            with open(os.path.join(checkout, "first")) as f:
                self.assertEqual(f.read(), "one\n")
            with open(os.path.join(checkout, "second")) as f:
                self.assertEqual(f.read(), "two\n")

    def test_the_job_stops_at_the_first_command_that_fails(self):
        with tempfile.TemporaryDirectory() as checkout:
            done = run_job("false\ntouch after\n", checkout)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("seconds per step: Run false", done.stdout)
            self.assertFalse(os.path.exists(os.path.join(checkout, "after")))


if __name__ == "__main__":
    unittest.main()


STACK_CI = os.path.join(HERE, "..", "stack-ci")


def run_stack_ci(step, werror, cwd, log):
    """Run a step of stack-ci with a stack that only records its arguments, one call to a line"""
    fake = os.path.join(cwd, "stack")
    with open(fake, "w") as f:
        f.write('#!/bin/sh\necho "$@" >> "%s"\n[ "$1 $2" = "--no-nix path" ] && echo "$PWD/none"\nexit 0\n' % log)
    os.chmod(fake, 0o755)
    env = dict(os.environ, PATH=cwd + os.pathsep + os.environ["PATH"], BENCH="true")
    env.pop("WERROR", None)
    if werror is not None:
        env["WERROR"] = werror
    return subprocess.run(["bash", STACK_CI, "--no-nix", step], cwd=cwd, env=env, capture_output=True, text=True)


class WerrorInStackCi(unittest.TestCase):
    def calls(self, step, werror):
        with tempfile.TemporaryDirectory() as checkout:
            log = os.path.join(checkout, "calls")
            done = run_stack_ci(step, werror, checkout, log)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            with open(log) as f:
                return [line for line in f.read().splitlines() if " build " in line]

    def test_every_build_step_has_the_option_when_on(self):
        for step in ("dependencies", "package", "haddock", "tests"):
            builds = self.calls(step, "true")
            self.assertTrue(builds, step)
            for line in builds:
                self.assertIn("--ghc-options=-Werror", line.split(), step)

    def test_no_build_step_has_it_when_off_or_unset(self):
        for step in ("dependencies", "package", "haddock", "tests"):
            for werror in (None, "false", ""):
                for line in self.calls(step, werror):
                    self.assertNotIn("Werror", line)
