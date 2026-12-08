"""Per-game compatibility options: pick a runtime for a single game."""

from gettext import gettext as _

from minigalaxy.compat.selection import (
    CUSTOM_KEY,
    CUSTOM_LABEL,
    GLOBAL_LABEL,
    build_selections,
    selection_index,
)
from minigalaxy.ui.gtk import Adw, Gtk, load_builder

__all__ = [
    "CUSTOM_KEY",
    "CUSTOM_LABEL",
    "GLOBAL_LABEL",
    "GameOptionsDialog",
    "build_selections",
    "selection_index",
]


class GameOptionsDialog:
    def __init__(self, dispatch, game_id, game_name, choices, current, bypass=False, variables=""):
        self._dispatch = dispatch
        self._game_id = game_id
        self._loading = True
        self._initial_variables = (variables or "").strip()
        self._selections = build_selections(choices)

        builder = load_builder("game_options.ui")
        self.page = builder.get_object("game_options_page")
        self.runtime_row = builder.get_object("runtime_row")
        self.path_row = builder.get_object("runtime_path_row")
        self.bypass_row = builder.get_object("bypass_row")
        self.variables_row = builder.get_object("variables_row")

        self.runtime_row.set_model(Gtk.StringList.new([entry[2] for entry in self._selections]))
        key, path = current
        index = selection_index(self._selections, key, path)
        self.runtime_row.set_selected(index)
        self.bypass_row.set_active(bool(bypass))
        if path:
            self.path_row.set_text(path)
        if variables:
            self.variables_row.set_text(variables)
        self._update_path_visibility(index)
        self._loading = False

        self.runtime_row.connect("notify::selected", self._on_runtime_changed)
        self.path_row.connect("notify::text", self._on_path_changed)
        self.bypass_row.connect("notify::active", self._on_bypass_changed)

        self.dialog = Adw.PreferencesDialog()
        self.dialog.set_title(game_name or _("Game options"))
        self.dialog.add(self.page)
        # Variables are saved on close rather than per keystroke: every prefix of a
        # variable list is invalid, and each save is validated.
        self.dialog.connect("closed", self._save_variables)

    def present(self, parent) -> None:
        self.dialog.present(parent)

    def close(self) -> None:
        self.dialog.close()

    def _selected(self) -> tuple[str, str, str]:
        index = self.runtime_row.get_selected()
        if 0 <= index < len(self._selections):
            return self._selections[index]
        return self._selections[0]

    def _is_custom_entry(self) -> bool:
        return self._selected() == self._selections[-1]

    def _update_path_visibility(self, index: int) -> None:
        self.path_row.set_visible(index == len(self._selections) - 1)

    def _on_runtime_changed(self, *_args) -> None:
        if self._loading:
            return
        self._update_path_visibility(self.runtime_row.get_selected())
        key, path, _label = self._selected()
        if self._is_custom_entry():
            path = self.path_row.get_text()
        self._dispatch("game_runtime", game_id=self._game_id, name=key, path=path)

    def _on_path_changed(self, *_args) -> None:
        if self._loading or not self._is_custom_entry():
            return
        self._dispatch(
            "game_runtime",
            game_id=self._game_id,
            name=CUSTOM_KEY,
            path=self.path_row.get_text(),
        )

    def _on_bypass_changed(self, *_args) -> None:
        if self._loading:
            return
        self._dispatch(
            "game_bypass", game_id=self._game_id, enabled=self.bypass_row.get_active()
        )

    def _save_variables(self, *_args) -> None:
        value = self.variables_row.get_text().strip()
        if value == self._initial_variables:
            return
        self._dispatch("game_variables", game_id=self._game_id, value=value)
