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
