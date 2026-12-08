import http
import time
from unittest import TestCase
from unittest.mock import MagicMock, Mock

import requests

from minigalaxy import Platform
from minigalaxy.api import Api, ApiError, ApiUnavailable, NoDownloadLinkFound
from minigalaxy.game import Game


def create_installer(os_name, language, version="1.0", installer_id="installer"):
    return {
        "id": installer_id,
        "os": os_name,
        "language": language,
        "language_full": language,
        "version": version,
        "total_size": 1024,
        "files": [],
    }


def create_game_info():
    return {
        "downloads": {
            "installers": [
                create_installer(Platform.WINDOWS, "en", installer_id="windows-en"),
                create_installer("mac", "en", installer_id="mac-en"),
                create_installer(Platform.LINUX, "en", installer_id="linux-en"),
                create_installer(Platform.WINDOWS, "fr", installer_id="windows-fr"),
            ]
        }
    }


def create_gamesdb_response():
    def artwork(name):
        return {"url_format": f"https://images.gog.com/{name}{{formatter}}.{{ext}}"}

    return {
        "game": {
            "cover": artwork("cover"),
            "vertical_cover": artwork("vertical"),
            "background": artwork("background"),
            "summary": {"*": "Description"},
            "genres": [{"name": {"*": "Adventure", "en-US": "Adventure"}}],
        }
    }


