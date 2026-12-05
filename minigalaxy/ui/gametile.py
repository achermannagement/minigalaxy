"""Library tile: renders a GameView snapshot and dispatches core commands."""

from gettext import gettext as _

from minigalaxy.core.state import State
from minigalaxy.ui.gtk import load_builder

_ACTIONS = {
    State.DOWNLOADABLE: "download",
    State.INSTALLABLE: "install",
    State.UPDATABLE: "update",
    State.UPDATE_INSTALLABLE: "update",
    State.QUEUED: "cancel",
    State.DOWNLOADING: "cancel",
    State.INSTALLED: "launch",
}

_LABELS = {
    State.DOWNLOADABLE: _("Download"),
    State.INSTALLABLE: _("Install"),
    State.UPDATABLE: _("Update"),
    State.UPDATE_INSTALLABLE: _("Update"),
    State.QUEUED: _("Cancel download"),
    State.DOWNLOADING: _("Cancel download"),
    State.INSTALLED: _("Launch"),
    State.INSTALLING: _("Installing…"),
    State.UPDATING: _("Updating…"),
    State.UNINSTALLING: _("Uninstalling…"),
    State.VERIFYING: _("Verifying…"),
    State.NOTLAUNCHABLE: _("Not launchable"),
}


class GameTile:
    def __init__(self, view, dispatch):
        self._dispatch = dispatch
        self._game_id = view.game_id
        self._download_id = ""
        self._main_action = ""
        self.view = None
        builder = load_builder("gametile.ui")
        self.widget = builder.get_object("tile")
        self.name_label = builder.get_object("name_label")
        self.state_label = builder.get_object("state_label")
        self.dlcs_label = builder.get_object("dlcs_label")
        self.progress_bar = builder.get_object("progress_bar")
        self.main_button = builder.get_object("main_button")
        self.secondary_button = builder.get_object("secondary_button")
        self.options_button = builder.get_object("options_button")
        self.main_button.connect("clicked", self._on_main)
        self.secondary_button.connect("clicked", self._on_secondary)
        self.options_button.connect("clicked", self._on_options)
        self.render(view)

    def set_download_id(self, download_id: str) -> None:
        self._download_id = download_id

    def render(self, view) -> None:
        self.view = view
        self._game_id = view.game_id
        self.name_label.set_label(view.name)
        self.state_label.set_label(view.message or _LABELS.get(view.state, view.state.name))
        self.dlcs_label.set_label(_("DLC: {}").format(", ".join(view.dlcs)) if view.dlcs else "")
        self.progress_bar.set_fraction(min(max(view.progress, 0), 100) / 100)
        self._set_buttons(view)
        if view.hidden:
            self.widget.add_css_class("dim-label")
        else:
            self.widget.remove_css_class("dim-label")

    def _set_buttons(self, view) -> None:
        self._main_action = _ACTIONS.get(view.state, "")
        self.main_button.set_label(_LABELS.get(view.state, view.state.name))
        self.main_button.set_sensitive(bool(self._main_action))
        self.main_button.set_visible(view.state != State.NOTLAUNCHABLE)
        self.secondary_button.set_visible(view.state is State.INSTALLED)
        self.secondary_button.set_sensitive(view.state is State.INSTALLED)
        self.options_button.set_visible(view.installed)

    def _on_main(self, *_args) -> None:
        if self._main_action:
            self._dispatch(
                self._main_action, game_id=self._game_id, download_id=self._download_id
            )

    def _on_secondary(self, *_args) -> None:
        self._dispatch("uninstall", game_id=self._game_id)

    def _on_options(self, *_args) -> None:
        self._dispatch("game_options", game_id=self._game_id)
