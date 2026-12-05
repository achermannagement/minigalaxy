"""Active download row: renders a DownloadView snapshot."""

from gettext import gettext as _

from minigalaxy.ui.gtk import load_builder


_STATE_LABELS = {
    "active": _("Downloading…"),
    "queued": _("Queued"),
    "completed": _("Completed"),
    "canceled": _("Canceled"),
    "failed": _("Download failed"),
    "stopped": _("Stopped"),
    "paused": _("Paused"),
}


class DownloadRow:
    def __init__(self, view, dispatch):
        self._dispatch = dispatch
        self._game_id = view.game_id
        self._download_id = view.download_id
        self.view = None
        builder = load_builder("download_row.ui")
        self.widget = builder.get_object("download_row")
        self.name_label = builder.get_object("name_label")
        self.progress_bar = builder.get_object("progress_bar")
        self.state_label = builder.get_object("state_label")
        builder.get_object("cancel_button").connect("clicked", self._on_cancel)
        self.render(view)

    def render(self, view) -> None:
        self.view = view
        self._game_id = view.game_id
        self._download_id = view.download_id
        self.name_label.set_label(view.name or _("Download"))
        message = view.error or _STATE_LABELS.get(view.state, view.state)
        self.state_label.set_label(message)
        self.progress_bar.set_fraction(min(max(view.progress, 0), 100) / 100)
        if view.state == "failed":
            self.widget.add_css_class("error")
        else:
            self.widget.remove_css_class("error")

    def _on_cancel(self, *_args) -> None:
        self._dispatch("cancel", game_id=self._game_id, download_id=self._download_id)
