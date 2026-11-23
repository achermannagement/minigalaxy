"""Authentication flows owned by the core."""

from __future__ import annotations

import logging

from minigalaxy.core import _compat
from minigalaxy.core.events import Error, EventBus, LoginCompleted, LoginRequired
from minigalaxy.core.presentation import AuthInfo, AuthStatus
from minigalaxy.core.store import ApplicationStore

LOGGER = logging.getLogger(__name__)


class AuthService:
    def __init__(self, config, api, event_bus: EventBus, store: ApplicationStore, frontend=None) -> None:
        self.config = config
        self.api = api
        self.events = event_bus
        self.store = store
        self.frontend = frontend

    def login(self, code: str | None = None) -> bool:
        self.store.set_auth(AuthInfo(AuthStatus.AUTHENTICATING))
        try:
            if not _compat.check_connectivity(self.api):
                LOGGER.info("GOG is not reachable; starting offline")
                self.store.set_offline(True)
                self.store.set_auth(AuthInfo(AuthStatus.OFFLINE))
                self.events.publish(LoginCompleted(success=False))
                return False

            self.store.set_offline(False)
            token = self._acquire_token(code)
            if not token:
                message = "GOG authentication failed"
                self.store.set_auth(AuthInfo(AuthStatus.SIGNED_OUT))
                self.events.publish(Error(message))
                self.events.publish(LoginCompleted(success=False))
                return False

            self.config.refresh_token = token
            try:
                username = _compat.get_user_info(self.api)
            except Exception:
                LOGGER.warning("Could not read user name", exc_info=True)
                username = getattr(self.config, "username", "")
            self.config.username = username
            self.store.set_auth(AuthInfo(AuthStatus.SIGNED_IN, username))
            self.events.publish(LoginCompleted(username, success=True))
            return True
        except Exception as error:
            LOGGER.warning("Login failed", exc_info=True)
            self.store.set_auth(AuthInfo(AuthStatus.SIGNED_OUT))
            self.events.publish(Error("Login failed", str(error)))
            self.events.publish(LoginCompleted(success=False))
            return False

    def _acquire_token(self, code: str | None) -> str:
        if code:
            return _compat.authenticate(self.api, login_code=code)
        if getattr(self.config, "stay_logged_in", True):
            token = _compat.authenticate(
                self.api, refresh_token=getattr(self.config, "refresh_token", "")
            )
            if token:
                return token
        else:
            self.config.username = ""
            self.config.refresh_token = ""

        auth_url = _compat.get_login_url(self.api)
        redirect_url = _compat.get_redirect_url(self.api)
        self.events.publish(LoginRequired(auth_url, redirect_url))
        if self.frontend is None:
            return ""
        login_code = self.frontend.request_login(auth_url, redirect_url)
        if not login_code:
            return ""
        return _compat.authenticate(self.api, login_code=login_code)

    def logout(self) -> None:
        self.config.username = ""
        self.config.refresh_token = ""
        self.store.set_auth(AuthInfo(AuthStatus.SIGNED_OUT))
