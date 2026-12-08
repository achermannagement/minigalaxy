import tempfile
import unittest
from pathlib import Path
from unittest import mock

from minigalaxy.constants import STARTUP_WINDOW_SECONDS
from minigalaxy.core.events import Error, EventBus, GameStateChanged
from minigalaxy.core.games import GameService
from minigalaxy.core.state import State
from minigalaxy.core.store import ApplicationStore
from minigalaxy.game import Game, InfoKey
from minigalaxy.launch_command import parse_variables
from minigalaxy.launcher import GameExit


class Config:
    def __init__(self):
        self.compat_runtime = "GE-Proton"
        self.compat_runtime_path = ""
        self.compat_game_id = "0"
        self.create_applications_file = False


class Frontend:
    def __init__(self):
        self.notifications = []

    def show_notification(self, message, *args, **kwargs):
        self.notifications.append(message)


class GameRuntimeTestBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

        self.bus = EventBus()
        self.addCleanup(self.bus.close)
        self.events = []
        for event_type in (Error, GameStateChanged):
            self.bus.subscribe(event_type, self.events.append)

        self.config = Config()
        self.frontend = Frontend()
        self.store = ApplicationStore()
        self.game = Game(name="Alpha", game_id=1)
        self.game.status_file_path = str(self.root / "alpha.json")
        self.store.set_games([self.game])
        self.store.update_game_state(1, state=State.INSTALLED)

        self.service = GameService(
            self.config, mock.MagicMock(), mock.MagicMock(), self.bus,
            self.store, frontend=self.frontend, compatibility=None,
        )


class GameExitReportingTest(GameRuntimeTestBase):
    def _exit(self, returncode, elapsed=5.0, output=()):
        self.service._on_game_exit(1, GameExit(returncode, elapsed, output))
        self.bus.wait_for_idle(timeout=5)
        return [event for event in self.events if isinstance(event, Error)]

    def test_early_nonzero_exit_raises_a_visible_error(self):
        errors = self._exit(5, elapsed=20.0, output=("page fault on read",))
        self.assertEqual(1, len(errors))
        self.assertIn("Alpha", errors[0].message)
        self.assertIn("code 5", errors[0].detail)
        self.assertIn("page fault on read", errors[0].detail)
        self.assertEqual(1, errors[0].game_id)

    def test_clean_exit_is_silent(self):
        self.assertEqual([], self._exit(0))
        self.assertEqual([], self.frontend.notifications)

    def test_late_nonzero_exit_only_notifies(self):
        errors = self._exit(2, elapsed=STARTUP_WINDOW_SECONDS + 60)
        self.assertEqual([], errors)
        self.assertEqual(1, len(self.frontend.notifications))

    def test_missing_output_is_tolerated(self):
        errors = self._exit(1, output=())
        self.assertEqual(1, len(errors))
        self.assertNotIn("Failure", errors[0].detail)

    def test_killed_by_a_signal_does_not_raise_an_alarm(self):
        errors = self._exit(-9, elapsed=30.0)
        self.assertEqual([], errors)
        self.assertEqual(1, len(self.frontend.notifications))

    def test_unknown_game_does_not_raise(self):
        self.service._on_game_exit(999, GameExit(1, 1.0))


