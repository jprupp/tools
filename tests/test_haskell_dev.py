"""Tests of haskell-dev: the documentation check on made-up output of Haddock and ghc-pkg, its settings, the
builders, the test processes and the summary of a run.

Run them from the root of the repository: python3 -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "..", "haskell-dev")
LOADER = importlib.machinery.SourceFileLoader("haskell_dev", PATH)
SPEC = importlib.util.spec_from_loader("haskell_dev", LOADER)
dev = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(dev)

# The modules of the made-up package
OWN = {"Haskoin.Store", "Haskoin.Store.Web", "Haskoin.Store.Common"}


def missing(module, *names):
    """What Haddock prints about the links of a module that it could not resolve"""
    return ["Warning: %s: could not find link destinations for:" % module] + ["\t- " + name for name in names]


class LineLength(unittest.TestCase):
    LONG = "x = 1 -- " + "y" * 111

    def run_in_package(self, test):
        """Run a test in a package with a long line that its origin/master has, and a short one"""
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as package:
            os.chdir(package)
            try:
                self.git("init", "-q", "-b", "master")
                self.write("Old.hs", self.LONG)
                self.git("add", ".")
                self.git("commit", "-q", "-m", "old")
                self.git("update-ref", "refs/remotes/origin/master", "HEAD")
                test()
            finally:
                os.chdir(before)

    def git(self, *args):
        author = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *author, *args], check=True)

    def write(self, name, line):
        with open(name, "w") as f:
            f.write(line + "\n")

    def refused(self):
        with self.assertRaisesRegex(SystemExit, "check-long-lines failed"):
            dev.check_added("check-long-lines", "120")

    def test_a_long_line_of_master_passes_and_an_added_one_does_not_before_and_after_its_commit(self):
        def test():
            dev.check_added("check-long-lines", "120")
            self.write("New.hs", self.LONG)
            self.git("add", "-N", "New.hs")
            self.refused()
            self.git("add", ".")
            self.git("commit", "-q", "-m", "new")
            self.refused()
            self.write("New.hs", self.LONG[:119])
            dev.check_added("check-long-lines", "120")

        self.run_in_package(test)

    def test_the_runs_that_check_are_the_documentation_and_every_test(self):
        for words, checks in (
            (["docs"], True),
            (["test"], True),
            (["test", "Psbt"], False),
            (["test", "--match", "/a/"], False),
            (["build"], False),
        ):
            with mock.patch("sys.argv", ["haskell-dev", *words]):
                self.assertIs(dev.checks_added(dev.arguments()), checks, words)


class IsNameOf(unittest.TestCase):
    def test_a_name_of_an_own_module(self):
        self.assertTrue(dev.is_name_of("Haskoin.Store.Common.Limit", OWN))
        self.assertTrue(dev.is_name_of("Haskoin.Store.Limit", OWN))

    def test_a_module_of_a_dependency_with_the_same_start(self):
        self.assertFalse(dev.is_name_of("Haskoin.Store.WebCommon.GetTxs", OWN))
        self.assertFalse(dev.is_name_of("Haskoin.Store.Data.Transaction", OWN))

    def test_an_operator_with_a_dot(self):
        self.assertTrue(dev.is_name_of("Haskoin.Store.Web..:", OWN))
        self.assertTrue(dev.is_name_of("Haskoin.Store...", OWN))
        self.assertFalse(dev.is_name_of("Data.Function..", OWN))

    def test_a_name_without_module(self):
        self.assertFalse(dev.is_name_of("Limit", OWN))


class HaddockWarnings(unittest.TestCase):
    def test_links_of_a_re_exported_dependency_are_left_out(self):
        printed = missing(
            "Haskoin.Store",
            "Haskoin.Store.WebCommon.GetTxs",
            "Haskoin.Store.WebClient.ApiConfig",
            "Data.Text.Text",
        )
        self.assertEqual(dev.haddock_warnings(printed, OWN, []), [])

    def test_a_name_of_the_package_that_its_module_does_not_export(self):
        printed = missing("Haskoin.Store", "Haskoin.Store.WebCommon.GetTxs", "Haskoin.Store.Common.Limit")
        self.assertEqual(
            dev.haddock_warnings(printed, OWN, []),
            ["Haskoin.Store: no link destination for Haskoin.Store.Common.Limit, which its module does not export"],
        )

    def test_generated_names_and_modules(self):
        printed = missing("Haskoin.Store.Web", "Haskoin.Store.Web.Rep_Thing") + missing(
            "Haskoin.Store.Common", "Haskoin.Store.Common.Limit"
        )
        self.assertEqual(dev.haddock_warnings(printed, OWN, ["*.Common"]), [])


FIELDS = """name: made-up
exposed-modules: Made.Up Made.Up.Address
                 Made.Up.Peer
