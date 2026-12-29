"""Tests of the job "script" of ci-local's steps (ci-local.d/steps/job.sh): the commands of SCRIPTS run as steps,
from the folder of the package, with the seconds of each, and the job stops at the first that fails.

Run them from the root of the repository: python3 -m unittest discover -s tests
"""

import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JOB = os.path.join(HERE, "..", "ci-local.d", "steps", "job.sh")


def package_folder(workspace):
    """The folder of a package in a workspace, made"""
    folder = os.path.join(workspace, "repos", "pkg")
    os.makedirs(folder, exist_ok=True)
    return folder


def run_os_job(docs, cwd):
    """Run the os job with tools that only record their arguments, one call to a line, in the file calls"""
    tools = os.path.join(cwd, ".jprupp-tools")
    os.makedirs(tools)
    for tool in ("check-stack-paths", "stack-ci", "drop-git-deps", "haskell-dev"):
        path = os.path.join(tools, tool)
        calls = os.path.join(cwd, "calls")
        with open(path, "w") as f:
            if tool == "haskell-dev":  # run with python3
                f.write("import sys\nopen(%r, 'a').write('haskell-dev ' + ' '.join(sys.argv[1:]) + '\\n')\n" % calls)
            else:
                f.write('#!/bin/sh\necho "%s $*" >> "%s"\n' % (tool, calls))
        os.chmod(path, 0o755)
    fake = os.path.join(cwd, "bin")
    os.makedirs(fake)
    with open(os.path.join(fake, "stack"), "w") as f:
        f.write("#!/bin/sh\necho stack 3\n")
    os.chmod(os.path.join(fake, "stack"), 0o755)
    home = os.path.join(cwd, "home")
    os.makedirs(home)
    env = dict(os.environ, PATH=fake + os.pathsep + os.environ["PATH"], HOME=home, PACKAGES="", DOCS=docs)
    done = subprocess.run(["bash", JOB, "os"], cwd=package_folder(cwd), env=env, capture_output=True, text=True)
    with open(os.path.join(cwd, "calls")) as f:
        return done, f.read().splitlines()


def run_job(scripts, cwd):
    env = dict(os.environ, SCRIPTS=scripts)
    return subprocess.run(["bash", JOB, "script"], cwd=package_folder(cwd), env=env, capture_output=True, text=True)


class OsJob(unittest.TestCase):
    def test_the_steps_of_the_workflow_in_its_order(self):
        with tempfile.TemporaryDirectory() as checkout:
            done, calls = run_os_job("true", checkout)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(
                calls,
                [
                    "check-stack-paths ",
                    "drop-git-deps --if-changed stack --no-nix",
                    "stack-ci --no-nix dependencies",
                    "drop-git-deps --record",
                    "stack-ci --no-nix package",
                    "stack-ci --no-nix haddock",
                    "stack-ci --no-nix tests",
                    "haskell-dev docs --stack --no-build --stack-option=--no-nix",
                ],
            )

    def test_no_check_of_the_documentation_without_the_setting(self):
        with tempfile.TemporaryDirectory() as checkout:
            done, calls = run_os_job("false", checkout)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertFalse([call for call in calls if call.startswith("haskell-dev")])


class ScriptJob(unittest.TestCase):
    def test_each_command_is_a_step_run_from_the_checkout(self):
        with tempfile.TemporaryDirectory() as checkout:
            done = run_job("echo one > first\n\necho two > second\n", checkout)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("Run echo one > first", done.stdout)
            self.assertIn("Run echo two > second", done.stdout)
            self.assertRegex(done.stdout, r"seconds per step: Run echo one > first \d+, Run echo two > second \d+")
            with open(os.path.join(package_folder(checkout), "first")) as f:
                self.assertEqual(f.read(), "one\n")
            with open(os.path.join(package_folder(checkout), "second")) as f:
                self.assertEqual(f.read(), "two\n")

    def test_the_job_stops_at_the_first_command_that_fails(self):
        with tempfile.TemporaryDirectory() as checkout:
            done = run_job("false\ntouch after\n", checkout)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("seconds per step: Run false", done.stdout)
            self.assertFalse(os.path.exists(os.path.join(package_folder(checkout), "after")))