class GameRuntimeOverrideTest(GameRuntimeTestBase):
    def test_override_is_stored_and_published(self):
        self.service.set_game_compat_runtime(1, "custom", "/builds/GE-Proton10-34")
        self.bus.wait_for_idle(timeout=5)

        self.assertEqual(
            ("custom", "/builds/GE-Proton10-34"), self.service.game_compat_runtime(1)
        )
        self.assertIn(GameStateChanged, [type(event) for event in self.events])

    def test_empty_values_clear_the_override(self):
        self.service.set_game_compat_runtime(1, "custom", "/builds/x")
        self.service.set_game_compat_runtime(1, "", "")

        self.assertEqual(("", ""), self.service.game_compat_runtime(1))
        self.assertEqual({}, {
            key: value for key, value in self.game.load_minigalaxy_info_json().items()
            if key in (InfoKey.COMPAT_RUNTIME.value, InfoKey.COMPAT_RUNTIME_PATH.value)
        })

    def test_unknown_runtime_is_rejected_before_writing(self):
        with self.assertRaises(RuntimeError):
            self.service.set_game_compat_runtime(1, "not-a-runtime")

        self.assertNotIn(InfoKey.COMPAT_RUNTIME.value, self.game.load_minigalaxy_info_json())

    def test_custom_without_a_path_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self.service.set_game_compat_runtime(1, "custom", "")

    def test_no_override_leaves_the_game_on_the_global_runtime(self):
        self.assertEqual(("", ""), self.service.game_compat_runtime(1))

    def test_desktop_entry_is_rewritten_when_enabled(self):
        self.config.create_applications_file = True
        with mock.patch("minigalaxy.installer.core.create_applications_file") as create:
            self.service.set_game_compat_runtime(1, "custom", "/builds/x")

        create.assert_called_once()
        self.assertTrue(create.call_args.kwargs["override"])

    def test_desktop_entry_is_left_alone_by_default(self):
        with mock.patch("minigalaxy.installer.core.create_applications_file") as create:
            self.service.set_game_compat_runtime(1, "custom", "/builds/x")

        create.assert_not_called()


class WrapperBypassSettingTest(GameRuntimeTestBase):
    def test_default_is_off(self):
        self.assertFalse(self.service.game_wrapper_bypass(1))

    def test_enabling_is_stored_and_published(self):
        self.service.set_game_wrapper_bypass(1, True)
        self.bus.wait_for_idle(timeout=5)

        self.assertTrue(self.service.game_wrapper_bypass(1))
        self.assertIn(GameStateChanged, [type(event) for event in self.events])

    def test_disabling_removes_the_key(self):
        self.service.set_game_wrapper_bypass(1, True)
        self.service.set_game_wrapper_bypass(1, False)

        self.assertFalse(self.service.game_wrapper_bypass(1))
        self.assertNotIn(InfoKey.BYPASS_DGVOODOO.value, self.game.load_minigalaxy_info_json())

    def test_it_does_not_disturb_the_runtime_override(self):
        self.service.set_game_compat_runtime(1, "custom", "/builds/x")
        self.service.set_game_wrapper_bypass(1, True)

        self.assertEqual(("custom", "/builds/x"), self.service.game_compat_runtime(1))


class GameVariablesSettingTest(GameRuntimeTestBase):
    def test_default_is_empty(self):
        self.assertEqual("", self.service.game_variables(1))

    def test_assignments_are_stored_and_published(self):
        self.service.set_game_variables(1, "__GL_ExtensionStringVersion=17700")
        self.bus.wait_for_idle(timeout=5)

        self.assertEqual("__GL_ExtensionStringVersion=17700", self.service.game_variables(1))
        self.assertIn(GameStateChanged, [type(event) for event in self.events])

    def test_several_assignments_survive_round_trip(self):
        self.service.set_game_variables(1, 'FOO=1 BAR="two words"')

        self.assertEqual(
            ["FOO=1", "BAR=two words"], parse_variables(self.service.game_variables(1))
        )

    def test_an_env_prefix_is_accepted(self):
        self.service.set_game_variables(1, "env FOO=1")

        self.assertEqual("env FOO=1", self.service.game_variables(1))

    def test_clearing_removes_the_key(self):
        self.service.set_game_variables(1, "FOO=1")
        self.service.set_game_variables(1, "  ")

        self.assertEqual("", self.service.game_variables(1))
        self.assertNotIn(InfoKey.VARIABLES.value, self.game.load_minigalaxy_info_json())

    def test_a_stray_word_is_rejected_before_it_is_stored(self):
        with self.assertRaises(RuntimeError):
            self.service.set_game_variables(1, "FOO=1 rm -rf /")

        self.assertEqual("", self.service.game_variables(1))

    def test_unbalanced_quotes_are_rejected(self):
        with self.assertRaises(RuntimeError):
            self.service.set_game_variables(1, 'FOO="unclosed')

        self.assertEqual("", self.service.game_variables(1))

    def test_it_does_not_disturb_the_runtime_override(self):
        self.service.set_game_compat_runtime(1, "custom", "/builds/x")
        self.service.set_game_variables(1, "FOO=1")

        self.assertEqual(("custom", "/builds/x"), self.service.game_compat_runtime(1))


if __name__ == "__main__":
    unittest.main()