name: base
exposed-modules:
    Control.Applicative, Control.Arrow,
    Data.List
name: other
exposed-modules: Other.Module
name: haskoin-store
exposed-modules: Haskoin.Store
"""


class ModulesOfPackages(unittest.TestCase):
    def test_the_modules_of_the_packages_named_only(self):
        self.assertEqual(
            dev.modules_of_packages(FIELDS, {"made-up", "base", "haskoin-store"}),
            {
                "Made.Up",
                "Made.Up.Address",
                "Made.Up.Peer",
                "Control.Applicative",
                "Control.Arrow",
                "Data.List",
                "Haskoin.Store",
            },
        )


def page(links=(), anchors=()):
    """A page of the documentation with these links in its comments"""
    made = dev.CommentLinks()
    made.links, made.anchors = list(links), set(anchors)
    return made


class BrokenLinks(unittest.TestCase):
    def test_a_link_to_a_module_of_a_dependency(self):
        pages = {"Haskoin-Store-Web.html": page(["Made-Up-Peer.html"])}
        self.assertEqual(dev.broken_links(pages, {"Made.Up.Peer"}), [])

    def test_a_link_into_the_installed_documentation_of_a_dependency(self):
        # as Haddock writes them under Nix, where the dependencies have documentation
        links = [
            "${pkgroot}/../../../../x-ghc-doc/share/doc/ghc/html/libraries/base-4.21.3.0/Data-Maybe.html#t:Maybe",
            "/nix/store/x-text-2.1.2-doc/share/doc/text-2.1.2/html/Data-Text.html#t:Text",
        ]
        self.assertEqual(dev.broken_links({"Haskoin-Store-Web.html": page(links)}, set()), [])

    def test_a_link_to_a_module_that_no_package_has(self):
        pages = {"Haskoin-Store-Web.html": page(["Haskoin-Store-Gone.html"])}
        self.assertEqual(len(dev.broken_links(pages, {"Made.Up.Peer"})), 1)

    def test_a_link_to_an_anchor_that_an_own_page_lacks(self):
        pages = {
            "Haskoin-Store-Web.html": page(["Haskoin-Store-Common.html#t:Limit"]),
            "Haskoin-Store-Common.html": page(anchors=["t:Other"]),
        }
        self.assertEqual(
            dev.broken_links(pages, set()),
            ["Haskoin.Store.Web: a link to Haskoin-Store-Common.html#t:Limit, which that page does not have"],
        )


class SettingsOfAPackage(unittest.TestCase):
    def test_no_file_sets_nothing(self):
        settings = dev.settings_of({})
        self.assertEqual(settings.slow_specs, ())
        self.assertEqual(settings.generated_modules, ())
        self.assertIsNone(settings.test_jobs)

    def test_the_lists_and_the_number(self):
        settings = dev.settings_of({"slow-specs": ["Haskoin.Block", "*.Regtest.*"], "test-jobs": 20})
        self.assertEqual(settings.slow_specs, ("Haskoin.Block", "*.Regtest.*"))
        self.assertEqual(settings.test_jobs, 20)

    def test_a_name_that_is_no_setting(self):
        with self.assertRaisesRegex(ValueError, "no setting is named jobs"):
            dev.settings_of({"jobs": 20})

    def test_a_count_that_is_no_whole_number_of_one_or_more(self):
        for wrong in (0, -4, 2.5, "20", True, [20]):
            with self.assertRaisesRegex(ValueError, "test-jobs must be a whole number"):
                dev.settings_of({"test-jobs": wrong})

    def test_a_list_that_is_none(self):
        with self.assertRaisesRegex(ValueError, "slow-specs must be a list of texts"):
            dev.settings_of({"slow-specs": 3})


class TheWerrorSetting(unittest.TestCase):
    def test_off_without_a_setting(self):
        self.assertIs(dev.settings_of({}).werror, False)

    def test_the_setting(self):
        self.assertIs(dev.settings_of({"werror": True}).werror, True)
        self.assertIs(dev.settings_of({"werror": False}).werror, False)

    def test_a_value_that_is_no_boolean(self):
        for wrong in ("true", "yes", 1, 0, ["true"]):
            with self.assertRaisesRegex(ValueError, "werror must be true or false"):
                dev.settings_of({"werror": wrong})

    def test_the_cabal_flags_have_it_on_every_call_of_a_run(self):
        for release in (False, True):
            for how in (dev.PLAIN_CABAL, dev.NIX_CABAL):
                self.assertIn("--ghc-options=-Werror", dev.cabal_flags(release, how, True))
                self.assertNotIn("--ghc-options=-Werror", dev.cabal_flags(release, how))
                self.assertNotIn("--ghc-options=-Werror", dev.cabal_flags(release, how, False))

    def test_the_stack_builds_have_it_only_when_on(self):
        for call in (dev.build, dev.build_release):
            for expected in (False, True):
                self.check_stack_call(call, expected)

    def check_stack_call(self, call, expected):
        with mock.patch("subprocess.call", return_value=0) as called:
            call(("--no-nix",), expected)
        command = called.call_args[0][0]
        self.assertEqual("--ghc-options=-Werror" in command, expected)
        self.assertEqual(command[:2], ["stack", "--no-nix"])

    def test_the_other_flags_of_a_stack_build_stay(self):
        with mock.patch("subprocess.call", return_value=0) as called:
            dev.build((), True)
        self.assertEqual(called.call_args[0][0][:2], ["stack", "build"])
        self.assertIn("--fast", called.call_args[0][0])
        self.assertEqual(called.call_args[0][0][-2:], ["--test", "--no-run-tests"])


class TheBuilder(unittest.TestCase):
    def test_stack_without_a_setting(self):
        self.assertEqual(dev.settings_of({}).builder, "stack")

    def test_the_setting(self):
        self.assertEqual(dev.settings_of({"builder": "nix"}).builder, "nix")

    def test_cabal_is_a_builder(self):
        self.assertEqual(dev.settings_of({"builder": "cabal"}).builder, "cabal")

    def test_the_cabal_flag(self):
        with mock.patch("sys.argv", ["haskell-dev", "test", "--cabal"]):
            args = dev.arguments()
        self.assertEqual(dev.builder_of(args.builder, "nix"), "cabal")

    def test_cabal_flags_keep_the_two_builds_apart(self):
        development, release = dev.cabal_flags(False), dev.cabal_flags(True)
        self.assertIn("--disable-optimization", development)
        self.assertNotIn("--disable-optimization", release)
        self.assertNotEqual(development[1], release[1])

    def test_the_nix_builds_are_apart_from_those_of_cabal(self):
        for release in (False, True):
            plain, nix = dev.cabal_flags(release), dev.cabal_flags(release, dev.NIX_CABAL)
            self.assertNotEqual(plain[1], nix[1])
        self.assertEqual(dev.NIX_CABAL.run[:2], ("nix", "develop"))

    def test_a_builder_that_is_none(self):
        for wrong in ("make", "", 1, ["nix"]):
            with self.assertRaisesRegex(ValueError, 'builder must be one of "stack", "nix", "cabal"'):
                dev.settings_of({"builder": wrong})

    def test_a_flag_wins_over_the_setting(self):
        for command in (["build"], ["test", "Psbt"], ["docs"]):
            for flag, setting, builder in (("--nix", "stack", "nix"), ("--stack", "nix", "stack")):
                with mock.patch("sys.argv", ["haskell-dev"] + command + [flag]):
                    args = dev.arguments()
                self.assertEqual(dev.builder_of(args.builder, setting), builder)

    def test_no_flag_takes_the_setting(self):
        with mock.patch("sys.argv", ["haskell-dev", "test"]):
            args = dev.arguments()
        self.assertEqual(dev.builder_of(args.builder, "nix"), "nix")

    def test_both_flags_are_a_mistake(self):
        with mock.patch("sys.argv", ["haskell-dev", "build", "--nix", "--stack"]):
            with mock.patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    dev.arguments()


class JobsOfATestRun(unittest.TestCase):
    def test_without_flag_or_setting(self):
        self.assertEqual(dev.jobs_of(None, None, 24), dev.MOST_JOBS)
        self.assertEqual(dev.jobs_of(None, None, 4), 4)

    def test_the_setting_and_no_more_than_the_processors(self):
        self.assertEqual(dev.jobs_of(None, 20, 24), 20)
        self.assertEqual(dev.jobs_of(None, 20, 4), 4)
        self.assertEqual(dev.jobs_of(None, 2, 24), 2)

    def test_the_flag_as_given(self):
        self.assertEqual(dev.jobs_of(3, 20, 24), 3)
        self.assertEqual(dev.jobs_of(32, 20, 24), 32)
        self.assertEqual(dev.jobs_of(32, None, 4), 32)


class ABuiltSuite(unittest.TestCase):
    def test_the_options_of_ci(self):
        argv = ["haskell-dev", "test", "--no-build", "--stack-option=--no-nix"]
        with mock.patch("sys.argv", argv):
            args = dev.arguments()
        self.assertTrue(args.no_build)
        self.assertEqual(args.stack_option, ["--no-nix"])

    def test_the_binary_is_found_with_the_options_of_its_build(self):
        with mock.patch.object(dev.subprocess, "check_output", return_value="dist\n") as path:
            with mock.patch.object(dev.os.path, "exists", return_value=True):
                spec = dev.test_binary(dev.WORK_DIR, ["--nix"])
        self.assertEqual(spec, os.path.join("dist", "build", "spec", "spec"))
        self.assertEqual(path.call_args.args[0], ["stack", "--nix", "--work-dir", ".stack-work", "path", "--dist-dir"])


HADDOCK_PRINTED = """Warning: Haskoin.Store.Web: could not find link destinations for:
\t- Haskoin.Store.Web.Limit
Warning: Haskoin.Store.Common: could not find link destinations for:
\t- Foo.Bar.Baz
"""


class DocsWithoutBuilding(unittest.TestCase):
    def test_the_arguments(self):
        argv = ["haskell-dev", "docs", "--stack", "--no-build", "--stack-option=--no-nix"]
        with mock.patch("sys.argv", argv):
            args = dev.arguments()
        self.assertTrue(args.no_build)
        self.assertEqual(args.stack_option, ["--no-nix"])
        self.assertEqual(args.builder, "stack")

    def test_the_build_is_the_default(self):
        with mock.patch("sys.argv", ["haskell-dev", "docs"]):
            args = dev.arguments()
        self.assertFalse(args.no_build)
        self.assertEqual(args.stack_option, [])

    def test_nix_and_cabal_refuse_the_options_of_stack(self):
        for builder in ("Nix", "Cabal"):
            for flags in (["--no-build"], ["--stack-option=--no-nix"]):
                with mock.patch("sys.argv", ["haskell-dev", "docs"] + flags):
                    args = dev.arguments()
                with self.assertRaisesRegex(SystemExit, "for the builder stack"):
                    dev.refuse_stack_only_options(args, builder)

    def test_the_cabal_builder_writes_the_cabal_file_with_hpack_of_the_path(self):
        with tempfile.TemporaryDirectory() as folder:
            cwd = os.getcwd()
            os.chdir(folder)
            try:
                with open("package.yaml", "w") as f:
                    f.write("name: demo\n")
                with mock.patch("subprocess.call", return_value=0) as call:
                    self.assertEqual(dev.generate_cabal_file(dev.PLAIN_CABAL), 0)
                call.assert_called_once_with(["hpack", "--silent"])
                with mock.patch("subprocess.call", return_value=0) as call:
                    dev.generate_cabal_file(dev.NIX_CABAL)
                call.assert_called_once_with(["nix", "develop", "--command", "hpack", "--silent"])
                with mock.patch("subprocess.call", side_effect=FileNotFoundError):
                    with self.assertRaisesRegex(SystemExit, "none on the PATH"):
                        dev.generate_cabal_file(dev.PLAIN_CABAL)
                os.remove("package.yaml")
                with mock.patch("subprocess.call") as call:
                    self.assertEqual(dev.generate_cabal_file(dev.PLAIN_CABAL), 0)
                call.assert_not_called()
            finally:
                os.chdir(cwd)

    def test_a_plain_docs_run_and_a_test_run_are_not_refused(self):
        for command in (["docs"], ["test", "--no-build"], ["build"]):
            with mock.patch("sys.argv", ["haskell-dev"] + command):
                args = dev.arguments()
            dev.refuse_stack_only_options(args, "Nix")

    def in_a_folder(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        old = os.getcwd()
        os.chdir(folder.name)
        self.addCleanup(os.chdir, old)
        return folder.name

    def test_the_error_without_the_output_file_names_it(self):
        self.in_a_folder()
        with self.assertRaisesRegex(SystemExit, "no .stack-work/haddock-output.txt"):
            dev.docs_built([], dev.settings_of({}))

    def test_the_same_problems_from_a_saved_output_as_from_a_build(self):
        self.in_a_folder()
        os.makedirs(".stack-work")
        with open(dev.HADDOCK_OUTPUT, "w") as f:
            f.write(HADDOCK_PRINTED)
        seen = []

        def check(printed, generated, dist, dependencies):
            seen.append((printed, dist))
            return 0

        class Build:
            stdout = [line + "\n" for line in HADDOCK_PRINTED.splitlines()]

            def wait(self):
                return 0

        with mock.patch.object(dev, "check_docs", side_effect=check):
            with mock.patch.object(dev.subprocess, "check_output", return_value="dist\n"):
                self.assertEqual(dev.docs_built([], dev.settings_of({})), 0)
                with mock.patch.object(dev.subprocess, "Popen", return_value=Build()):
                    with mock.patch.object(dev.sys.stdout, "write"):
                        self.assertEqual(dev.docs(dev.settings_of({})), 0)
        (from_a_file, _), (from_a_build, _) = seen
        self.assertEqual(from_a_file, from_a_build)
        self.assertTrue(from_a_file)

    def test_the_files_and_the_modules_of_the_dependencies_come_from_the_work_folder_with_the_options(self):
        self.in_a_folder()
        os.makedirs(".stack-work")
        with open(dev.HADDOCK_OUTPUT, "w") as f:
            f.write(HADDOCK_PRINTED)
        modules = []

        def check(printed, generated, dist, dependencies):
            modules.append(dependencies(set()))
            return 0

        with mock.patch.object(dev, "check_docs", side_effect=check):
            with mock.patch.object(dev.subprocess, "check_output", side_effect=["dist\n", "base 4.0\n", ""]) as stack:
                dev.docs_built(["--no-nix"], dev.settings_of({}))
        calls = [call.args[0] for call in stack.call_args_list]
        self.assertEqual(calls[0], ["stack", "--no-nix", "--work-dir", ".stack-work", "path", "--dist-dir"])
        for call in calls[1:]:
            self.assertEqual(call[:4], ["stack", "--no-nix", "--work-dir", ".stack-work"])


class ThePagesOfTheDocumentation(unittest.TestCase):
    def test_the_pages_of_an_older_version_are_not_taken(self):
        with tempfile.TemporaryDirectory() as folder:
            older, newer = (os.path.join(folder, "build", "nqe-" + version) for version in ("0.6", "0.7"))
            for dist in (older, newer):
                os.makedirs(os.path.join(dist, "doc", "html"))
            os.makedirs(os.path.join(folder, "cache"))
            units = [
                {"pkg-name": "base", "type": "pre-existing"},
                {"pkg-name": "nqe", "style": "local", "dist-dir": os.path.join(newer, "t", "spec")},
                {"pkg-name": "nqe", "style": "local", "dist-dir": newer},
            ]
            with open(os.path.join(folder, "cache", "plan.json"), "w") as plan:
                json.dump({"install-plan": units}, plan)
            self.assertEqual(dev.docs_dist(folder), newer)


class TheColoursOfHspec(unittest.TestCase):
    # hspec colours its output on GitHub Actions, even into a pipe
    def test_a_coloured_listing(self):
        listing = "\nHaskoin.Store.Alarm\n  the alarm\n    sleeps [\x1b[32m\u2714\x1b[0m]\n"
        self.assertEqual(dev.shares_of(listing, [], ()), [dev.Share("/Haskoin.Store.Alarm/", 1)])

    def test_a_coloured_summary(self):
        found = dev.summary_of("Finished\n\x1b[31m1575 examples, 2 failures, 1 pending\x1b[0m\n")
        self.assertEqual(found.groups(), ("1575", "2", "1"))


class TheNixShellEnvironment(unittest.TestCase):
    def test_plain_run_uses_current_environment(self):
        with mock.patch.dict(os.environ, {"FROM_CALLER": "yes"}, clear=False):
            with mock.patch.object(dev.subprocess, "run") as run:
                env = dev.shell_environment(())
        run.assert_not_called()
        self.assertEqual(env["FROM_CALLER"], "yes")

    def test_nix_run_reads_shell_environment_and_keeps_caller_testbed_no_skip(self):
        raw = b"HASKOIN_TEST_STORE=/nix/store/x/bin/haskoin-store\0MULTI=a=b\nc\0TESTBED_NO_SKIP=1\0"
        found = mock.Mock(returncode=0, stdout=raw, stderr=b"")
        with mock.patch.dict(os.environ, {"TESTBED_NO_SKIP": ""}, clear=True):
            with mock.patch.object(dev.subprocess, "run", return_value=found) as run:
                env = dev.shell_environment(("nix", "develop", "f#s", "--command"))
        run.assert_called_once_with(["nix", "develop", "f#s", "--command", "env", "-0"], capture_output=True)
        self.assertEqual(env["HASKOIN_TEST_STORE"], "/nix/store/x/bin/haskoin-store")
        self.assertEqual(env["MULTI"], "a=b\nc")
        self.assertEqual(env["TESTBED_NO_SKIP"], "")

    def test_run_in_processes_passes_shell_environment_with_per_worker_tmpdir(self):
        seen = []

        def fake_share(spec, share, seed, env):
            seen.append(env)
            return dev.Run(share, 0.1, 0, "1 example, 0 failures\n")

        with mock.patch.object(dev, "run_share", side_effect=fake_share):
            dev.run_in_processes("/bin/spec", [dev.Share("/A/", 1)], 1, 7, {"HASKOIN_TEST_STORE": "/nix/store/s"})
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["HASKOIN_TEST_STORE"], "/nix/store/s")
        self.assertIn("haskell-dev-", seen[0]["TMPDIR"])


if __name__ == "__main__":
    unittest.main()
