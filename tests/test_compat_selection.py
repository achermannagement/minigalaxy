"""Picker entry construction, shared by the GTK and TUI frontends."""

from types import SimpleNamespace
from unittest import TestCase

from minigalaxy.compat.selection import (
    CUSTOM_LABEL,
    GLOBAL_LABEL,
    build_selections,
    selection_index,
)


def runtimes():
    return [
        SimpleNamespace(key="GE-Proton", name="GE-Proton (latest)", path="GE-Proton"),
        SimpleNamespace(key="custom", name="Custom path", path=""),
        SimpleNamespace(key="custom", name="GE-Proton10-34", path="/builds/GE-Proton10-34"),
    ]


class BuildSelectionsTest(TestCase):
    def test_global_entry_comes_first(self):
        self.assertEqual(("", "", GLOBAL_LABEL), build_selections(runtimes())[0])

    def test_token_runtimes_carry_no_path(self):
        self.assertIn(("GE-Proton", "", "GE-Proton (latest)"), build_selections(runtimes()))

    def test_installed_builds_are_offered_by_path(self):
        self.assertIn(
            ("custom", "/builds/GE-Proton10-34", "GE-Proton10-34"),
            build_selections(runtimes()),
        )

    def test_the_bare_custom_entry_is_not_duplicated(self):
        bare = [entry for entry in build_selections(runtimes()) if entry[:2] == ("custom", "")]
        self.assertEqual(1, len(bare))
        self.assertEqual(CUSTOM_LABEL, bare[0][2])

    def test_custom_entry_comes_last(self):
        self.assertEqual(CUSTOM_LABEL, build_selections(runtimes())[-1][2])

    def test_no_choices_still_offers_global_and_custom(self):
        self.assertEqual(
            [("", "", GLOBAL_LABEL), ("custom", "", CUSTOM_LABEL)], build_selections([])
        )


class SelectionIndexTest(TestCase):
    def setUp(self):
        self.selections = build_selections(runtimes())

    def test_no_override_selects_the_global_entry(self):
        self.assertEqual(0, selection_index(self.selections, "", ""))

    def test_token_is_matched(self):
        index = selection_index(self.selections, "GE-Proton", "")
        self.assertEqual("GE-Proton", self.selections[index][0])

    def test_installed_build_is_matched_by_path(self):
        index = selection_index(self.selections, "custom", "/builds/GE-Proton10-34")
        self.assertEqual("/builds/GE-Proton10-34", self.selections[index][1])

    def test_unknown_path_falls_back_to_the_custom_entry(self):
        self.assertEqual(
            len(self.selections) - 1, selection_index(self.selections, "custom", "/elsewhere")
        )

    def test_unknown_token_falls_back_to_global(self):
        self.assertEqual(0, selection_index(self.selections, "mystery", ""))
