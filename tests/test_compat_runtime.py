import os
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from minigalaxy.compat import runtime as runtime_module
from minigalaxy.compat.model import CompatError
from minigalaxy.compat.runtime import (
    CUSTOM,
    discover_installed_runtimes,
    resolve_runtime_for,
    runtime_choices,
)


class Config:
    def __init__(self, runtime="GE-Proton", runtime_path="", game_id="0"):
        self.compat_runtime = runtime
        self.compat_runtime_path = runtime_path
        self.compat_game_id = game_id


class Game:
    def __init__(self, runtime="", path=""):
        self._selection = (runtime, path)

    def runtime_override(self):
        return self._selection


class GameWithoutOverride:
    pass


class ResolveRuntimeForTest(TestCase):
    def test_global_runtime_is_used_without_a_game(self):
        self.assertEqual("GE-Proton", resolve_runtime_for(Config()).path)

    def test_game_without_the_helper_falls_back_to_the_global_runtime(self):
        self.assertEqual(
            "GE-Proton", resolve_runtime_for(Config(), GameWithoutOverride()).path
        )

    def test_game_without_an_override_falls_back_to_the_global_runtime(self):
        config = Config(runtime="Wine-GE")
        self.assertEqual("Wine-GE", resolve_runtime_for(config, Game()).path)

    def test_override_replaces_the_global_path_entirely(self):
        # A global custom path must not leak into a game that selected a runtime token,
        # otherwise picking "GE-Proton" per game would silently use the custom build.
        config = Config(runtime="GE-Proton", runtime_path="/opt/global-build")
        runtime = resolve_runtime_for(config, Game(runtime="GE-Proton"))

        self.assertEqual("GE-Proton", runtime.path)

    def test_override_selects_a_concrete_build_by_path(self):
        config = Config(runtime="GE-Proton")
        build = "/builds/GE-Proton10-34"
        runtime = resolve_runtime_for(config, Game(path=build))

        self.assertEqual(build, runtime.path)

    def test_override_path_only_defaults_to_custom(self):
        runtime = resolve_runtime_for(Config(), Game(path="/builds/x"))
        self.assertEqual(CUSTOM.key, runtime.key)

    def test_override_accepts_runtime_aliases(self):
        self.assertEqual("GE-Proton", resolve_runtime_for(Config(), Game(runtime="geproton")).key)

    def test_unknown_override_runtime_raises(self):
        with self.assertRaises(CompatError):
            resolve_runtime_for(Config(), Game(runtime="not-a-runtime"))

    def test_custom_override_without_a_path_raises(self):
        with self.assertRaises(CompatError):
            resolve_runtime_for(Config(), Game(runtime="custom"))

    def test_override_expands_the_home_directory(self):
        runtime = resolve_runtime_for(Config(), Game(path="~/builds/test"))
        self.assertEqual(str(Path("~/builds/test").expanduser()), runtime.path)

    def test_selection_is_read_without_lowercasing(self):
        # Paths are case sensitive, so they must survive the trip untouched.
        runtime = resolve_runtime_for(Config(), Game(path="/Builds/CaseSensitive"))
        self.assertEqual("/Builds/CaseSensitive", runtime.path)


class DiscoverInstalledRuntimesTest(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env_patch = mock.patch.dict(os.environ, {}, clear=False)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        os.environ.pop("STEAM_COMPAT_CLIENT_INSTALL_PATH", None)
        dirs_patch = mock.patch.object(
            runtime_module, "_DISCOVERY_DIRS", ((str(self.root), "test"),)
        )
        dirs_patch.start()
        self.addCleanup(dirs_patch.stop)

    def _make_build(self, name, marker="toolmanifest.vdf"):
        build = self.root / name
        build.mkdir()
        if marker:
            (build / marker).write_text("x")
        return build

    def test_finds_builds_with_a_tool_manifest(self):
        self._make_build("GE-Proton10-34")
        names = [runtime.name for runtime in discover_installed_runtimes()]
        self.assertEqual(["GE-Proton10-34"], names)

    def test_finds_builds_with_a_proton_executable(self):
        self._make_build("GE-Proton11-16-x86_64", marker="proton")
        names = [runtime.name for runtime in discover_installed_runtimes()]
        self.assertEqual(["GE-Proton11-16-x86_64"], names)

    def test_ignores_directories_without_a_marker(self):
        self._make_build("random-folder", marker=None)
        self.assertEqual([], discover_installed_runtimes())

    def test_ignores_plain_files(self):
        (self.root / "toolmanifest.vdf").write_text("x")
        self.assertEqual([], discover_installed_runtimes())

    def test_discovered_builds_use_the_custom_key(self):
        self._make_build("GE-Proton10-34")
        runtime = discover_installed_runtimes()[0]
        self.assertEqual(CUSTOM.key, runtime.key)
        self.assertTrue(runtime.path.endswith("GE-Proton10-34"))

    def test_results_are_sorted_case_insensitively(self):
        self._make_build("zeta-build")
        self._make_build("Alpha-build")
        names = [runtime.name for runtime in discover_installed_runtimes()]
        self.assertEqual(["Alpha-build", "zeta-build"], names)

    def test_missing_directory_is_tolerated(self):
        with mock.patch.object(
            runtime_module, "_DISCOVERY_DIRS", (("/definitely/not/here", "test"),)
        ):
            self.assertEqual([], discover_installed_runtimes())

    def test_wine_ge_builds_are_marked_as_wine(self):
        self._make_build("Wine-GE-Proton8-26")
        self.assertTrue(discover_installed_runtimes()[0].no_proton)


class RuntimeChoicesTest(TestCase):
    def test_tokens_come_before_installed_builds(self):
        discovered = runtime_module.CompatRuntime(key="custom", name="A", path="/a")
        with mock.patch.object(runtime_module, "discover_installed_runtimes", return_value=[discovered]):
            choices = runtime_choices()
        self.assertEqual(["GE-Proton", "Wine-GE", "custom", "custom"], [r.key for r in choices])
        self.assertEqual("A", choices[-1].name)


class RuntimeOverrideStorageTest(TestCase):
    def test_game_reports_no_override_when_the_file_is_absent(self):
        from minigalaxy.game import Game as RealGame

        with tempfile.TemporaryDirectory() as temp:
            with mock.patch("minigalaxy.paths.CONFIG_GAMES_DIR", temp):
                game = RealGame(name="Some Game")
                self.assertEqual(("", ""), game.runtime_override())

    def test_game_round_trips_the_override(self):
        from minigalaxy.game import Game as RealGame, InfoKey

        with tempfile.TemporaryDirectory() as temp:
            with mock.patch("minigalaxy.paths.CONFIG_GAMES_DIR", temp):
                game = RealGame(name="Some Game")
                game.status_file_path = str(Path(temp) / "Some Game.json")
                game.set_info(InfoKey.COMPAT_RUNTIME, "custom")
                game.set_info(InfoKey.COMPAT_RUNTIME_PATH, "/Builds/CaseSensitive")

                self.assertEqual(("custom", "/Builds/CaseSensitive"), game.runtime_override())

                game.set_info(InfoKey.COMPAT_RUNTIME, None)
                game.set_info(InfoKey.COMPAT_RUNTIME_PATH, None)
                self.assertEqual(("", ""), game.runtime_override())
