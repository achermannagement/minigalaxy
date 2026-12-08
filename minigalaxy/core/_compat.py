"""Small adapters for API and compatibility-service method variants.

The core services talk to these helpers so the same code works with the
current 1.x API objects and the modernized interfaces supplied by parallel
work.
"""

from __future__ import annotations

import inspect
from typing import Callable

from minigalaxy import Platform


def call_supported(function: Callable, **kwargs):
    """Call *function* with only the keyword arguments it accepts."""
    try:
        parameters = inspect.signature(function).parameters
    except (TypeError, ValueError):
        return function(**kwargs)
    if any(parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()):
        return function(**kwargs)
    accepted = {name: value for name, value in kwargs.items() if name in parameters}
    return function(**accepted)


def check_connectivity(api) -> bool:
    method = getattr(api, "check_connectivity", None) or getattr(api, "can_connect", None)
    if method is None:
        return False
    return bool(method())


def is_offline(api) -> bool:
    """True while the API is short-circuiting requests after a transport failure."""
    method = getattr(api, "is_offline", None)
    return bool(method()) if method else False


def authenticate(api, **kwargs) -> str:
    return call_supported(api.authenticate, **kwargs)


def get_login_url(api) -> str:
    return api.get_login_url()


def get_redirect_url(api) -> str:
    method = getattr(api, "get_redirect_url", None)
    return method() if method else ""


def get_library_page(api, page: int):
    return api.get_library_page(page=page)


def get_owned_products_ids(api) -> list:
    method = getattr(api, "get_owned_products_ids", None)
    if method is None:
        return []
    return list(method() or [])


def get_user_info(api) -> str:
    return api.get_user_info()


def get_info(api, game) -> dict:
    return api.get_info(game) or {}


def get_dlc_info(api, game, dlc_id):
    method = getattr(api, "get_dlc_info", None)
    if method is None:
        for dlc in get_info(api, game).get("expanded_dlcs", []):
            if dlc.get("id") == dlc_id:
                return dlc
        return None
    return method(game, dlc_id)


def get_download_info(api, game, dlc_title: str = "", lang: str = ""):
    method = api.get_download_info
    try:
        parameters = inspect.signature(method).parameters
    except (TypeError, ValueError):
        parameters = {}
    if "dlc_title" in parameters:
        return call_supported(method, game=game, dlc_title=dlc_title, lang=lang)
    installers = ""
    if dlc_title:
        dlc = get_dlc_info(api, game, dlc_title) or {}
        installers = (dlc.get("downloads") or {}).get("installers", "")
    return call_supported(
        method,
        game=game,
        operating_system=Platform.WINDOWS,
        dlc_installers=installers,
        lang=lang,
    )


def get_version(api, game, dlc_title: str = "", gameinfo: dict | None = None) -> str:
    method = api.get_version
    try:
        parameters = inspect.signature(method).parameters
    except (TypeError, ValueError):
        parameters = {}
    if "dlc_title" in parameters:
        return call_supported(method, game=game, dlc_title=dlc_title, gameinfo=gameinfo) or "0"
    return call_supported(method, game=game, dlc_name=dlc_title, gameinfo=gameinfo) or "0"


def discover_compatibility(config=None):
    """Import the compatibility service only when it is actually needed."""
    try:
        from minigalaxy.compat.service import CompatibilityService
    except ImportError:
        return None
    try:
        return CompatibilityService(config)
    except TypeError:
        return CompatibilityService()


def call_compat(service, method: str, **kwargs):
    target = getattr(service, method, None)
    if target is None:
        return None
    return call_supported(target, **kwargs)