if __name__ == "__main__":
    unittest.main()


STACK_CI = os.path.join(HERE, "..", "stack-ci")


def run_stack_ci(step, werror, cwd, log, extra=None, own_stack_yaml=True):
    """Run a step of stack-ci with a stack that only records its arguments, one call to a line, in a package that has
    a stack.yaml of its own or is one of a workspace"""
    if own_stack_yaml:
        open(os.path.join(cwd, "stack.yaml"), "w").close()
    else:
        with open(os.path.join(cwd, "package.yaml"), "w") as f:
            f.write("name: haskoin-core # the package\nversion: 1.0.0\n")
    fake = os.path.join(cwd, "stack")
    with open(fake, "w") as f:
        f.write(
            '#!/bin/sh\necho "$@" >> "%s"\n'
            'case "$*" in\n'
            '  *"path --dist-dir") echo "$PWD/none"; exit 0 ;;\n'
            '  *"path --local-install-root") echo "$PWD/.stack-work/install/x86_64-linux/new/9.12.4"; exit 0 ;;\n'
            "esac\n"
            "echo 'Warning: from stack'\n"
            "exit ${STACK_EXIT:-0}\n" % log
        )
    os.chmod(fake, 0o755)
    env = dict(os.environ, PATH=cwd + os.pathsep + os.environ["PATH"], BENCH="true")
    env.pop("WERROR", None)
    if werror is not None:
        env["WERROR"] = werror
    env.update(extra or {})
    return subprocess.run(["bash", STACK_CI, "--no-nix", step], cwd=cwd, env=env, capture_output=True, text=True)


class TheOneDocumentationBuild(unittest.TestCase):
    def test_the_output_is_kept_and_shown_and_old_pages_and_output_are_gone(self):
        with tempfile.TemporaryDirectory() as checkout:
            log = os.path.join(checkout, "calls")
            pages = os.path.join(checkout, "none", "doc", "html", "pkg")
            os.makedirs(pages)
            os.makedirs(os.path.join(checkout, ".stack-work"))
            with open(os.path.join(pages, "Gone-Module.html"), "w") as f:
                f.write("stale")
            with open(os.path.join(checkout, ".stack-work", "haddock-output.txt"), "w") as f:
                f.write("stale")
            done = run_stack_ci("haddock", None, checkout, log)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertFalse(os.path.exists(os.path.join(pages, "Gone-Module.html")))
            with open(os.path.join(checkout, ".stack-work", "haddock-output.txt")) as f:
                self.assertEqual(f.read(), "Warning: from stack\n")
            self.assertIn("Warning: from stack", done.stdout)

    def test_a_failure_of_stack_fails_the_step(self):
        with tempfile.TemporaryDirectory() as checkout:
            log = os.path.join(checkout, "calls")
            done = run_stack_ci("haddock", None, checkout, log, {"STACK_EXIT": "3"})
            self.assertNotEqual(done.returncode, 0)

    def test_the_command_of_stack_is_as_it_was(self):
        with tempfile.TemporaryDirectory() as checkout:
            log = os.path.join(checkout, "calls")
            run_stack_ci("haddock", None, checkout, log)
            with open(log) as f:
                build = [line for line in f.read().splitlines() if " build " in line]
            self.assertEqual(
                build,
                [
                    "--no-nix build --install-ghc --test --bench --no-run-benchmarks --no-run-tests --haddock "
                    "--no-haddock-deps --force-dirty"
                ],
            )


class APackageOfAWorkspace(unittest.TestCase):
    def test_every_build_names_the_package(self):
        for step in ("dependencies", "package", "haddock", "tests"):
            with tempfile.TemporaryDirectory() as checkout:
                log = os.path.join(checkout, "calls")
                done = run_stack_ci(step, None, checkout, log, own_stack_yaml=False)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                with open(log) as f:
                    builds = [line for line in f.read().splitlines() if " build " in line]
                self.assertTrue(builds, step)
                for line in builds:
                    self.assertTrue(line.startswith("--no-nix build haskoin-core "), line)