class TestApiGog(TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.config = MagicMock()
        self.api = Api(self.config, self.session)
        self.api.active_token_expiration_time = time.time() + 10.0

    def test_get_login_url(self):
        expected = (
            "https://auth.gog.com/auth?client_id=46899977096215655"
            "&redirect_uri=https%3A%2F%2Fembed.gog.com%2Fon_login_success%3Forigin%3Dclient"
            "&response_type=code&layout=client2"
        )
        self.assertEqual(expected, self.api.get_login_url())

    def test_get_redirect_url(self):
        self.assertEqual("https://embed.gog.com/on_login_success?origin=client", self.api.get_redirect_url())

    def test_can_connect_success(self):
        self.assertTrue(self.api.can_connect())

    def test_can_connect_exception(self):
        self.session.get.side_effect = requests.exceptions.ConnectionError(Mock(status="Connection Error"))
        self.assertFalse(self.api.can_connect())

    def test_get_download_info_selects_windows_for_every_language(self):
        self.api.get_info = MagicMock(return_value=create_game_info())
        expected_ids = {"pl": "windows-en", "fr": "windows-fr", "en": "windows-en"}

        for language, installer_id in expected_ids.items():
            with self.subTest(language=language):
                self.config.lang = language
                self.assertEqual(installer_id, self.api.get_download_info(Game("Test Game"))["id"])

    def test_get_download_info_without_windows_installer_raises(self):
        self.api.get_info = MagicMock()
        self.api.get_info.return_value = {"downloads": {"installers": [
            create_installer(Platform.LINUX, "en", installer_id="linux")
        ]}}

        with self.assertRaises(NoDownloadLinkFound):
            self.api.get_download_info(Game("Linux Only"))

    def test_get_download_info_ignores_game_platform(self):
        self.config.lang = "en"
        self.api.get_info = MagicMock(return_value=create_game_info())

        download = self.api.get_download_info(Game("Test Game", platform=Platform.LINUX))

        self.assertEqual("windows-en", download["id"])

    def test_get_download_info_dlc(self):
        self.config.lang = "en"
        installers = create_game_info()["downloads"]["installers"]
        download = self.api.get_download_info(Game("Test Game"), dlc_installers=installers)
        self.assertEqual("windows-en", download["id"])

    def _mock_responses(self, responses):
        response = MagicMock()
        response.json.side_effect = lambda: responses.pop(0)
        response.status_code = http.HTTPStatus.OK
        self.session.get.return_value = response
        self.api.active_token = True

    def test_get_library_ok(self):
        responses = [
            {"totalPages": 1, "products": [{
                "id": 1, "title": "Windows Game", "image": "", "url": "/game/windows", "category": "Action"
            }]},
            [{"id": 1, "downloads": {"installers": [{"os": Platform.WINDOWS}]}}],
        ]
        self._mock_responses(responses)

        games, error, last_page = self.api.get_library_page(page=1)

        self.assertEqual(["Windows Game"], [game.name for game in games])
        self.assertEqual(Platform.WINDOWS, games[0].platform)
        self.assertEqual("", error)
        self.assertTrue(last_page)

    def test_get_library_hides_games_without_windows_installer(self):
        responses = [
            {"totalPages": 1, "products": [
                {"id": 11, "title": "Linux Only", "image": "", "url": "", "category": ""},
                {"id": 12, "title": "Windows Game", "image": "", "url": "", "category": ""},
            ]},
            [
                {"id": 11, "downloads": {"installers": [{"os": Platform.LINUX}]}},
                {"id": 12, "downloads": {"installers": [{"os": Platform.WINDOWS}]}},
            ],
        ]
        self._mock_responses(responses)

        games, _, _ = self.api.get_library_page(page=1)

        self.assertEqual(["Windows Game"], [game.name for game in games])

    def test_get_library_page_not_logged_in(self):
        self.api.active_token = False
        _, error, last_page = self.api.get_library_page(page=1)
        self.assertEqual("Couldn't connect to GOG servers", error)
        self.assertTrue(last_page)

    def test_parse_productlist_json_marks_every_game_windows(self):
        products = [
            {"id": 22, "title": "Pure Linux Game", "image": "", "category": ""},
            {"id": 32, "title": "Pure Windows Game", "image": "", "category": ""},
        ]
        games = []
        self.api._Api__parse_productlist_json(products, games)
        self.assertEqual([Platform.WINDOWS, Platform.WINDOWS], [game.platform for game in games])

    def test_get_version_uses_windows_installer(self):
        game = Game("Test Game", platform=Platform.LINUX)
        self.assertEqual("1.0", self.api.get_version(game, gameinfo=create_game_info()))

    def test_get_version_dlc_uses_windows_installer(self):
        game_info = create_game_info()
        game_info["expanded_dlcs"] = [{
            "title": "Test DLC",
            "downloads": {"installers": [create_installer(Platform.WINDOWS, "en", "1.2.3.4")]},
        }]
        self.assertEqual("1.2.3.4", self.api.get_version(Game("Test Game"), gameinfo=game_info, dlc_name="Test DLC"))

    def test_get_download_file_info(self):
        xml = """<file md5="8acedf66c0d2986e7dee9af912b7df4f" total_size="36717998">
    <chunk id="0" from="0" to="1" method="md5">abc</chunk>
</file>"""
        self.api._Api__request = MagicMock(return_value={"checksum": "url"})
        self.session.get.return_value.status_code = http.HTTPStatus.OK
        self.session.get.return_value.text = xml

        file_info = self.api.get_download_file_info("url")

        self.assertEqual("8acedf66c0d2986e7dee9af912b7df4f", file_info.md5)
        self.assertEqual(36717998, file_info.size)

    def test_get_download_file_info_handles_empty_response(self):
        self.api._Api__request = MagicMock(return_value={"checksum": "url"})
        self.session.get.return_value.status_code = http.HTTPStatus.OK
        self.session.get.return_value.text = ""

        file_info = self.api.get_download_file_info("url")

        self.assertEqual("", file_info.md5)
        self.assertEqual(0, file_info.size)

    def test_get_user_info_from_api(self):
        self.api._Api__request = MagicMock(return_value={"username": "test"})
        self.config.username = ""
        self.assertEqual("test", self.api.get_user_info())

    def test_get_user_info_from_config(self):
        self.api._Api__request = MagicMock(return_value={"username": "wrong"})
        self.config.username = "test"
        self.assertEqual("test", self.api.get_user_info())


class TestApiFailureHandling(TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.config = MagicMock()
        self.config.lang = "en"
        self.config.refresh_token = "stored-token"
        self.api = Api(self.config, self.session)
        self.api.active_token = True
        self.api.active_token_expiration_time = time.time() + 10.0

    def _fail_transport(self):
        self.session.get.side_effect = requests.exceptions.ConnectionError("no dns")

    def _trip_breaker(self):
        self._fail_transport()
        with self.assertLogs(level="ERROR"):
            self.api._Api__request("https://api.gog.com/products/1")

    def test_transport_failure_short_circuits_following_requests(self):
        self._trip_breaker()

        self.assertTrue(self.api.is_offline())
        self.session.get.reset_mock()
        self.assertEqual({}, self.api._Api__request("https://api.gog.com/products/2"))
        self.session.get.assert_not_called()

    def test_requests_resume_once_the_backoff_elapsed(self):
        self._trip_breaker()
        self.api._Api__unreachable_until = 0.0
        self.assertFalse(self.api.is_offline())
        self.session.get.reset_mock()

        self.session.get.side_effect = None
        self.session.get.return_value.status_code = http.HTTPStatus.OK
        self.session.get.return_value.json.return_value = {"totalPages": 1}

        self.assertEqual({"totalPages": 1}, self.api._Api__request("url"))
        self.session.get.assert_called_once()

    def test_http_error_status_is_reported_as_a_warning(self):
        self.session.get.return_value.status_code = http.HTTPStatus.NOT_FOUND

        with self.assertLogs(level="WARNING") as captured:
            self.assertEqual({}, self.api._Api__request("url"))

        self.assertIn("404", "\n".join(captured.output))
        self.assertFalse(self.api.is_offline())

    def test_can_connect_clears_the_backoff(self):
        self.api._Api__unreachable_until = time.monotonic() + 60

        self.assertTrue(self.api.can_connect())

        self.assertFalse(self.api.is_offline())

    def test_get_info_raises_api_unavailable_while_offline(self):
        self._trip_breaker()
        game = Game("Test Game", game_id=1)

        with self.assertRaises(ApiUnavailable):
            self.api.get_info(game)

        self.assertIsNone(game.product_info)

    def test_get_info_raises_api_error_on_an_unexpected_payload(self):
        self.api._Api__request = MagicMock(return_value={})
        game = Game("Test Game", game_id=1)

        with self.assertRaises(ApiError) as caught:
            self.api.get_info(game)

        self.assertNotIsInstance(caught.exception, ApiUnavailable)
        self.assertIn("Unexpected response", str(caught.exception))
        self.assertIsNone(game.product_info)

    def test_get_download_info_raises_instead_of_key_error(self):
        self.api._Api__request = MagicMock(return_value={})

        with self.assertRaises(ApiError) as caught:
            self.api.get_download_info(Game("Test Game", game_id=1))

        self.assertNotIsInstance(caught.exception, NoDownloadLinkFound)

    def test_no_download_link_found_is_a_normal_exception(self):
        self.assertIsInstance(NoDownloadLinkFound("no installer"), Exception)

    def test_checksum_failure_logs_a_single_warning(self):
        self.api._Api__request = MagicMock(return_value={})

        with self.assertLogs(level="WARNING") as captured:
            file_info = self.api.get_download_file_info("url")

        messages = "\n".join(captured.output)
        self.assertIn("Couldn't retrieve checksum data", messages)
        self.assertNotIn("Couldn't find md5", messages)
        self.assertNotIn("Couldn't find file size", messages)
        self.assertEqual("", file_info.md5)
        self.assertEqual(0, file_info.size)

    def test_unreachable_token_refresh_keeps_the_stored_token(self):
        self.api.active_token_expiration_time = 0.0
        self._fail_transport()

        with self.assertLogs(level="ERROR"):
            self.assertEqual({}, self.api._Api__request("url"))

        self.assertEqual("stored-token", self.config.refresh_token)
        self.assertTrue(self.api.is_offline())

    def test_refresh_response_without_a_token_keeps_the_stored_token(self):
        self.api.active_token_expiration_time = 0.0
        self.session.get.return_value.json.return_value = {"error": "invalid_grant"}

        with self.assertLogs(level="ERROR"):
            self.assertEqual({}, self.api._Api__request("url"))

        self.assertEqual("stored-token", self.config.refresh_token)


class TestApiGamesDb(TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.config = MagicMock()
        self.api = Api(self.config, self.session)

    def test_get_gamesdb_info(self):
        self.api._Api__request_gamesdb = MagicMock(return_value={})
        expected = {"cover": "", "vertical_cover": "", "background": "", "genre": {}, "summary": {}}
        self.assertEqual(expected, self.api.get_gamesdb_info(Game("Test Game")))

    def test_get_gamesdb_info_with_artwork_and_genre(self):
        self.api._Api__request_gamesdb = MagicMock(return_value=create_gamesdb_response())
        info = self.api.get_gamesdb_info(Game("Test Game"))
        self.assertEqual("https://images.gog.com/cover.png", info["cover"])
        self.assertEqual("https://images.gog.com/background.png", info["background"])
        self.assertEqual({"*": "Adventure", "en-US": "Adventure"}, info["genre"])

    def test_get_gamesdb_info_without_genres(self):
        response = create_gamesdb_response()
        response["game"]["genres"] = []
        self.api._Api__request_gamesdb = MagicMock(return_value=response)
        self.assertEqual({}, self.api.get_gamesdb_info(Game("Test Game"))["genre"])
