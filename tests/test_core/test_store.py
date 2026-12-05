import unittest
from unittest.mock import MagicMock

from minigalaxy.game import Game
from minigalaxy.core.library import matches_filters
from minigalaxy.core.presentation import AuthInfo, AuthStatus, Filters
from minigalaxy.core.state import GameState, State
from minigalaxy.core.store import ApplicationStore, game_key


class TestApplicationStore(unittest.TestCase):
    def setUp(self):
        self.store = ApplicationStore()

    def test_snapshot_is_replayable_and_immutable(self):
        self.store.set_games([Game("Alpha", game_id=1), Game("Beta", game_id=2)])
        snapshot = self.store.snapshot()
        self.assertEqual(("Alpha", "Beta"), tuple(view.name for view in snapshot.games))
        self.assertEqual(Filters(), snapshot.filters)
        with self.assertRaises(Exception):
            snapshot.games[0].name = "changed"
        self.store.upsert_game(Game("Gamma", game_id=3))
        self.assertEqual(2, len(snapshot.games))
        self.assertEqual(3, len(self.store.snapshot().games))

    def test_game_state_is_keyed_by_game_id(self):
        self.store.set_games([Game("Alpha", game_id=1)])
        state = GameState(game_id=1, state=State.INSTALLING, progress=45)
        self.store.set_game_state(state)
        self.assertIs(state, self.store.get_game_state(1))
        updated = self.store.update_game_state(1, progress=90)
        self.assertEqual(90, updated.progress)
        self.assertEqual(State.INSTALLING, self.store.snapshot().games[0].state)
        self.assertEqual(90, self.store.snapshot().games[0].progress)

    def test_filters_auth_and_downloads_are_in_snapshot(self):
        self.store.set_filters(search="alpha", installed_only=True, categories=("RPG",))
        self.store.set_auth(AuthInfo(AuthStatus.SIGNED_IN, "tester"))
        self.store.set_offline(True)
        download = MagicMock()
        download.save_location = "/tmp/game.exe"
        download.filename.return_value = "game.exe"
        download.current_progress = 42
        download.game = Game("Alpha", game_id=1)
        download.error = ""
        download.terminal_state = None
        download.cancel_reason = None
        rows = [download]
        self.store.set_downloads_provider(lambda: rows)
        snapshot = self.store.snapshot()
        self.assertEqual("alpha", snapshot.filters.search)
        self.assertEqual("tester", snapshot.auth.username)
        self.assertTrue(snapshot.offline)
        self.assertEqual(42, snapshot.downloads[0].progress)
        self.assertEqual(1, snapshot.downloads[0].game_id)
        # downloads are read from the provider at snapshot time, never mirrored
        rows.clear()
        self.assertEqual((), self.store.snapshot().downloads)

    def test_matches_filters(self):
        self.store.set_games([Game("Alpha", game_id=1, category="RPG"), Game("Beta", game_id=2)])
        alpha = next(v for v in self.store.snapshot().games if v.name == "Alpha")
        self.assertTrue(matches_filters(alpha, Filters()))
        self.assertFalse(matches_filters(alpha, Filters(search="beta")))
        self.assertFalse(matches_filters(alpha, Filters(categories=("Action",))))
        self.assertFalse(matches_filters(alpha, Filters(installed_only=True)))

    def test_key_for_games_without_id_is_stable(self):
        self.assertEqual(game_key(Game("Local")), game_key(Game("Local")))
        self.assertNotEqual(game_key(Game("Local")), game_key(Game("Other")))


if __name__ == "__main__":
    unittest.main()