def git(cwd, *args):
    """Run git, with an author, and with submodules by path allowed"""
    settings = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "protocol.file.allow=always"]
    settings += ["-c", "commit.gpgsign=false"]
    done = subprocess.run(["git", *settings, *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise AssertionError(done.stderr)
    return done.stdout.strip()


class WorkspaceSiblings(unittest.TestCase):
    SCRIPT = os.path.join(HERE, "..", "workspace-siblings")

    def workspace(self, top, own_stack_yaml=False):
        """A clone of a workspace of the packages one, two and other (not in its stack.yaml), with one checked out,
        and the newest commit of two, which the workspace does not have yet"""
        origin = os.path.join(top, "origin")
        os.makedirs(origin)
        git(origin, "init", "-q", "-b", "master")
        for name in ("one", "two", "other"):
            repository = os.path.join(top, name)
            os.makedirs(repository)
            git(repository, "init", "-q", "-b", "master")
            git(repository, "commit", "-q", "--allow-empty", "-m", "first")
            git(origin, "submodule", "add", "-q", repository, "repos/" + name)
        with open(os.path.join(origin, "stack.yaml"), "w") as f:
            f.write("snapshot: x\npackages:\n  - repos/one\n  - repos/two # after one\n")
        git(origin, "add", ".")
        git(origin, "commit", "-q", "-m", "workspace")
        git(os.path.join(top, "two"), "commit", "-q", "--allow-empty", "-m", "second")
        clone = os.path.join(top, "clone")
        git(top, "clone", "-q", origin, clone)
        git(top, "clone", "-q", os.path.join(top, "one"), os.path.join(clone, "repos", "one"))
        if own_stack_yaml:
            open(os.path.join(clone, "repos", "one", "stack.yaml"), "w").close()
        return clone, git(os.path.join(top, "two"), "rev-parse", "HEAD")

    def run_script(self, clone, name):
        env = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="protocol.file.allow")
        env["GIT_CONFIG_VALUE_0"] = "always"
        return subprocess.run(["bash", self.SCRIPT, name], cwd=clone, env=env, capture_output=True, text=True)

    def test_the_others_of_the_stack_yaml_come_at_their_newest_commit(self):
        with tempfile.TemporaryDirectory() as top:
            clone, newest = self.workspace(top)
            for _ in range(2):  # the second run finds the folders there
                done = self.run_script(clone, "one")
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(git(os.path.join(clone, "repos", "two"), "rev-parse", "HEAD"), newest)
            self.assertEqual(os.listdir(os.path.join(clone, "repos", "other")), [])

    def test_nothing_comes_for_a_package_with_a_stack_yaml(self):
        with tempfile.TemporaryDirectory() as top:
            clone, _ = self.workspace(top, own_stack_yaml=True)
            self.assertEqual(self.run_script(clone, "one").returncode, 0)
            self.assertEqual(os.listdir(os.path.join(clone, "repos", "two")), [])

    def test_a_package_that_the_workspace_does_not_build_is_an_error(self):
        with tempfile.TemporaryDirectory() as top:
            clone, _ = self.workspace(top)
            done = self.run_script(clone, "other")
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("has no repos/other", done.stderr)


class PruningTheWorkFolder(unittest.TestCase):
    def test_only_the_install_folder_of_this_build_stays(self):
        with tempfile.TemporaryDirectory() as checkout:
            log = os.path.join(checkout, "calls")
            install = os.path.join(checkout, ".stack-work", "install", "x86_64-linux")
            for name in ("new", "old", "older"):
                os.makedirs(os.path.join(install, name, "9.12.4"))
            os.makedirs(os.path.join(checkout, ".stack-work", "dist"))
            done = run_stack_ci("prune-work", None, checkout, log)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(os.listdir(install), ["new"])
            self.assertTrue(os.path.isdir(os.path.join(checkout, ".stack-work", "dist")))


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
