"""Tests of the documentation check of haskell-dev, on made-up output of Haddock and ghc-pkg.

Run them from the root of the repository: python3 -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import os
import unittest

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


FIELDS = """name: haskoin-node
exposed-modules: Haskoin.Node Haskoin.Node.Address
                 Haskoin.Node.Peer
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
            dev.modules_of_packages(FIELDS, {"haskoin-node", "base", "haskoin-store"}),
            {
                "Haskoin.Node",
                "Haskoin.Node.Address",
                "Haskoin.Node.Peer",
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
        pages = {"Haskoin-Store-Web.html": page(["Haskoin-Node-Peer.html"])}
        self.assertEqual(dev.broken_links(pages, {"Haskoin.Node.Peer"}), [])

    def test_a_link_to_a_module_that_no_package_has(self):
        pages = {"Haskoin-Store-Web.html": page(["Haskoin-Store-Gone.html"])}
        self.assertEqual(len(dev.broken_links(pages, {"Haskoin.Node.Peer"})), 1)

    def test_a_link_to_an_anchor_that_an_own_page_lacks(self):
        pages = {
            "Haskoin-Store-Web.html": page(["Haskoin-Store-Common.html#t:Limit"]),
            "Haskoin-Store-Common.html": page(anchors=["t:Other"]),
        }
        self.assertEqual(
            dev.broken_links(pages, set()),
            ["Haskoin.Store.Web: a link to Haskoin-Store-Common.html#t:Limit, which that page does not have"],
        )


if __name__ == "__main__":
    unittest.main()
