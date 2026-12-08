import http
import logging
import time
from urllib.parse import urlencode
import requests
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

from requests import Session

from minigalaxy import Platform
from minigalaxy.config import Config
from minigalaxy.constants import (
    API_CONNECT_TIMEOUT,
    API_OFFLINE_BACKOFF_SECONDS,
    API_READ_TIMEOUT,
    IGNORE_GAME_IDS,
)
from minigalaxy.file_info import FileInfo
from minigalaxy.game import Game


API_TIMEOUT = (API_CONNECT_TIMEOUT, API_READ_TIMEOUT)


class ApiError(Exception):
    """The request reached GOG but the answer could not be used."""


class ApiUnavailable(ApiError):
    """GOG could not be reached at all."""


class NoDownloadLinkFound(ApiError):
    pass


class Api:
    PRODUCTS_API = "https://api.gog.com/products"

    def __init__(self, config: Config, session: Session):
        self.config = config
        self.session = session
        self.login_success_url = "https://embed.gog.com/on_login_success"
        self.redirect_uri = "https://embed.gog.com/on_login_success?origin=client"
        self.client_id = "46899977096215655"
        self.client_secret = "9d85c43b1482497dbbce61f6e4aa173a433796eeae2ca8c5f6129f2dc4de46d9"
        self.active_token = False
        self.active_token_expiration_time = time.time()
        self.__unreachable_until = 0.0
        self.conn_check_thpool = ThreadPoolExecutor(max_workers=2)

    def is_offline(self) -> bool:
        """True while transport failures are being short-circuited."""
        return time.monotonic() < self.__unreachable_until

    def __record_unreachable(self, url: str) -> None:
        first_failure = not self.is_offline()
        self.__unreachable_until = time.monotonic() + API_OFFLINE_BACKOFF_SECONDS
        if first_failure:
            logging.error("GOG is not reachable, skipping further metadata requests for %s "
                          "seconds. Last request: %s",
                          API_OFFLINE_BACKOFF_SECONDS, url, exc_info=1)

    def __payload_error(self, action: str) -> ApiError:
        if self.is_offline():
            return ApiUnavailable("GOG is not reachable")
        return ApiError("Unexpected response from GOG ({})".format(action))

    # use a method to authenticate, based on the information we have
    # Returns an empty string if no information was entered
    def authenticate(self, login_code: str = None, refresh_token: str = None) -> str:
        if refresh_token:
            return self.__refresh_token(refresh_token)
        elif login_code:
            return self.__get_token(login_code)
        else:
            return ''

    # Get a new token with the refresh token received when authenticating the last time
    def __refresh_token(self, refresh_token: str) -> str:
        params = {
            'client_id': self.client_id,
            'client_secret': self.client_secret,
            'grant_type': 'refresh_token',
            'refresh_token': refresh_token,
        }
        response_token = self.__get_refresh_token(params)
        return response_token

    # Get a token based on the code returned by the login screen
    def __get_token(self, login_code: str) -> str:
        params = {
            'client_id': self.client_id,
            'client_secret': self.client_secret,
            'grant_type': 'authorization_code',
            'code': login_code,
            'redirect_uri': self.redirect_uri,
        }
        response_token = self.__get_refresh_token(params)
        return response_token

    def __get_refresh_token(self, params: dict) -> str:
        request_url = "https://auth.gog.com/token"
        response = self.session.get(request_url, params=params, timeout=API_TIMEOUT)
        response_params = response.json()
        if "access_token" in response_params and "expires_in" in response_params and "refresh_token" in response_params:
            self.active_token = response_params["access_token"]
            expires_in = response_params["expires_in"]
            self.active_token_expiration_time = time.time() + int(expires_in)
            refresh_token = response_params["refresh_token"]
        else:
            refresh_token = ""
        return refresh_token

    def get_library_page(self, page: int):
        err_msg = ""
        games = []
        if not self.active_token:
            return [], "Couldn't connect to GOG servers", True

        url = "https://embed.gog.com/account/getFilteredProducts"

        params = {
            'mediaType': 1,  # 1 means game
            'page': page,
        }
        response = self.__request(url, params=params)
        if "totalPages" not in response:
            err_msg = "Couldn't load game library"
            return games, err_msg, True
        total_pages = response["totalPages"]

        self.__parse_productlist_json(response["products"], games)

        games = self.__filter_games_with_valid_platforms(games)

        return games, err_msg, page == total_pages

    def __parse_productlist_json(self, product_list, game_list):
        for product in product_list:
            if product["id"] in IGNORE_GAME_IDS:
                continue

            if not product.get("url", None):
                logging.warning("%s (%s) has no store page url", product["title"], product['id'])

            game = Game(name=product["title"], url=product.get("url", None), game_id=product["id"],
                        image_url=product["image"], platform=Platform.WINDOWS, category=product.get("category", None))
            game_list.append(game)

    def __filter_games_with_valid_platforms(self, games):
        """Keep only games which can be installed with a Windows installer through UMU."""
        visible_games = []
        games_to_check = []

        for game in games:
            # Installed native Linux games are kept so the library can show them as unsupported;
            # the compatibility service prevents them from being launched.
            if game.is_installed():
                visible_games.append(game)
            else:
                games_to_check.append(game)

        while games_to_check:
            chunk = {}
            for game in games_to_check[:50]:
                chunk[game.id] = game
            games_to_check = games_to_check[50:]

            id_query = ','.join(str(game_id) for game_id in chunk)
            request_url = "{}?expand=downloads,expanded_dlcs&ids={}".format(self.PRODUCTS_API, id_query)
            product_infos = self.__request(request_url)
            if not product_infos or len(product_infos) < len(chunk):
                logging.warning("The current batch of product infos does not contain all requested games.")

            self.__update_games_with_windows_installer(visible_games, product_infos, chunk)
        return visible_games

    def __update_games_with_windows_installer(self, visible_games: list, product_infos: list, game_dict: dict):
        for product in product_infos:
            game = game_dict.get(product.get('id'))
            if game is None:
                continue
            if not self.__has_windows_installer(product):
                logging.warning("%s has no Windows installer - skip", product.get("title", game.name))
                continue
            visible_games.append(game)
            game.platform = Platform.WINDOWS
            game.product_info = product

    @staticmethod
    def __has_windows_installer(product: dict) -> bool:
        installers = product.get("downloads", {}).get("installers", [])
        return any(installer.get("os") == Platform.WINDOWS for installer in installers)

    def get_owned_products_ids(self):
        if not self.active_token:
            return
        url2 = "https://embed.gog.com/user/data/games"
        response2 = self.__request(url2)
        if "owned" in response2:
            return response2["owned"]

        logging.error("Could not load owned games")
        return []

    # Generate the URL for the login page for GOG
    def get_login_url(self) -> str:
        params = {
            'client_id': self.client_id,
            'redirect_uri': self.redirect_uri,
            'response_type': 'code',
            'layout': 'client2',
        }
        return "https://auth.gog.com/auth?" + urlencode(params)

    def get_redirect_url(self) -> str:
        return self.redirect_uri

    # Get Extrainfo about a game
    def get_info(self, game: Game) -> dict:
        if game.product_info and game.product_info_age < 60:
            logging.debug("Reusing cached result for api.get_info(%s)", game.name)
            return game.product_info

        request_url = "{}/{}?locale=en-US&expand=downloads,expanded_dlcs".format(self.PRODUCTS_API, str(game.id))
        response = self.__request(request_url)
        if not response:
            raise self.__payload_error("store page for {}".format(game.name))
        game.product_info = response
        return response

    def get_dlc_info(self, game: Game, dlc_id):
        full_info = self.get_info(game)
        dlc_infos = full_info.get("expanded_dlcs", [])
        for dlc in dlc_infos:
            if dlc.get('id', -1) == dlc_id:
                return dlc

    # This returns a unique download url and a link to the checksum of the download.
    # Only Windows installers are ever selected; other platforms are not supported.
    def get_download_info(self, game: Game, dlc_installers="", dlc_id="") -> dict:
        if dlc_installers:
            installers = dlc_installers
        elif dlc_id:
            dlc = self.get_dlc_info(game, dlc_id)
            if dlc is None:
                raise ApiError("Could not find DLC {} for {}".format(dlc_id, game.name))
            installers = self.__downloads_installers(dlc, game)
        else:
            installers = self.__downloads_installers(self.get_info(game), game)
        possible_downloads = [
            installer for installer in installers
            if installer.get("os") == Platform.WINDOWS
        ]
        if not possible_downloads:
            raise NoDownloadLinkFound("Error: {} with id {} couldn't be installed".format(game.name, game.id))

        download_info = possible_downloads[-1]
        for installer in possible_downloads:
            if installer.get('language') == self.config.lang:
                download_info = installer
                break
            if installer.get('language') == "en":
                download_info = installer

        # Return last entry in possible_downloads. This will either be English or the first language in the list
        # This is just a backup, if the preferred language has been found, this part won't execute
        return download_info

    def __downloads_installers(self, product_info: dict, game: Game) -> list:
        downloads = product_info.get("downloads")
        if not isinstance(downloads, dict) or "installers" not in downloads:
            raise self.__payload_error("download links for {}".format(game.name))
        return downloads["installers"] or []

    def get_real_download_link(self, url):
        link = self.__request(url).get("downlink")
        if not link:
            raise self.__payload_error("download link of {}".format(url))
        return link

    def get_download_file_info(self, url):
        """
        Returns some information about a downloadable file based on an XML file offered by GOG
        :param url: Url to get download and checksum links from the API
        :return: a FileInfo object with md5 set to the md5 or and empty string and size set to the file size or 0
        """
        file_info = FileInfo(md5="", size=0)
        checksum_url = self.__request(url).get("checksum")
        if not checksum_url:
            logging.warning("Couldn't retrieve checksum data for %s. The download cannot be "
                            "verified, so no size or md5 is recorded.", url)
            return file_info

        xml_data = self.__get_xml_checksum(checksum_url)
        if xml_data.get("md5"):
            file_info.md5 = xml_data["md5"]
        else:
            logging.warning("Couldn't find md5 in xml checksum data")

        if xml_data.get("total_size"):
            try:
                file_info.size = int(xml_data["total_size"])
            except ValueError:
                logging.warning("Couldn't parse the file size in xml checksum data: %s",
                                xml_data["total_size"])
        else:
            logging.warning("Couldn't find file size in xml checksum data")

        return file_info

    def __get_xml_checksum(self, url):
        result = {}
        try:
            response = self.session.get(url, timeout=API_TIMEOUT)
            if response.status_code == http.HTTPStatus.OK and len(response.text) > 0:
                response_object = ET.fromstring(response.text)
                if response_object is not None and response_object.attrib:
                    result = response_object.attrib
            else:
                logging.error("Couldn't read xml data. Response with code %s received with the following content: %s",
                              response.status_code, response.text, exc_info=1)
        except (requests.exceptions.RequestException, ET.ParseError):
            logging.error("Couldn't read xml data", exc_info=1)
        return result

    def get_user_info(self) -> str:
        username = self.config.username
        if not username:
            url = "https://embed.gog.com/userData.json"
            response = self.__request(url)
            if isinstance(response, dict) and response.get("username"):
                username = response["username"]
                self.config.username = username
        return username

    def get_version(self, game: Game, gameinfo=None, dlc_name="") -> str:
        if gameinfo is None:
            gameinfo = self.get_info(game)
        version = "0"
        if dlc_name:
            installers = []
            for dlc in gameinfo.get("expanded_dlcs", []):
                if dlc.get("title") == dlc_name:
                    installers = (dlc.get("downloads") or {}).get("installers") or []
                    break
        else:
            installers = (gameinfo.get("downloads") or {}).get("installers") or []
        for installer in installers:
            if installer.get("os") == Platform.WINDOWS:
                version = installer.get("version", "0")
                break
        return version

    def can_connect(self) -> bool:
        urls = [
            "https://embed.gog.com",
            "https://auth.gog.com",
        ]
        threads = []

        def make_request(url_to_check: str):
            try:
                self.session.get(url_to_check, timeout=5)
                return True
            except requests.exceptions.RequestException:
                return False

        for url in urls:
            threads.append(self.conn_check_thpool.submit(make_request, url))

        results = []
        for thread in as_completed(threads):
            if thread.cancelled():
                return False
            results += [thread.result()]
        reachable = all(results)
        if reachable:
            self.__unreachable_until = 0.0
        return reachable

    def __refresh_stored_token(self, url: str) -> str | None:
        """Return a fresh refresh token, or None when GOG cannot supply one."""
        try:
            token = self.__refresh_token(self.config.refresh_token)
        except requests.exceptions.RequestException:
            self.__record_unreachable(url)
            return None
        if not token:
            logging.error("GOG did not return a refresh token; keeping the stored one")
            return None
        return token

    # Make a request with the active token
    def __request(self, url: str = None, params: dict = None) -> dict:
        """Return the JSON body of a request, or {} when GOG cannot be asked right now.

        Transport failures are logged once and then short-circuited for
        API_OFFLINE_BACKOFF_SECONDS, so a batch of callers cannot each retry a dead
        network. Callers that need a payload turn the empty result into an ApiError.
        """
        if self.is_offline():
            logging.debug("Skipping request while GOG is unreachable: %s", url)
            return {}

        # Refresh the token if needed
        if self.active_token_expiration_time < time.time():
            logging.debug("Refreshing token")
            token = self.__refresh_stored_token(url)
            if token is None:
                return {}
            self.config.refresh_token = token

        # Make the request
        headers = {
            'Authorization': "Bearer {}".format(str(self.active_token)),
        }
        result = {}
        try:
            response = self.session.get(url, headers=headers, params=params, timeout=API_TIMEOUT)
            logging.debug("Request %s, return code %s, response body %s", url, response.status_code, response.text)
            status_code = response.status_code
        except requests.exceptions.RequestException:
            self.__record_unreachable(url)
            return result

        self.__unreachable_until = 0.0
        if status_code < 300:
            try:
                result = response.json()
            except ValueError:
                logging.error("GOG returned a body that is not JSON. Request: %s", url, exc_info=1)
        else:
            logging.warning("GOG returned HTTP %s. Request: %s", status_code, url)
        return result

    def __request_gamesdb(self, game: Game):
        request_url = "https://gamesdb.gog.com/platforms/gog/external_releases/{}".format(game.id)
        try:
            response = self.session.get(request_url, timeout=API_TIMEOUT)
            response_dict = response.json()
        except (requests.exceptions.RequestException, ValueError):
            logging.error("Error retrieving game info for gamesdb", exc_info=1)
            response_dict = {}
        return response_dict

    def get_gamesdb_info(self, game: Game) -> dict:
        gamesdb_dict = {"cover": "", "vertical_cover": "", "background": ""}
        response_json = self.__request_gamesdb(game)
        if "game" in response_json:
            for gamesdb_key in gamesdb_dict:
                if gamesdb_key in response_json['game']:
                    gamesdb_dict[gamesdb_key] = response_json["game"][gamesdb_key]["url_format"].replace(
                        '{formatter}.{ext}', '.png')
            gamesdb_dict["summary"] = {}
            for summary_key in response_json["game"]["summary"]:
                gamesdb_dict["summary"][summary_key] = response_json["game"]["summary"][summary_key]
            gamesdb_dict["genre"] = {}
            if len(response_json["game"]["genres"]) > 0:
                for genre in response_json["game"]["genres"]:
                    for genre_key, genre_value in genre["name"].items():
                        if genre_key in gamesdb_dict["genre"] and len(gamesdb_dict["genre"][genre_key]) > 0:
                            gamesdb_dict["genre"][genre_key] += ', '
                        else:
                            gamesdb_dict["genre"][genre_key] = ''
                        gamesdb_dict["genre"][genre_key] += genre["name"][genre_key]
        else:
            gamesdb_dict["summary"] = {}
            gamesdb_dict["genre"] = {}
        return gamesdb_dict
