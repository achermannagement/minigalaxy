"""Preferences page: displays core state and dispatches setting commands."""

from gettext import gettext as _

from minigalaxy.ui.gtk import Adw, Gtk, load_builder


class PreferencesDialog:
    def __init__(self, dispatch, runtimes, current_runtime, filters):
        self._dispatch = dispatch
        self._loading = True
        self._keys = [getattr(runtime, "key", str(runtime)) for runtime in runtimes]
        self._names = [getattr(runtime, "name", str(runtime)) for runtime in runtimes]
        if "custom" not in self._keys:
            self._keys.append("custom")
            self._names.append(_("custom path"))

        builder = load_builder("preferences.ui")
        self.page = builder.get_object("preferences_page")
        self.runtime_row = builder.get_object("runtime_row")
        self.path_row = builder.get_object("runtime_path_row")
        self.installed_row = builder.get_object("installed_only_row")
        self.hidden_row = builder.get_object("show_hidden_row")
        self.report_label = builder.get_object("report_label")

        self.runtime_row.set_model(Gtk.StringList.new(self._names))
        if current_runtime in self._keys:
            self.runtime_row.set_selected(self._keys.index(current_runtime))
        self.installed_row.set_active(bool(filters.installed_only))
        self.hidden_row.set_active(bool(filters.show_hidden))
        self._loading = False

        self.runtime_row.connect("notify::selected", self._on_runtime_changed)
        self.path_row.connect("notify::text", self._on_path_changed)
        self.installed_row.connect("notify::active", self._on_filter_changed)
        self.hidden_row.connect("notify::active", self._on_filter_changed)
        builder.get_object("migrate_button").connect("clicked", self._on_migrate)

        self.dialog = Adw.PreferencesDialog()
        self.dialog.set_title(_("Preferences"))
        self.dialog.add(self.page)

    def set_report(self, message: str) -> None:
        self.report_label.set_label(message)

    def present(self, parent) -> None:
        self.dialog.present(parent)

    def close(self) -> None:
        self.dialog.close()

    def _current_key(self) -> str:
        index = self.runtime_row.get_selected()
        if 0 <= index < len(self._keys):
            return self._keys[index]
        return ""

    def _on_runtime_changed(self, *_args) -> None:
        if self._loading:
            return
        key = self._current_key()
        path = self.path_row.get_text() if key == "custom" else ""
        self._dispatch("runtime", name=key, path=path)

    def _on_path_changed(self, *_args) -> None:
        if self._loading or self._current_key() != "custom":
            return
        self._dispatch("runtime", name="custom", path=self.path_row.get_text())

    def _on_filter_changed(self, *_args) -> None:
        if self._loading:
            return
        self._dispatch(
            "filters",
            installed_only=self.installed_row.get_active(),
            show_hidden=self.hidden_row.get_active(),
        )

    def _on_migrate(self, *_args) -> None:
        self._dispatch("migrate")
